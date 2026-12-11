from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer
from rich.markup import escape
from typer.core import TyperGroup

from indexa_cli import __version__
from indexa_cli.client import IndexaAPIError, IndexaClient
from indexa_cli.config import (
    DEFAULT_BASE_URL,
    TOKEN_ENV_VAR,
    ConfigError,
    config_path,
    load_config,
    mask_token,
    normalize_base_url,
    resolve_account,
    resolve_base_url,
    resolve_token,
    save_config,
)
from indexa_cli.formatters import (
    console,
    emit_json,
    err_console,
    render_account_info,
    render_accounts_table,
    render_cash_transactions,
    render_documents,
    render_fiscal_results,
    render_instrument_transactions,
    render_invoices,
    render_kv_panel,
    render_me,
    render_pending_transactions,
    render_performance,
    render_plan_history,
    render_plan_portfolio,
    render_portfolio,
)


class CashRequestType(StrEnum):
    partial = "partial"
    total = "total"


class Periodicity(StrEnum):
    unique = "unique"
    monthly = "monthly"
    quarterly = "quarterly"
    annually = "annually"


class BankDocumentType(StrEnum):
    bank_account_ownership = "bank_account_ownership"
    bank_account_signature = "bank_account_signature"


class SizeTier(StrEnum):
    small = "small"
    medium = "medium"
    large = "large"


@dataclass
class CLIState:
    token: str | None = None
    base_url: str | None = None
    as_json: bool = False


class IndexaGroup(TyperGroup):
    """Root command group that reports config problems without a traceback."""

    def invoke(self, ctx: typer.Context) -> Any:
        try:
            return super().invoke(ctx)
        except ConfigError as exc:
            err_console.print(f"[red]Config error:[/red] {escape(str(exc))}")
            raise typer.Exit(code=1) from exc


app = typer.Typer(
    name="indexa",
    cls=IndexaGroup,
    help="Command-line interface for the Indexa Capital REST API v1.",
    no_args_is_help=True,
    rich_markup_mode="rich",
    # Never print local variables in tracebacks: they can hold passwords and tokens.
    # Older typer releases default this to True.
    pretty_exceptions_show_locals=False,
)

auth_app = typer.Typer(help="Manage authentication tokens.", no_args_is_help=True)
config_app = typer.Typer(help="View and update local CLI defaults.", no_args_is_help=True)
account_app = typer.Typer(help="Inspect and manage Indexa accounts.", no_args_is_help=True)
plans_app = typer.Typer(help="Query model portfolios and plan histories.", no_args_is_help=True)
stats_app = typer.Typer(
    help="Query aggregate Indexa performance and volume stats.", no_args_is_help=True
)
profiles_app = typer.Typer(help="Manage onboarding profiles.", no_args_is_help=True)
questions_app = typer.Typer(
    help="Run risk-assessment questionnaire calculations.", no_args_is_help=True
)
users_app = typer.Typer(help="User account operations.", no_args_is_help=True)

app.add_typer(auth_app, name="auth")
app.add_typer(config_app, name="config")
app.add_typer(account_app, name="account")
app.add_typer(plans_app, name="plans")
app.add_typer(stats_app, name="stats")
app.add_typer(profiles_app, name="profiles")
app.add_typer(questions_app, name="questions")
app.add_typer(users_app, name="users")


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"indexa {__version__}")
        raise typer.Exit()


@app.callback()
def root_callback(
    ctx: typer.Context,
    token: Annotated[
        str | None,
        typer.Option(
            "--token", "-t", help=f"API token (overrides {TOKEN_ENV_VAR} and config file)."
        ),
    ] = None,
    base_url: Annotated[
        str | None,
        typer.Option("--base-url", help=f"API base URL (default: {DEFAULT_BASE_URL})."),
    ] = None,
    as_json: Annotated[
        bool,
        typer.Option("--json", "-j", help="Output raw JSON to stdout."),
    ] = False,
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = None,
) -> None:
    ctx.obj = CLIState(token=token, base_url=base_url, as_json=as_json)


def _state(ctx: typer.Context) -> CLIState:
    return ctx.ensure_object(CLIState)


def _make_client(ctx: typer.Context, *, token_override: str | None = None) -> IndexaClient:
    st = _state(ctx)
    token, _ = resolve_token(token_override or st.token)
    if not token:
        err_console.print(
            "[red]Missing API token.[/red] Run [bold]indexa auth login[/bold] "
            f"or set [bold]{TOKEN_ENV_VAR}[/bold]."
        )
        raise typer.Exit(code=1)
    return IndexaClient(token=token, base_url=resolve_base_url(st.base_url))


def _account_numbers(me: Any, *, include_relations: bool = False) -> list[str]:
    """Account numbers on a /users/me payload: owned ones, plus related ones if asked."""
    if not isinstance(me, dict):
        return []
    keys = ("accounts", "accounts_relations") if include_relations else ("accounts",)
    numbers: list[str] = []
    for key in keys:
        for entry in me.get(key) or []:
            if isinstance(entry, dict) and entry.get("account_number"):
                num = str(entry["account_number"])
                if num not in numbers:
                    numbers.append(num)
    return numbers


def _resolve_account_or_discover(client: IndexaClient, account_number: str | None) -> str:
    resolved = resolve_account(account_number)
    if resolved:
        return resolved

    accounts = _account_numbers(_handle_api_call(client.get_me))
    if len(accounts) == 1:
        return accounts[0]
    if not accounts:
        err_console.print("[red]No accounts found on this Indexa user.[/red]")
        raise typer.Exit(code=1)

    err_console.print(
        f"[red]Multiple accounts found ({escape(', '.join(accounts))}).[/red] Pass an account "
        "number or set a default with [bold]indexa config set-account <ACCOUNT>[/bold]."
    )
    raise typer.Exit(code=1)


def _load_json_input(data_file: Path | None, inline_json: str | None = None) -> dict[str, Any]:
    if data_file and inline_json:
        err_console.print("[red]Pass either --data-file or --data, not both.[/red]")
        raise typer.Exit(code=2)
    if data_file:
        try:
            if str(data_file) == "-":
                raw = sys.stdin.read()
            else:
                raw = data_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            _print_file_error(data_file, exc)
            raise typer.Exit(code=2) from exc
    elif inline_json:
        raw = inline_json
    else:
        err_console.print("[red]JSON input is required (--data-file or --data).[/red]")
        raise typer.Exit(code=2)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        err_console.print(f"[red]Invalid JSON input:[/red] {escape(str(exc))}")
        raise typer.Exit(code=2) from exc
    if not isinstance(parsed, dict):
        err_console.print("[red]Expected a JSON object.[/red]")
        raise typer.Exit(code=2)
    return parsed


def _print_file_error(path: Path | str | None, exc: Exception) -> None:
    reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
    err_console.print(f"[red]Cannot read {escape(str(path or 'file'))}:[/red] {escape(reason)}")


def _handle_api_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    # API text is printed escaped: a "[/...]" in a message would otherwise be read as
    # Rich markup and crash while reporting the error.
    try:
        return fn(*args, **kwargs)
    except IndexaAPIError as exc:
        err_console.print(f"[red]Indexa API error ({exc.status_code}):[/red] {escape(exc.message)}")
        raise typer.Exit(code=1) from exc
    except httpx.HTTPError as exc:
        err_console.print(f"[red]Network error:[/red] {escape(str(exc))}")
        raise typer.Exit(code=1) from exc
    except httpx.InvalidURL as exc:
        err_console.print(f"[red]Invalid request URL:[/red] {escape(str(exc))}")
        raise typer.Exit(code=2) from exc
    except OSError as exc:
        # Uploads open their file inside the call.
        _print_file_error(exc.filename, exc)
        raise typer.Exit(code=2) from exc


@app.command("me")
def cmd_me(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show the authenticated user profile and associated accounts."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        data = _handle_api_call(client.get_me)
    if use_json:
        emit_json(data)
    else:
        render_me(data)


@app.command("portfolio")
def cmd_portfolio_shortcut(
    ctx: typer.Context,
    account_number: Annotated[
        str | None, typer.Argument(help="Account number (optional if default or single account).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show current portfolio valuation and fund holdings (shortcut for 'account portfolio')."""
    account_portfolio(ctx, account_number=account_number, as_json=as_json)


@app.command("performance")
def cmd_performance_shortcut(
    ctx: typer.Context,
    account_number: Annotated[
        str | None, typer.Argument(help="Account number (optional if default or single account).")
    ] = None,
    history: Annotated[
        bool, typer.Option("--history", help="Include periodic performance history table.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show account returns, XIRR, and P&L (shortcut for 'account performance')."""
    account_performance(ctx, account_number=account_number, history=history, as_json=as_json)


@app.command("summary")
def cmd_summary(
    ctx: typer.Context,
    account_number: Annotated[
        str | None, typer.Argument(help="Account number (optional if default or single account).")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show a combined snapshot of portfolio holdings and performance metrics."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        portfolio = _handle_api_call(client.get_portfolio, acc)
        performance = _handle_api_call(client.get_performance, acc)
    if use_json:
        emit_json({"account_number": acc, "portfolio": portfolio, "performance": performance})
        return
    render_portfolio(portfolio)
    render_performance(performance)


@app.command("api")
def cmd_raw_api(
    ctx: typer.Context,
    method: Annotated[str, typer.Argument(help="HTTP method (GET, POST, etc.).")],
    path: Annotated[
        str, typer.Argument(help="API path, e.g. /users/me or /accounts/ABC123/portfolio.")
    ],
    query: Annotated[
        list[str] | None,
        typer.Option("--query", "-q", help="Query parameter as key=value (repeatable)."),
    ] = None,
    data: Annotated[str | None, typer.Option("--data", "-d", help="Raw JSON request body.")] = None,
    data_file: Annotated[
        Path | None,
        typer.Option("--data-file", help="Path to JSON request body (or '-' for stdin)."),
    ] = None,
) -> None:
    """Send an authenticated raw request to any Indexa REST API v1 endpoint."""
    params: dict[str, str] = {}
    for pair in query or []:
        if "=" not in pair:
            err_console.print(
                f"[red]Invalid query parameter (expected key=value):[/red] {escape(pair)}"
            )
            raise typer.Exit(code=2)
        k, v = pair.split("=", 1)
        params[k] = v

    body: Any = None
    if data or data_file:
        body = _load_json_input(data_file, data)

    norm_path = path if path.startswith("/") else f"/{path}"
    with _make_client(ctx) as client:
        resp = _handle_api_call(
            client.request, method, norm_path, params=params or None, json_body=body
        )
    emit_json(resp)


@auth_app.command("login")
def auth_login(
    ctx: typer.Context,
    token: Annotated[
        str | None,
        typer.Option(
            "--token", help="Personal API token from Indexa User Settings > Applications."
        ),
    ] = None,
    username: Annotated[
        str | None, typer.Option("--username", help="Email for POST /auth/authenticate.")
    ] = None,
    document: Annotated[
        str | None,
        typer.Option("--document", help="NIF/NIE/document number for /auth/authenticate."),
    ] = None,
    password: Annotated[
        str | None, typer.Option("--password", help="Password for /auth/authenticate.")
    ] = None,
    platform_token: Annotated[
        str | None,
        typer.Option(
            "--platform-token",
            help="JWT platform token required when using --username/--document/--password.",
        ),
    ] = None,
    verify: Annotated[
        bool,
        typer.Option(
            "--verify/--no-verify", help="Verify token against GET /users/me before saving."
        ),
    ] = True,
) -> None:
    """Save an Indexa API token or authenticate with credentials."""
    if username or document or password:
        if not (username and document and password and platform_token):
            err_console.print(
                "[red]Credential login requires --username, --document, "
                "--password, and --platform-token.[/red]"
            )
            raise typer.Exit(code=2)
        with IndexaClient(
            token=platform_token, base_url=resolve_base_url(_state(ctx).base_url)
        ) as client:
            res = _handle_api_call(client.authenticate, username, document, password)
        token = res.get("token") if isinstance(res, dict) else None
        if not isinstance(token, str) or not token:
            err_console.print(
                "[red]Authentication failed:[/red] the API response did not include a token."
            )
            raise typer.Exit(code=1)
    elif not token:
        token = typer.prompt("Indexa API token", hide_input=True).strip()

    if not token:
        err_console.print("[red]Token cannot be empty.[/red]")
        raise typer.Exit(code=2)

    cfg = load_config()
    if verify:
        with IndexaClient(token=token, base_url=resolve_base_url(_state(ctx).base_url)) as client:
            me = _handle_api_call(client.get_me)
        visible = _account_numbers(me, include_relations=True)
        if cfg.default_account and cfg.default_account not in visible:
            # A default left over from a previous user would point at someone else's account.
            console.print(
                f"[yellow]Cleared default account {escape(cfg.default_account)}: "
                "this user can't see it.[/yellow]"
            )
            cfg.default_account = None
        owned = _account_numbers(me)
        if not cfg.default_account and len(owned) == 1:
            cfg.default_account = owned[0]

    cfg.token = token
    saved = save_config(cfg)
    console.print(f"Saved token to [bold]{escape(str(saved))}[/bold] ({mask_token(token)}).")
    if cfg.default_account:
        console.print(f"Default account: [bold cyan]{escape(cfg.default_account)}[/bold cyan]")


@auth_app.command("refresh")
def auth_refresh(
    ctx: typer.Context,
    save: Annotated[
        bool | None,
        typer.Option(
            "--save/--no-save",
            help=(
                "Persist the refreshed token to the config file. By default it's saved only "
                "when the active token came from the config file."
            ),
            show_default=False,
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Refresh the current session token via GET /auth/refresh-token."""
    st = _state(ctx)
    use_json = as_json or st.as_json
    _, source = resolve_token(st.token)
    with _make_client(ctx) as client:
        res = _handle_api_call(client.refresh_token)
    new_token = res.get("token") if isinstance(res, dict) else None
    if not isinstance(new_token, str) or not new_token:
        err_console.print(
            "[red]Token refresh failed:[/red] the API response did not include a token."
        )
        raise typer.Exit(code=1)

    from_file = source.startswith("file:")
    if save or (save is None and from_file):
        cfg = load_config()
        cfg.token = new_token
        save_config(cfg)
    elif save is None:
        err_console.print(
            f"[yellow]Not saved:[/yellow] the active token came from {escape(source)}. "
            "Pass --save to store the refreshed token in the config file."
        )
    if use_json:
        emit_json(res)
    else:
        console.print(f"Token refreshed ({mask_token(new_token)}).")


@auth_app.command("status")
def auth_status(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show active authentication source and configuration."""
    use_json = as_json or _state(ctx).as_json
    token, source = resolve_token(_state(ctx).token)
    base_url = resolve_base_url(_state(ctx).base_url)
    account = resolve_account()
    info = {
        "authenticated": bool(token),
        "token_source": source,
        "token_preview": mask_token(token) if token else None,
        "default_account": account,
        "base_url": base_url,
        "config_file": str(config_path()),
    }
    if use_json:
        emit_json(info)
        return
    render_kv_panel(
        "Auth Status",
        [
            ("Authenticated", "Yes" if token else "No"),
            ("Token Source", source),
            ("Token", mask_token(token) if token else "-"),
            ("Default Account", account or "-"),
            ("Base URL", base_url),
            ("Config File", str(config_path())),
        ],
    )


@auth_app.command("logout")
def auth_logout() -> None:
    """Remove the stored token from the local config file."""
    cfg = load_config()
    cfg.token = None
    path = save_config(cfg)
    console.print(f"Removed saved token from [bold]{escape(str(path))}[/bold].")


@config_app.command("show")
def config_show(
    ctx: typer.Context,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Display the saved configuration file values."""
    use_json = as_json or _state(ctx).as_json
    cfg = load_config()
    payload = {
        "config_file": str(config_path()),
        "token": mask_token(cfg.token) if cfg.token else None,
        "default_account": cfg.default_account,
        "base_url": cfg.base_url,
    }
    if use_json:
        emit_json(payload)
        return
    render_kv_panel(
        "Configuration",
        [
            ("Config File", str(config_path())),
            ("Token", mask_token(cfg.token) if cfg.token else "-"),
            ("Default Account", cfg.default_account or "-"),
            ("Base URL", cfg.base_url),
        ],
    )


@config_app.command("set-account")
def config_set_account(
    account_number: Annotated[
        str, typer.Argument(help="Default Indexa account number (e.g. NK1NUTP1).")
    ],
) -> None:
    """Save a default account number so you don't need to pass it every time."""
    cfg = load_config()
    cfg.default_account = account_number
    path = save_config(cfg)
    console.print(
        f"Default account set to [bold cyan]{escape(account_number)}[/bold cyan] "
        f"in {escape(str(path))}."
    )


@config_app.command("set-base-url")
def config_set_base_url(
    base_url: Annotated[str, typer.Argument(help="API base URL.")],
) -> None:
    """Override the Indexa API base URL in config."""
    cfg = load_config()
    cfg.base_url = normalize_base_url(base_url)
    path = save_config(cfg)
    console.print(f"Base URL set to [bold]{escape(cfg.base_url)}[/bold] in {escape(str(path))}.")


@account_app.command("list")
def account_list(
    ctx: typer.Context,
    balances: Annotated[
        bool, typer.Option("--balances", "-b", help="Also fetch portfolio totals for each account.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List all accounts visible to the authenticated user."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        me = _handle_api_call(client.get_me)
        accounts = [
            acc
            for acc in ((me.get("accounts") if isinstance(me, dict) else None) or [])
            if isinstance(acc, dict)
        ]
        balance_map: dict[str, dict[str, Any]] | None = None
        if balances:
            balance_map = {}
            for num in _account_numbers(me):
                balance_map[num] = _handle_api_call(client.get_portfolio, num)
    if use_json:
        if balance_map is not None:
            emit_json({"accounts": accounts, "portfolios": balance_map})
        else:
            emit_json(accounts)
        return
    if not accounts:
        console.print("[dim]No accounts found.[/dim]")
        return
    render_accounts_table(accounts, balances=balance_map)


@account_app.command("info")
def account_info(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show basic account information (GET /accounts/{account_number})."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_account, acc)
    if use_json:
        emit_json(data)
    else:
        render_account_info(data)


@account_app.command("portfolio")
def account_portfolio(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show portfolio valuation and holdings (GET /accounts/{account_number}/portfolio)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_portfolio, acc)
    if use_json:
        emit_json(data)
    else:
        render_portfolio(data)


@account_app.command("performance")
def account_performance(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    history: Annotated[
        bool, typer.Option("--history", help="Include periodic performance history table.")
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show account performance metrics (GET /accounts/{account_number}/performance)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_performance, acc)
    if use_json:
        emit_json(data)
    else:
        render_performance(data, show_history=history)


@account_app.command("transactions")
def account_transactions(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    from_date: Annotated[
        str | None,
        typer.Option(
            "--from-date", help="Filter transactions from date (e.g. '2026-01-01 00:00:00')."
        ),
    ] = None,
    include_from_date: Annotated[
        bool | None,
        typer.Option(
            "--include-from-date/--exclude-from-date",
            help="Include transactions on from_date itself.",
        ),
    ] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", "-n", min=1, help="Limit number of rows displayed.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List instrument transactions (GET /accounts/{account_number}/instrument-transactions)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        txns = _handle_api_call(
            client.get_instrument_transactions,
            acc,
            from_date=from_date,
            include_from_date=include_from_date,
        )
    if use_json:
        emit_json(txns if limit is None else txns[:limit])
    else:
        render_instrument_transactions(txns, limit=limit)


@account_app.command("cash-transactions")
def account_cash_transactions(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    limit: Annotated[
        int | None, typer.Option("--limit", "-n", min=1, help="Limit number of rows displayed.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List cash transactions (GET /accounts/{account_number}/cash-transactions)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        txns = _handle_api_call(client.get_cash_transactions, acc)
    if use_json:
        emit_json(txns if limit is None else txns[:limit])
    else:
        render_cash_transactions(txns, limit=limit)


@account_app.command("pending")
def account_pending(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List pending orders, transfers, and cash requests."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_pending_transactions, acc)
    if use_json:
        emit_json(data)
    else:
        render_pending_transactions(data)


@account_app.command("fiscal")
def account_fiscal(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    realized: Annotated[
        bool | None,
        typer.Option("--realized/--unrealized", help="Filter by realized or unrealized gains."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Show fiscal results / tax lots (GET /accounts/{account_number}/fiscal-results)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_fiscal_results, acc)
    if use_json:
        if realized is not None and isinstance(data, dict) and "fiscal_results" in data:
            filtered = [it for it in data["fiscal_results"] if bool(it.get("realized")) is realized]
            emit_json({"fiscal_results": filtered})
        else:
            emit_json(data)
    else:
        render_fiscal_results(data, realized_filter=realized)


@account_app.command("invoices")
def account_invoices(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List fee invoices (GET /accounts/{account_number}/invoices)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_invoices, acc)
    if use_json:
        emit_json(data)
    else:
        render_invoices(data)


@account_app.command("documents")
def account_documents(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    signup: Annotated[
        bool | None, typer.Option("--signup/--all", help="Restrict to signup process documents.")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """List account and holder documents (GET /accounts/{account_number}/documents)."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_documents, acc, signup=signup)
    if use_json:
        emit_json(data)
    else:
        render_documents(data)


@account_app.command("upload-document")
def account_upload_document(
    ctx: typer.Context,
    file: Annotated[
        Path,
        typer.Option("--file", "-f", exists=True, dir_okay=False, help="Document file to upload."),
    ],
    doc_type: Annotated[
        str,
        typer.Option(
            "--type", help="Document type (bank_account_ownership or bank_account_signature)."
        ),
    ],
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Optional document name.")] = None,
) -> None:
    """Upload a document for an account (POST /accounts/{account_number}/documents)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(
            client.upload_document, acc, file_path=file, doc_type=doc_type, name=name
        )
    emit_json(data)


@account_app.command("holders")
def account_holders(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
) -> None:
    """List account holders (GET /accounts/{account_number}/holders)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_holders, acc)
    emit_json(data)


@account_app.command("add-holder")
def account_add_holder(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    data_file: Annotated[
        Path | None,
        typer.Option("--data-file", help="Path to holder JSON payload (or '-' for stdin)."),
    ] = None,
    data: Annotated[
        str | None, typer.Option("--data", "-d", help="Inline holder JSON payload.")
    ] = None,
) -> None:
    """Add a new holder to an account (POST /accounts/{account_number}/holders)."""
    payload = _load_json_input(data_file, data)
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(client.add_holder, acc, payload)
    emit_json(resp)


@account_app.command("cash-requests")
def account_cash_requests(
    ctx: typer.Context,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
) -> None:
    """List cash withdrawal requests (GET /accounts/{account_number}/cash-requests)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        data = _handle_api_call(client.get_cash_requests, acc)
    emit_json(data)


@account_app.command("request-cash")
def account_request_cash(
    ctx: typer.Context,
    request_type: Annotated[
        CashRequestType,
        typer.Option("--type", case_sensitive=False, help="Withdrawal type."),
    ],
    iban: Annotated[str, typer.Option("--iban", help="Destination bank account IBAN.")],
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    amount: Annotated[
        float | None,
        typer.Option(
            "--amount", min=0.01, help="Withdrawal amount in EUR (required with --type partial)."
        ),
    ] = None,
) -> None:
    """Create a cash withdrawal request (POST /accounts/{account_number}/cash-requests)."""
    if request_type is CashRequestType.partial and amount is None:
        err_console.print("[red]--amount is required when --type is 'partial'.[/red]")
        raise typer.Exit(code=2)
    if request_type is CashRequestType.total and amount is not None:
        err_console.print("[red]--amount can't be used with --type total.[/red]")
        raise typer.Exit(code=2)
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(
            client.add_cash_request,
            acc,
            request_type=request_type.value,
            iban=iban,
            amount=amount,
        )
    emit_json(resp)


@account_app.command("add-contribution")
def account_add_contribution(
    ctx: typer.Context,
    amount: Annotated[int, typer.Option("--amount", min=1, help="Contribution amount in EUR.")],
    iban: Annotated[str, typer.Option("--iban", help="Source bank account IBAN.")],
    periodicity: Annotated[
        Periodicity,
        typer.Option("--periodicity", case_sensitive=False, help="How often to contribute."),
    ],
    start_date: Annotated[
        str, typer.Option("--start-date", help="Start date (YYYY\\MM\\DD per API spec).")
    ],
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
) -> None:
    """Schedule a contribution (POST /accounts/{account_number}/contributions)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(
            client.add_contribution,
            acc,
            amount=amount,
            iban=iban,
            periodicity=periodicity.value,
            start_date=start_date,
        )
    emit_json(resp)


@account_app.command("add-transfer")
def account_add_transfer(
    ctx: typer.Context,
    from_code: Annotated[
        str, typer.Option("--from-code", help="Origin instrument identifier (e.g. ISIN).")
    ],
    percentage: Annotated[
        int, typer.Option("--percentage", min=1, max=100, help="Percentage to transfer (1-100).")
    ],
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    external_bank_account: Annotated[
        str | None,
        typer.Option(
            "--external-bank-account", help="Origin account number (required for mutual accounts)."
        ),
    ] = None,
    expected_amount: Annotated[
        float | None, typer.Option("--expected-amount", help="Expected transfer amount.")
    ] = None,
    marketer_from: Annotated[
        str | None, typer.Option("--marketer-from", help="Origin marketer fiscal number.")
    ] = None,
) -> None:
    """Request an incoming fund/plan transfer (POST /accounts/{account_number}/transfers)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(
            client.add_transfer,
            acc,
            from_code=from_code,
            percentage=percentage,
            external_bank_account=external_bank_account,
            expected_amount=expected_amount,
            marketer_from=marketer_from,
        )
    emit_json(resp)


@account_app.command("add-bank-account")
def account_add_bank_account(
    ctx: typer.Context,
    iban: Annotated[str, typer.Option("--iban", help="Bank account IBAN.")],
    outgoing: Annotated[
        bool,
        typer.Option(
            "--outgoing/--incoming", help="Whether the bank account is used for withdrawals."
        ),
    ] = False,
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
) -> None:
    """Link a bank account (POST /accounts/{account_number}/bank-account)."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(client.add_bank_account, acc, iban=iban, outgoing=outgoing)
    emit_json(resp)


@account_app.command("upload-bank-document")
def account_upload_bank_document(
    ctx: typer.Context,
    iban: Annotated[str, typer.Option("--iban", help="Bank account IBAN.")],
    file: Annotated[
        Path,
        typer.Option(
            "--file", "-f", exists=True, dir_okay=False, help="Bank statement or proof file."
        ),
    ],
    doc_type: Annotated[
        BankDocumentType,
        typer.Option("--type", case_sensitive=False, help="Kind of bank proof."),
    ],
    account_number: Annotated[str | None, typer.Argument(help="Account number.")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Optional document name.")] = None,
) -> None:
    """Upload a bank ownership or signature proof for a linked IBAN."""
    with _make_client(ctx) as client:
        acc = _resolve_account_or_discover(client, account_number)
        resp = _handle_api_call(
            client.upload_bank_document,
            acc,
            iban=iban,
            file_path=file,
            doc_type=doc_type.value,
            name=name,
        )
    emit_json(resp)


@plans_app.command("history")
def plans_history(
    ctx: typer.Context,
    product: Annotated[
        str,
        typer.Option(
            "--product",
            help=(
                "mutual, pension, epsv, life_insurance_savings, employment_plan, or funds_of_funds."
            ),
        ),
    ] = "mutual",
    risk: Annotated[int, typer.Option("--risk", min=1, max=10, help="Risk level (1-10).")] = 6,
    investment: Annotated[
        int, typer.Option("--investment", help="Initial portfolio size in EUR.")
    ] = 50000,
    provider: Annotated[
        str, typer.Option("--provider", help="Provider code (CECA, INV, CAS, CNP, SPI, BWT).")
    ] = "INV",
    style: Annotated[
        str,
        typer.Option(
            "--style", help="Investment style (capitalization, isr, public, cash_euro, ...)."
        ),
    ] = "capitalization",
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Get historic returns and volatility for a model plan."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        data = _handle_api_call(
            client.get_plan_history,
            product=product,
            risk=risk,
            investment=investment,
            provider=provider,
            style=style,
        )
    if use_json:
        emit_json(data)
    else:
        render_plan_history(data)


@plans_app.command("portfolio")
def plans_portfolio(
    ctx: typer.Context,
    product: Annotated[
        str, typer.Option("--product", help="Product type (mutual, pension, epsv, ...).")
    ] = "mutual",
    risk: Annotated[int, typer.Option("--risk", min=1, max=10, help="Risk level (1-10).")] = 6,
    investment: Annotated[
        int, typer.Option("--investment", help="Initial portfolio size in EUR.")
    ] = 50000,
    periodic_investment: Annotated[
        int, typer.Option("--periodic-investment", help="Monthly contribution in EUR (0 if none).")
    ] = 0,
    provider: Annotated[
        str, typer.Option("--provider", help="Provider code (CECA, INV, CAS, CNP, SPI, BWT).")
    ] = "INV",
    style: Annotated[
        str, typer.Option("--style", help="Investment style (capitalization, isr, public, ...).")
    ] = "capitalization",
    as_json: Annotated[bool, typer.Option("--json", "-j", help="Output raw JSON.")] = False,
) -> None:
    """Get model portfolio allocation and fees for a plan."""
    use_json = as_json or _state(ctx).as_json
    with _make_client(ctx) as client:
        data = _handle_api_call(
            client.get_plan_portfolio,
            product=product,
            risk=risk,
            investment=investment,
            periodic_investment=periodic_investment,
            provider=provider,
            style=style,
        )
    if use_json:
        emit_json(data)
    else:
        render_plan_portfolio(data)


@stats_app.command("performance")
def stats_performance(
    ctx: typer.Context,
    from_date: Annotated[str, typer.Option("--from", help="Start date (YYYY-MM-DD).")],
    product: Annotated[
        str, typer.Option("--product", help="Product type (e.g. mutual, pension).")
    ] = "mutual",
    to_date: Annotated[str | None, typer.Option("--to", help="End date (YYYY-MM-DD).")] = None,
    risk: Annotated[
        int | None, typer.Option("--risk", min=1, max=10, help="Risk level (1-10).")
    ] = None,
    size: Annotated[
        SizeTier | None,
        typer.Option("--size", case_sensitive=False, help="Portfolio size tier."),
    ] = None,
    style: Annotated[
        str | None, typer.Option("--style", help="Investment style (capitalization, isr, ...).")
    ] = None,
    locale: Annotated[
        str | None, typer.Option("--locale", help="Response label locale (e.g. es, en).")
    ] = None,
    country: Annotated[
        str | None, typer.Option("--country", help="Plan country (esp, bel, fra).")
    ] = None,
) -> None:
    """Query aggregate historic Indexa performance (GET /stats/performance)."""
    with _make_client(ctx) as client:
        data = _handle_api_call(
            client.get_stats_performance,
            from_date=from_date,
            to_date=to_date,
            product=product,
            risk=risk,
            size=size.value if size else None,
            style=style,
            locale=locale,
            country=country,
        )
    emit_json(data)


@stats_app.command("volume")
def stats_volume(
    ctx: typer.Context,
    from_date: Annotated[
        str, typer.Option("--from", help="Start date (YYYY-MM-DD).")
    ] = "2015-12-15",
    to_date: Annotated[str | None, typer.Option("--to", help="End date (YYYY-MM-DD).")] = None,
) -> None:
    """Query historic assets under management (GET /stats/volume)."""
    with _make_client(ctx) as client:
        data = _handle_api_call(client.get_stats_volume, from_date=from_date, to_date=to_date)
    emit_json(data)


@questions_app.command("calculate-risk")
def questions_calculate_risk(
    ctx: typer.Context,
    product: Annotated[str, typer.Argument(help="Product type (e.g. mutual, pension).")],
    data_file: Annotated[
        Path | None,
        typer.Option(
            "--data-file", help="JSON file with questionnaire answers (or '-' for stdin)."
        ),
    ] = None,
    data: Annotated[
        str | None, typer.Option("--data", "-d", help="Inline JSON with questionnaire answers.")
    ] = None,
) -> None:
    """Calculate risk level from questionnaire answers."""
    answers = _load_json_input(data_file, data)
    with _make_client(ctx) as client:
        resp = _handle_api_call(client.calculate_risk, product, answers)
    emit_json(resp)


@profiles_app.command("get")
def profiles_get(
    ctx: typer.Context,
    profile_id: Annotated[str, typer.Argument(help="Profile ID.")],
) -> None:
    """Fetch profile details (GET /profiles/{id})."""
    with _make_client(ctx) as client:
        resp = _handle_api_call(client.get_profile, profile_id)
    emit_json(resp)


@profiles_app.command("create")
def profiles_create(
    ctx: typer.Context,
    data_file: Annotated[
        Path | None,
        typer.Option("--data-file", help="Profile JSON payload file (or '-' for stdin)."),
    ] = None,
    data: Annotated[
        str | None, typer.Option("--data", "-d", help="Inline profile JSON payload.")
    ] = None,
) -> None:
    """Create a profile (POST /profiles)."""
    payload = _load_json_input(data_file, data)
    with _make_client(ctx) as client:
        resp = _handle_api_call(client.create_profile, payload)
    emit_json(resp)


@profiles_app.command("update")
def profiles_update(
    ctx: typer.Context,
    profile_id: Annotated[str, typer.Argument(help="Profile ID.")],
    data_file: Annotated[
        Path | None,
        typer.Option("--data-file", help="Profile update JSON file (or '-' for stdin)."),
    ] = None,
    data: Annotated[
        str | None, typer.Option("--data", "-d", help="Inline profile update JSON.")
    ] = None,
) -> None:
    """Update an existing profile (POST /profiles/{id})."""
    payload = _load_json_input(data_file, data)
    with _make_client(ctx) as client:
        resp = _handle_api_call(client.update_profile, profile_id, payload)
    emit_json(resp)


@profiles_app.command("open-account")
def profiles_open_account(
    ctx: typer.Context,
    profile_id: Annotated[str, typer.Argument(help="Profile ID.")],
    email: Annotated[str, typer.Option("--email", help="Account owner email.")],
) -> None:
    """Open a new account from a profile (POST /profiles/{id}/open-account)."""
    with _make_client(ctx) as client:
        resp = _handle_api_call(client.open_account_from_profile, profile_id, email)
    emit_json(resp)


@users_app.command("create")
def users_create(
    ctx: typer.Context,
    email: Annotated[str, typer.Option("--email", help="User email address.")],
    phone: Annotated[str, typer.Option("--phone", help="Spanish mobile number (+34XXXXXXXXX).")],
    document_type: Annotated[
        str,
        typer.Option(
            "--document-type", help="nif, cif, pass, nie, doc_ext, cif_no_r, nif_no_r, or nif_meno."
        ),
    ],
    document_number: Annotated[
        str, typer.Option("--document-number", help="Identity document number.")
    ],
    password: Annotated[
        str, typer.Option("--password", prompt=True, hide_input=True, help="Account password.")
    ],
) -> None:
    """Create a new Indexa user (POST /users; requires JWT platform token)."""
    with _make_client(ctx) as client:
        resp = _handle_api_call(
            client.create_user,
            email=email,
            phone=phone,
            document_type=document_type,
            document_number=document_number,
            password=password,
        )
    emit_json(resp)


def main() -> None:
    app()

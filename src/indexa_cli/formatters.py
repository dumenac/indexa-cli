from __future__ import annotations

import json
import sys
from typing import Any

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

console = Console()
err_console = Console(stderr=True)


def _txt(value: Any, default: str = "-") -> Text:
    """Show an API value as literal text.

    None and empty values become the default (instead of "None"), and square brackets
    stay as typed instead of being read as Rich markup.
    """
    if value is None:
        return Text(default)
    text = str(value).strip()
    return Text(text or default)


def emit_json(payload: Any) -> None:
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def fmt_eur(value: float | int | None, *, signed: bool = False) -> str:
    if value is None:
        return "-"
    prefix = "+" if signed and value > 0 else ""
    if value < 0:
        return f"-€{abs(value):,.2f}"
    return f"{prefix}€{value:,.2f}"


def fmt_signed_eur(value: float | int | None) -> Text:
    if value is None:
        return Text("-", style="dim")
    text = fmt_eur(value, signed=True)
    style = "green" if value > 0 else "red" if value < 0 else "dim"
    return Text(text, style=style)


def fmt_pct(value: float | int | None, *, is_decimal: bool = True, signed: bool = False) -> str:
    if value is None:
        return "-"
    pct = value * 100 if is_decimal else value
    prefix = "+" if signed and pct > 0 else ""
    return f"{prefix}{pct:.2f}%"


def fmt_signed_pct(value: float | int | None, *, is_decimal: bool = True) -> Text:
    if value is None:
        return Text("-", style="dim")
    text = fmt_pct(value, is_decimal=is_decimal, signed=True)
    style = "green" if value > 0 else "red" if value < 0 else "dim"
    return Text(text, style=style)


def render_kv_panel(title: str, rows: list[tuple[str, str | Text]]) -> None:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold dim", no_wrap=True)
    grid.add_column()
    for label, value in rows:
        grid.add_row(label, value if isinstance(value, Text) else _txt(value))
    console.print(Panel(grid, title=title, border_style="blue", expand=False))


def render_me(user: dict[str, Any]) -> None:
    full_name = " ".join(str(p) for p in [user.get("name"), user.get("surname")] if p) or "-"
    document = f"{str(user.get('document_type') or '').upper()} {user.get('document') or ''}"
    render_kv_panel(
        "Indexa User",
        [
            ("Name", full_name),
            ("Email", user.get("email") or user.get("username") or "-"),
            ("Phone", user.get("phone") or "-"),
            ("Document", _txt(document)),
            ("Activated", "Yes" if user.get("is_activated") else "No"),
        ],
    )

    accounts = user.get("accounts") or []
    if accounts:
        render_accounts_table(accounts)

    relations = user.get("accounts_relations") or []
    if relations:
        table = Table(title="Account Relations", box=box.SIMPLE_HEAVY)
        table.add_column("Account", style="bold cyan")
        table.add_column("Relation")
        table.add_column("Holder")
        for rel in relations:
            person = rel.get("person") or {}
            table.add_row(
                _txt(rel.get("account_number")),
                _txt(rel.get("relation")),
                _txt(person.get("name")),
            )
        console.print(table)


def render_accounts_table(
    accounts: list[dict[str, Any]],
    balances: dict[str, dict[str, Any]] | None = None,
) -> None:
    table = Table(title="Accounts", box=box.SIMPLE_HEAVY)
    table.add_column("Account", style="bold cyan")
    table.add_column("Type")
    table.add_column("Status")
    if balances is not None:
        table.add_column("Total Value", justify="right")
        table.add_column("Cash", justify="right")
        table.add_column("Invested", justify="right")

    for acc in accounts:
        acc_num = str(acc.get("account_number") or "")
        row: list[Any] = [
            _txt(acc_num),
            _txt(acc.get("type")),
            _txt(acc.get("status")),
        ]
        if balances is not None:
            pf = (balances.get(acc_num) or {}).get("portfolio") or {}
            row.extend(
                [
                    fmt_eur(pf.get("total_amount")),
                    fmt_eur(pf.get("cash_amount")),
                    fmt_eur(pf.get("instruments_amount")),
                ]
            )
        table.add_row(*row)
    console.print(table)


def render_account_info(account: dict[str, Any]) -> None:
    profile = account.get("profile") or {}
    rows: list[tuple[str, str | Text]] = [
        ("Account", _txt(account.get("account_number"))),
        ("Type", _txt(account.get("account_type") or account.get("type"))),
        ("Funding", _txt(account.get("funding"))),
    ]
    if "selected_risk" in profile or "risk" in profile:
        risk = profile.get("selected_risk")
        rows.append(("Risk Level", _txt(risk if risk is not None else profile.get("risk"))))
    if "provider" in account:
        rows.append(("Provider", _txt(account["provider"])))
    if "status" in account:
        rows.append(("Status", _txt(account["status"])))
    if "created_at" in account:
        rows.append(("Created", _txt(account["created_at"])))
    render_kv_panel("Account Details", rows)


def _extract_positions(portfolio_payload: dict[str, Any]) -> list[dict[str, Any]]:
    positions: list[dict[str, Any]] = []
    for inst_acc in portfolio_payload.get("instrument_accounts") or []:
        positions.extend(inst_acc.get("positions") or [])
    return positions


def render_portfolio(payload: dict[str, Any]) -> None:
    pf = payload.get("portfolio") or {}
    total = pf.get("total_amount")
    cash = pf.get("cash_amount")
    instruments_amt = pf.get("instruments_amount")
    instruments_cost = pf.get("instruments_cost")

    unrealized_pl: float | None = None
    unrealized_pct: float | None = None
    if instruments_amt is not None and instruments_cost:
        unrealized_pl = instruments_amt - instruments_cost
        unrealized_pct = unrealized_pl / instruments_cost

    rows: list[tuple[str, str | Text]] = [
        ("Account", _txt(pf.get("account_number"))),
        ("As Of", _txt(pf.get("date"))),
        ("Total Value", Text(fmt_eur(total), style="bold")),
        ("Invested", fmt_eur(instruments_amt)),
        ("Cash", fmt_eur(cash)),
        ("Cost Basis", fmt_eur(instruments_cost)),
    ]
    if unrealized_pl is not None:
        pl_text = fmt_signed_eur(unrealized_pl)
        if unrealized_pct is not None:
            pl_text.append(f" ({fmt_pct(unrealized_pct, signed=True)})")
        rows.append(("Unrealized P&L", pl_text))

    render_kv_panel("Portfolio Overview", rows)

    positions = _extract_positions(payload)
    if not positions:
        console.print("[dim]No instrument positions.[/dim]")
        return

    denom = sum((p.get("amount") or 0) for p in positions) or total or 0
    table = Table(title="Holdings", box=box.SIMPLE_HEAVY)
    table.add_column("Instrument", style="bold", min_width=18)
    table.add_column("ISIN", style="cyan", no_wrap=True)
    table.add_column("Asset Class")
    table.add_column("Shares", justify="right", no_wrap=True)
    table.add_column("Price", justify="right", no_wrap=True)
    table.add_column("Value", justify="right", no_wrap=True)
    table.add_column("Weight", justify="right", no_wrap=True)

    sorted_positions = sorted(positions, key=lambda p: p.get("amount") or 0, reverse=True)
    for pos in sorted_positions:
        inst = pos.get("instrument") or {}
        amount = pos.get("amount") or 0
        weight = (amount / denom) if denom else None
        isin = inst.get("isin_code") or inst.get("identifier") or "-"
        asset_class = str(inst.get("asset_class") or "-").replace("_", " ")
        titles = pos.get("titles")
        table.add_row(
            _txt(inst.get("name")),
            _txt(isin),
            _txt(asset_class),
            f"{titles:,.4f}" if titles is not None else "-",
            fmt_eur(pos.get("price")),
            fmt_eur(amount),
            fmt_pct(weight),
        )
    console.print(table)


def render_performance(payload: dict[str, Any], *, show_history: bool = False) -> None:
    ret = payload.get("return") or {}
    xirr = ret.get("XIRR")
    if xirr is None:
        xirr = ret.get("money_return_annual")
    rows: list[tuple[str, str | Text]] = [
        ("Time-Weighted Return", fmt_signed_pct(ret.get("time_return"))),
        ("Annualized Return (TWR)", fmt_signed_pct(ret.get("time_return_annual"))),
        ("Money-Weighted (XIRR)", fmt_signed_pct(xirr)),
        ("Last Week", fmt_signed_pct(ret.get("time_return_last_week"))),
        ("Last Month", fmt_signed_pct(ret.get("time_return_last_month"))),
        ("Last Year", fmt_signed_pct(ret.get("time_return_last_year"))),
        ("Total P&L", fmt_signed_eur(ret.get("pl"))),
        ("P&L (Net Tax)", fmt_signed_eur(ret.get("pl_net_tax"))),
        ("Inflows / Outflows", f"{fmt_eur(ret.get('inflows'))} / {fmt_eur(ret.get('outflows'))}"),
        ("Expected Annual Return", fmt_pct(payload.get("plan_expected_return"))),
    ]
    if "volatility" in payload:
        rows.append(("Volatility", fmt_pct(payload.get("volatility"))))

    render_kv_panel("Performance Summary", rows)

    if show_history:
        history = payload.get("history") or {}
        if not history:
            console.print("[dim]No performance history available.[/dim]")
            return
        table = Table(title="Performance History", box=box.SIMPLE_HEAVY)
        table.add_column("Date", style="cyan")
        table.add_column("Index", justify="right")
        table.add_column("Benchmark", justify="right")
        table.add_column("Period Return", justify="right")
        for key in sorted(history.keys()):
            entry = history[key]
            table.add_row(
                _txt(entry.get("date") or key),
                f"{entry['return']:.2f}" if entry.get("return") is not None else "-",
                f"{entry['benchmark']:.2f}" if entry.get("benchmark") is not None else "-",
                fmt_signed_pct(entry.get("percentage_return")),
            )
        console.print(table)


def render_instrument_transactions(txns: list[dict[str, Any]], *, limit: int | None = None) -> None:
    if not txns:
        console.print("[dim]No instrument transactions found.[/dim]")
        return
    rows = txns if limit is None else txns[:limit]
    table = Table(
        title=f"Instrument Transactions ({len(rows)} of {len(txns)})", box=box.SIMPLE_HEAVY
    )
    table.add_column("Date", style="cyan", no_wrap=True)
    table.add_column("Operation")
    table.add_column("Instrument")
    table.add_column("Shares", justify="right", no_wrap=True)
    table.add_column("Price", justify="right", no_wrap=True)
    table.add_column("Amount", justify="right", no_wrap=True)
    table.add_column("Status", no_wrap=True)

    for tx in rows:
        inst = tx.get("instrument") or {}
        titles = tx.get("titles")
        table.add_row(
            _txt(tx.get("date")),
            _txt(tx.get("operation_type")),
            _txt(inst.get("name")),
            f"{titles:,.4f}" if titles is not None else "-",
            fmt_eur(tx.get("price")),
            fmt_eur(tx.get("amount")),
            _txt(tx.get("status")),
        )
    console.print(table)


def render_cash_transactions(txns: list[dict[str, Any]], *, limit: int | None = None) -> None:
    if not txns:
        console.print("[dim]No cash transactions found.[/dim]")
        return
    rows = txns if limit is None else txns[:limit]
    table = Table(title=f"Cash Transactions ({len(rows)} of {len(txns)})", box=box.SIMPLE_HEAVY)
    table.add_column("Date", style="cyan", no_wrap=True)
    table.add_column("Reference", style="dim")
    table.add_column("Operation")
    table.add_column("Amount", justify="right")
    table.add_column("Fees", justify="right")
    table.add_column("Status")

    for tx in rows:
        table.add_row(
            _txt(tx.get("date")),
            _txt(tx.get("reference")),
            _txt(tx.get("operation_type")),
            fmt_signed_eur(tx.get("amount")),
            fmt_eur(tx.get("fees")),
            _txt(tx.get("status")),
        )
    console.print(table)


def render_pending_transactions(payload: dict[str, Any]) -> None:
    orders = payload.get("orders") or []
    transfers = payload.get("transfers") or []
    cash_requests = payload.get("cash_requests") or []

    if not (orders or transfers or cash_requests):
        console.print("[dim]No pending transactions.[/dim]")
        return

    if orders:
        table = Table(title="Pending Orders", box=box.SIMPLE_HEAVY)
        table.add_column("Date", style="cyan")
        table.add_column("Instrument")
        table.add_column("Amount", justify="right")
        table.add_column("Status")
        for order in orders:
            inst = order.get("instrument") or {}
            table.add_row(
                _txt(order.get("date")),
                _txt(inst.get("name")),
                fmt_eur(order.get("amount")),
                _txt(order.get("status")),
            )
        console.print(table)

    if transfers:
        table = Table(title="Pending Transfers", box=box.SIMPLE_HEAVY)
        table.add_column("Date", style="cyan")
        table.add_column("Direction")
        table.add_column("From")
        table.add_column("To")
        table.add_column("Amount", justify="right")
        table.add_column("Status")
        for tr in transfers:
            inst_from = tr.get("instrument_from") or {}
            inst_to = tr.get("instrument_to") or {}
            table.add_row(
                _txt(tr.get("date")),
                _txt(tr.get("direction")),
                _txt(inst_from.get("name")),
                _txt(inst_to.get("name")),
                fmt_eur(tr.get("amount")),
                _txt(tr.get("status")),
            )
        console.print(table)

    if cash_requests:
        table = Table(title="Pending Cash Requests", box=box.SIMPLE_HEAVY)
        table.add_column("Date", style="cyan")
        table.add_column("Type")
        table.add_column("Amount", justify="right")
        table.add_column("Status")
        for cr in cash_requests:
            table.add_row(
                _txt(cr.get("date")),
                _txt(cr.get("type")),
                fmt_eur(cr.get("amount")),
                _txt(cr.get("status")),
            )
        console.print(table)


def render_fiscal_results(payload: dict[str, Any], *, realized_filter: bool | None = None) -> None:
    items = payload.get("fiscal_results") or []
    if realized_filter is not None:
        items = [it for it in items if bool(it.get("realized")) is realized_filter]

    if not items:
        console.print("[dim]No fiscal results matching filter.[/dim]")
        return

    table = Table(title="Fiscal Results", box=box.SIMPLE_HEAVY)
    table.add_column("Date", style="cyan", no_wrap=True)
    table.add_column("Instrument")
    table.add_column("ISIN", style="dim", no_wrap=True)
    table.add_column("Cost", justify="right", no_wrap=True)
    table.add_column("Value", justify="right", no_wrap=True)
    table.add_column("P&L", justify="right", no_wrap=True)
    table.add_column("Realized", no_wrap=True)

    total_cost = 0.0
    total_val = 0.0
    total_pl = 0.0
    for it in items:
        inst = it.get("instrument") or {}
        cost = it.get("cost_amount") or 0.0
        val = it.get("amount") or 0.0
        pl = it.get("profit_loss") or 0.0
        total_cost += cost
        total_val += val
        total_pl += pl
        table.add_row(
            _txt(it.get("date")),
            _txt(inst.get("name")),
            _txt(inst.get("identifier") or inst.get("isin_code")),
            fmt_eur(cost),
            fmt_eur(val),
            fmt_signed_eur(pl),
            "Yes" if it.get("realized") else "No",
        )

    table.add_section()
    table.add_row(
        "Total",
        f"{len(items)} lots",
        "",
        fmt_eur(total_cost),
        fmt_eur(total_val),
        fmt_signed_eur(total_pl),
        "",
    )
    console.print(table)


def render_invoices(invoices: list[dict[str, Any]]) -> None:
    if not invoices:
        console.print("[dim]No invoices found.[/dim]")
        return
    table = Table(title="Invoices", box=box.SIMPLE_HEAVY)
    table.add_column("Period", style="cyan", no_wrap=True)
    table.add_column("Fees", justify="right")
    table.add_column("VAT", justify="right")
    table.add_column("Avg Fee", justify="right")
    table.add_column("Document")

    for inv in invoices:
        doc = inv.get("document") or {}
        period = f"{inv.get('date_from') or '?'} -> {inv.get('date_to') or '?'}"
        table.add_row(
            _txt(period),
            fmt_eur(inv.get("fees")),
            fmt_eur(inv.get("vat")),
            fmt_pct(inv.get("average_fee"), is_decimal=False),
            _txt(doc.get("show_name") or doc.get("showName") or doc.get("name")),
        )
    console.print(table)


def render_documents(payload: dict[str, Any]) -> None:
    sections = [
        ("Account Documents", payload.get("account") or []),
        ("Holder Documents", payload.get("holder") or []),
    ]
    printed = False
    for title, docs in sections:
        if not docs:
            continue
        printed = True
        table = Table(title=title, box=box.SIMPLE_HEAVY)
        table.add_column("ID", style="cyan", justify="right")
        table.add_column("Created", no_wrap=True)
        table.add_column("Type")
        table.add_column("Title")
        table.add_column("Signed")
        for doc in docs:
            table.add_row(
                _txt(doc.get("id")),
                _txt(doc.get("created_at")),
                _txt(doc.get("type")),
                _txt(doc.get("show_name") or doc.get("showName") or doc.get("name")),
                "Yes" if doc.get("signed") else "No",
            )
        console.print(table)
    if not printed:
        console.print("[dim]No documents found.[/dim]")


def render_plan_history(payload: dict[str, Any]) -> None:
    plan_ret = payload.get("plan_return") or {}
    render_kv_panel(
        "Plan Historical Metrics",
        [
            ("Cumulative Return", fmt_signed_pct(plan_ret.get("inicio"), is_decimal=False)),
            ("Annualized Return", fmt_signed_pct(plan_ret.get("inicio_anual"), is_decimal=False)),
            ("Last Period Return", fmt_signed_pct(plan_ret.get("ultimo"), is_decimal=False)),
            ("Volatility", fmt_pct(payload.get("volatility"))),
            ("Benchmark Return", fmt_pct(payload.get("benchmark_return"))),
            (
                "Risk-Free Return",
                fmt_pct(payload.get("risk_free_asset_annual_return"), is_decimal=False),
            ),
            (
                "Sharpe Ratio",
                f"{payload['ratio_sharpe']:.2f}"
                if payload.get("ratio_sharpe") is not None
                else "-",
            ),
        ],
    )


def render_plan_portfolio(payload: dict[str, Any]) -> None:
    fee = payload.get("fee") or {}
    render_kv_panel(
        "Model Portfolio Overview",
        [
            ("Size Tier", _txt(payload.get("size"))),
            ("Expected Annual Return", fmt_pct(payload.get("expected_return"))),
            ("Total Annual Fee", fmt_pct(fee.get("tot"), is_decimal=False)),
            ("Management Fee", fmt_pct(fee.get("discretionary_management"), is_decimal=False)),
            ("Custody Fee", fmt_pct(fee.get("account_custody"), is_decimal=False)),
            ("Funds TER", fmt_pct(fee.get("funds_ter"), is_decimal=False)),
        ],
    )

    instruments = payload.get("instruments") or []
    if instruments:
        table = Table(title="Model Allocation", box=box.SIMPLE_HEAVY)
        table.add_column("Instrument", style="bold")
        table.add_column("ISIN", style="cyan")
        table.add_column("Asset Class")
        table.add_column("Weight", justify="right")
        for entry in sorted(instruments, key=lambda x: x.get("weight") or 0, reverse=True):
            inst = entry.get("instrument") or {}
            table.add_row(
                _txt(inst.get("name")),
                _txt(inst.get("isin_code") or inst.get("identifier")),
                _txt(str(inst.get("asset_class") or "-").replace("_", " ")),
                fmt_pct(entry.get("weight")),
            )
        console.print(table)

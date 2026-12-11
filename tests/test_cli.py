from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from indexa_cli import __version__
from indexa_cli.cli import app
from indexa_cli.client import IndexaClient

runner = CliRunner()

SAMPLE_ME = {
    "username": "ada@example.com",
    "email": "ada@example.com",
    "name": "Ada",
    "surname": "Lovelace",
    "phone": "+34612345678",
    "document_type": "nif",
    "document": "12345678Z",
    "is_activated": True,
    "accounts": [
        {"account_number": "NK1NUTP1", "status": "active", "type": "mutual"},
    ],
    "accounts_relations": [
        {"account_number": "NK1NUTP1", "relation": "owner", "person": {"name": "Ada Lovelace"}},
    ],
}

SAMPLE_PORTFOLIO = {
    "portfolio": {
        "account_number": "NK1NUTP1",
        "cash_amount": 500.0,
        "date": "2026-11-30",
        "instruments_amount": 19500.0,
        "instruments_cost": 16000.0,
        "total_amount": 20000.0,
    },
    "instrument_accounts": [
        {
            "amount": 19500.0,
            "positions": [
                {
                    "amount": 12000.0,
                    "date": "2026-11-30",
                    "price": 240.0,
                    "titles": 50.0,
                    "instrument": {
                        "name": "Vanguard US 500 Stk Idx -Inst",
                        "isin_code": "IE0032126645",
                        "asset_class": "equity_north_america",
                    },
                },
                {
                    "amount": 7500.0,
                    "date": "2026-11-30",
                    "price": 150.0,
                    "titles": 50.0,
                    "instrument": {
                        "name": "Vanguard Global Bond Idx",
                        "isin_code": "IE00B18GC888",
                        "asset_class": "fixed_income_global",
                    },
                },
            ],
        }
    ],
}

SAMPLE_PERFORMANCE = {
    "plan_expected_return": 0.052,
    "volatility": 0.081,
    "return": {
        "time_return": 0.218,
        "time_return_annual": 0.084,
        "time_return_last_week": 0.004,
        "time_return_last_month": -0.011,
        "time_return_last_year": 0.125,
        "XIRR": 0.091,
        "pl": 3500.0,
        "pl_net_tax": 3500.0,
        "inflows": 16500.0,
        "outflows": 0.0,
    },
    "history": {
        "20261031": {
            "date": "2026-10-31",
            "return": 120.5,
            "benchmark": 115.2,
            "percentage_return": 0.012,
        },
    },
}

SAMPLE_FISCAL = {
    "fiscal_results": [
        {
            "date": "2026-11-30",
            "cost_amount": 1000.0,
            "amount": 1250.0,
            "profit_loss": 250.0,
            "realized": False,
            "instrument": {"name": "Vanguard US 500", "identifier": "IE0032126645"},
        },
        {
            "date": "2026-05-10",
            "cost_amount": 500.0,
            "amount": 600.0,
            "profit_loss": 100.0,
            "realized": True,
            "instrument": {"name": "Pictet Europe", "identifier": "LU0188800162"},
        },
    ]
}


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("COLUMNS", "120")
    monkeypatch.delenv("INDEXA_API_TOKEN", raising=False)
    monkeypatch.delenv("INDEXA_ACCOUNT", raising=False)
    monkeypatch.delenv("INDEXA_BASE_URL", raising=False)
    return tmp_path


def _install_mock_api(
    monkeypatch: pytest.MonkeyPatch, routes: dict[tuple[str, str], Any]
) -> list[httpx.Request]:
    """Serve canned JSON per (method, path) and return the list of requests made."""
    recorded: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        key = (request.method, request.url.path)
        if key not in routes:
            return httpx.Response(404, json={"code": 404, "message": f"Unmocked route: {key}"})
        val = routes[key]
        if isinstance(val, tuple):
            status, body = val
            return httpx.Response(status, json=body)
        return httpx.Response(200, json=val)

    transport = httpx.MockTransport(handler)
    orig_init = IndexaClient.__init__

    def patched_init(
        self: IndexaClient,
        token: str,
        base_url: str = "https://api.indexacapital.com",
        timeout: float = 30.0,
        **_: Any,
    ) -> None:
        orig_init(self, token=token, base_url=base_url, timeout=timeout, transport=transport)

    monkeypatch.setattr(IndexaClient, "__init__", patched_init)
    return recorded


def test_version_flag(isolated_env: Path) -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"indexa {__version__}" in result.stdout


def test_auth_login_status_and_logout(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_mock_api(monkeypatch, {("GET", "/users/me"): SAMPLE_ME})

    res = runner.invoke(app, ["auth", "login", "--token", "tok_test_1234567890"])
    assert res.exit_code == 0
    assert "NK1NUTP1" in res.stdout

    status = runner.invoke(app, ["auth", "status", "--json"])
    assert status.exit_code == 0
    parsed = json.loads(status.stdout)
    assert parsed["authenticated"] is True
    assert parsed["default_account"] == "NK1NUTP1"

    out = runner.invoke(app, ["auth", "logout"])
    assert out.exit_code == 0

    status_after = runner.invoke(app, ["auth", "status", "--json"])
    assert json.loads(status_after.stdout)["authenticated"] is False


def test_portfolio_and_summary_auto_discover_single_account(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    _install_mock_api(
        monkeypatch,
        {
            ("GET", "/users/me"): SAMPLE_ME,
            ("GET", "/accounts/NK1NUTP1/portfolio"): SAMPLE_PORTFOLIO,
            ("GET", "/accounts/NK1NUTP1/performance"): SAMPLE_PERFORMANCE,
        },
    )

    pf = runner.invoke(app, ["portfolio"])
    assert pf.exit_code == 0
    assert "€20,000.00" in pf.stdout
    assert "Vanguard US 500" in pf.stdout

    pf_json = runner.invoke(app, ["--json", "portfolio"])
    assert pf_json.exit_code == 0
    assert json.loads(pf_json.stdout)["portfolio"]["total_amount"] == 20000.0

    perf = runner.invoke(app, ["performance", "--history"])
    assert perf.exit_code == 0
    assert "+21.80%" in perf.stdout
    assert "2026-10-31" in perf.stdout

    summary = runner.invoke(app, ["summary", "--json"])
    assert summary.exit_code == 0
    data = json.loads(summary.stdout)
    assert data["account_number"] == "NK1NUTP1"
    assert "portfolio" in data and "performance" in data


def test_multiple_accounts_require_explicit_selection(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    multi_me = {
        **SAMPLE_ME,
        "accounts": [
            {"account_number": "ACC1", "status": "active", "type": "mutual"},
            {"account_number": "ACC2", "status": "active", "type": "pension"},
        ],
    }
    _install_mock_api(monkeypatch, {("GET", "/users/me"): multi_me})

    res = runner.invoke(app, ["portfolio"])
    assert res.exit_code == 1
    assert "ACC1" in res.output and "ACC2" in res.output


def test_fiscal_filter_and_raw_api_command(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    monkeypatch.setenv("INDEXA_ACCOUNT", "NK1NUTP1")
    _install_mock_api(
        monkeypatch,
        {
            ("GET", "/accounts/NK1NUTP1/fiscal-results"): SAMPLE_FISCAL,
            ("GET", "/stats/volume"): {"volume": 1000},
        },
    )

    res = runner.invoke(app, ["account", "fiscal", "--realized", "--json"])
    assert res.exit_code == 0
    lots = json.loads(res.stdout)["fiscal_results"]
    assert len(lots) == 1
    assert lots[0]["realized"] is True

    raw = runner.invoke(app, ["api", "GET", "/stats/volume", "-q", "from=2020-01-01"])
    assert raw.exit_code == 0
    assert json.loads(raw.stdout) == {"volume": 1000}


def test_missing_token_gives_clear_error(isolated_env: Path) -> None:
    res = runner.invoke(app, ["me"])
    assert res.exit_code == 1
    assert "Missing API token" in res.output


def test_tracebacks_never_show_local_variables() -> None:
    # Locals can hold --password and --platform-token values.
    assert app.pretty_exceptions_show_locals is False


def test_broken_config_file_gives_clear_error(isolated_env: Path) -> None:
    cfg_file = isolated_env / "indexa" / "config.toml"
    cfg_file.parent.mkdir(parents=True)
    cfg_file.write_text("token = abc\n", encoding="utf-8")

    for args in (["auth", "status"], ["auth", "logout"], ["config", "set-account", "X"]):
        res = runner.invoke(app, args)
        assert res.exit_code == 1, args
        assert "Config error" in res.output
        assert "not valid TOML" in res.output
        assert isinstance(res.exception, SystemExit)


def test_credential_login_without_token_in_response_fails_cleanly(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_mock_api(monkeypatch, {("POST", "/auth/authenticate"): {"jwt": "unexpected"}})

    res = runner.invoke(
        app,
        [
            "auth",
            "login",
            "--username",
            "ada@example.com",
            "--document",
            "12345678Z",
            "--password",
            "SuperSecretPw1",
            "--platform-token",
            "PLATFORM_JWT_ABC",
        ],
    )
    assert res.exit_code == 1
    assert "did not include a token" in res.output
    assert "SuperSecretPw1" not in res.output
    assert isinstance(res.exception, SystemExit)


def test_login_clears_default_account_from_previous_user(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_b = {**SAMPLE_ME, "accounts": [{"account_number": "ACC_B"}], "accounts_relations": []}
    _install_mock_api(monkeypatch, {("GET", "/users/me"): user_b})
    assert runner.invoke(app, ["config", "set-account", "ACC_A"]).exit_code == 0

    res = runner.invoke(app, ["auth", "login", "--token", "tok_user_b_123456"])
    assert res.exit_code == 0
    assert "Cleared default account ACC_A" in res.output

    status = json.loads(runner.invoke(app, ["auth", "status", "--json"]).stdout)
    assert status["default_account"] == "ACC_B"


def test_login_keeps_default_account_the_user_can_see(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    multi = {**SAMPLE_ME, "accounts": [{"account_number": "ACC1"}, {"account_number": "ACC2"}]}
    _install_mock_api(monkeypatch, {("GET", "/users/me"): multi})
    runner.invoke(app, ["config", "set-account", "ACC2"])

    res = runner.invoke(app, ["auth", "login", "--token", "tok_test_1234567890"])
    assert res.exit_code == 0
    status = json.loads(runner.invoke(app, ["auth", "status", "--json"]).stdout)
    assert status["default_account"] == "ACC2"


def test_refresh_saves_only_when_active_token_is_from_config(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_mock_api(
        monkeypatch,
        {
            ("GET", "/users/me"): SAMPLE_ME,
            ("GET", "/auth/refresh-token"): {"token": "refreshed_token_123456"},
        },
    )
    runner.invoke(app, ["auth", "login", "--token", "stored_token_123456"])

    # Token from the environment: the stored token must not be overwritten.
    monkeypatch.setenv("INDEXA_API_TOKEN", "env_token_1234567890")
    res = runner.invoke(app, ["auth", "refresh"])
    assert res.exit_code == 0
    assert "Not saved" in res.output
    monkeypatch.delenv("INDEXA_API_TOKEN")
    status = json.loads(runner.invoke(app, ["auth", "status", "--json"]).stdout)
    assert status["token_preview"] == "stored...3456"

    # Token from the config file: the refreshed token replaces it.
    res = runner.invoke(app, ["auth", "refresh"])
    assert res.exit_code == 0
    status = json.loads(runner.invoke(app, ["auth", "status", "--json"]).stdout)
    assert status["token_preview"] == "refres...3456"


def test_refresh_without_token_in_response_fails(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env_token_1234567890")
    _install_mock_api(monkeypatch, {("GET", "/auth/refresh-token"): {}})

    res = runner.invoke(app, ["auth", "refresh"])
    assert res.exit_code == 1
    assert "did not include a token" in res.output


def test_unsafe_or_malformed_base_url_is_rejected(isolated_env: Path) -> None:
    res = runner.invoke(app, ["--token", "tok", "--base-url", "http://host:abc", "me"])
    assert res.exit_code == 1
    assert "Invalid base URL" in res.output
    assert isinstance(res.exception, SystemExit)

    res = runner.invoke(app, ["config", "set-base-url", "http://api.indexacapital.com"])
    assert res.exit_code == 1
    assert "plain HTTP" in res.output


def test_bad_token_during_account_discovery_is_a_clean_api_error(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "bad-token")
    _install_mock_api(monkeypatch, {("GET", "/users/me"): (401, {"message": "Invalid token"})})

    res = runner.invoke(app, ["portfolio"])
    assert res.exit_code == 1
    assert "Indexa API error (401)" in res.output
    assert "Invalid token" in res.output
    assert isinstance(res.exception, SystemExit)


def test_api_error_text_with_brackets_is_printed_literally(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    _install_mock_api(
        monkeypatch, {("GET", "/users/me"): (400, {"message": "bad value [/iban] here"})}
    )

    res = runner.invoke(app, ["me"])
    assert res.exit_code == 1
    assert "bad value [/iban] here" in res.output
    assert isinstance(res.exception, SystemExit)


def test_api_values_are_not_parsed_as_markup_or_shown_as_none(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    portfolio = json.loads(json.dumps(SAMPLE_PORTFOLIO))
    portfolio["instrument_accounts"][0]["positions"][0]["instrument"]["name"] = "Fund [acc] EUR"
    portfolio["instrument_accounts"][0]["positions"][1]["instrument"]["asset_class"] = None
    me = {**SAMPLE_ME, "document_type": None, "phone": None}
    _install_mock_api(
        monkeypatch,
        {("GET", "/users/me"): me, ("GET", "/accounts/NK1NUTP1/portfolio"): portfolio},
    )

    pf = runner.invoke(app, ["portfolio"])
    assert pf.exit_code == 0
    assert "Fund [acc] EUR" in pf.stdout
    assert "None" not in pf.stdout

    res = runner.invoke(app, ["me"])
    assert res.exit_code == 0, res.output
    assert "12345678Z" in res.stdout
    assert "None" not in res.stdout


def test_zero_xirr_is_shown_as_zero(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    monkeypatch.setenv("INDEXA_ACCOUNT", "NK1NUTP1")
    perf = json.loads(json.dumps(SAMPLE_PERFORMANCE))
    perf["return"]["XIRR"] = 0.0
    perf["return"]["money_return_annual"] = 0.031
    _install_mock_api(monkeypatch, {("GET", "/accounts/NK1NUTP1/performance"): perf})

    res = runner.invoke(app, ["performance"])
    assert res.exit_code == 0
    xirr_line = next(line for line in res.stdout.splitlines() if "XIRR" in line)
    assert "0.00%" in xirr_line
    assert "3.10%" not in res.stdout


def test_cash_request_type_is_case_insensitive_and_amount_checked(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    monkeypatch.setenv("INDEXA_ACCOUNT", "A1")
    calls = _install_mock_api(monkeypatch, {("POST", "/accounts/A1/cash-requests"): {"id": 1}})
    iban = ["--iban", "ES9121000418450200051332"]

    res = runner.invoke(app, ["account", "request-cash", "--type", "Partial", *iban])
    assert res.exit_code == 2
    assert "--amount is required" in res.output

    res = runner.invoke(app, ["account", "request-cash", "--type", "total", "--amount", "5", *iban])
    assert res.exit_code == 2

    res = runner.invoke(app, ["account", "request-cash", "--type", "everything", *iban])
    assert res.exit_code == 2

    res = runner.invoke(
        app, ["account", "request-cash", "--type", "PARTIAL", "--amount", "100", *iban]
    )
    assert res.exit_code == 0, res.output
    assert [c.method for c in calls] == ["POST"]
    assert b'name="type"\r\n\r\npartial\r\n' in calls[0].content


def test_contribution_periodicity_must_be_a_known_value(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    monkeypatch.setenv("INDEXA_ACCOUNT", "A1")
    calls = _install_mock_api(monkeypatch, {("POST", "/accounts/A1/contributions"): {"id": 1}})
    base = ["account", "add-contribution", "--amount", "100", "--iban", "ES91", "--start-date"]

    res = runner.invoke(app, [*base, "2026/12/01", "--periodicity", "weekly"])
    assert res.exit_code == 2
    assert calls == []

    res = runner.invoke(app, [*base, "2026/12/01", "--periodicity", "Monthly"])
    assert res.exit_code == 0, res.output
    assert json.loads(calls[0].content)["periodicity"] == "monthly"


def test_limit_must_be_positive(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INDEXA_API_TOKEN", "env-token")
    monkeypatch.setenv("INDEXA_ACCOUNT", "A1")
    txns = [{"date": f"2026-11-0{i}", "amount": i} for i in range(1, 6)]
    _install_mock_api(monkeypatch, {("GET", "/accounts/A1/cash-transactions"): txns})

    for bad in ("0", "-2"):
        res = runner.invoke(app, ["account", "cash-transactions", "--limit", bad])
        assert res.exit_code == 2, bad

    res = runner.invoke(app, ["account", "cash-transactions", "--limit", "2", "--json"])
    assert res.exit_code == 0
    assert len(json.loads(res.stdout)) == 2


def test_unreadable_data_file_gives_clear_error(isolated_env: Path) -> None:
    missing = isolated_env / "nope.json"
    res = runner.invoke(app, ["--token", "tok", "profiles", "create", "--data-file", str(missing)])
    assert res.exit_code == 2
    assert "Cannot read" in res.output
    assert isinstance(res.exception, SystemExit)

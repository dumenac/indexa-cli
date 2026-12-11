"""Regenerate the terminal screenshots in docs/images/ used by README.md.

    uv run python scripts/readme_screenshots.py

The real CLI renders every screenshot. The API is a mock transport that serves the
demo data below, so this needs no network access and touches no real account.
"""

from __future__ import annotations

import functools
import io
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx
from rich.console import CONSOLE_SVG_FORMAT, Console
from rich.terminal_theme import TerminalTheme

from indexa_cli import cli, formatters
from indexa_cli.client import IndexaClient

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "images"

# GitHub's own terminal palettes, so the screenshots sit naturally on either theme.
DARK = TerminalTheme(
    (22, 27, 34),
    (230, 237, 243),
    [
        (72, 79, 88),
        (255, 123, 114),
        (63, 185, 80),
        (210, 153, 34),
        (88, 166, 255),
        (188, 140, 255),
        (57, 197, 207),
        (177, 186, 196),
    ],
    [
        (110, 118, 129),
        (255, 161, 152),
        (86, 211, 100),
        (227, 179, 65),
        (121, 192, 255),
        (210, 168, 255),
        (86, 212, 221),
        (255, 255, 255),
    ],
)
LIGHT = TerminalTheme(
    (246, 248, 250),
    (31, 35, 40),
    [
        (36, 41, 47),
        (207, 34, 46),
        (17, 99, 41),
        (154, 103, 0),
        (9, 105, 218),
        (130, 80, 223),
        (27, 124, 131),
        (110, 119, 129),
    ],
    [
        (87, 96, 106),
        (164, 14, 38),
        (26, 127, 55),
        (99, 60, 1),
        (33, 139, 255),
        (164, 117, 249),
        (49, 146, 170),
        (140, 149, 159),
    ],
)

# Images on GitHub can't load web fonts, so use the reader's own monospace font
# instead of Rich's default Fira Code from a CDN. textLength keeps columns aligned.
_FONT_STACK = (
    'ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace'
)
SVG_FORMAT = re.sub(r"    @font-face \{\{.*?\}\}\n", "", CONSOLE_SVG_FORMAT, flags=re.S)
SVG_FORMAT = SVG_FORMAT.replace(
    "font-family: Fira Code, monospace;", f"font-family: {_FONT_STACK};"
)
SVG_FORMAT = SVG_FORMAT.replace("font-family: arial;", "font-family: system-ui, sans-serif;")


def _instrument(name: str, isin: str, asset_class: str) -> dict[str, str]:
    return {"name": name, "isin_code": isin, "identifier": isin, "asset_class": asset_class}


US500 = _instrument("Vanguard US 500 Stock Index", "IE0032126645", "equity_north_america")
EUROPE = _instrument("Vanguard European Stock Index", "IE0007987690", "equity_europe")
EMERGING = _instrument("Vanguard Emerging Markets", "IE0031786696", "equity_emerging")
JAPAN = _instrument("Vanguard Japan Stock Index", "IE0007286036", "equity_japan")
PACIFIC = _instrument("Vanguard Pacific ex-Japan", "IE0007201266", "equity_asia_pacific")
GLOBAL_BOND = _instrument("Vanguard Global Bond Index", "IE00B18GC888", "fixed_income")
EURO_BOND = _instrument("Vanguard Euro Govt Bond Index", "IE0007472990", "fixed_income")

# (instrument, value in EUR, price per share)
POSITIONS = [
    (US500, 14820.55, 68.42),
    (EUROPE, 7412.80, 31.17),
    (EMERGING, 3605.12, 24.86),
    (JAPAN, 1935.40, 27.91),
    (PACIFIC, 1190.08, 33.05),
    (GLOBAL_BOND, 9265.31, 21.38),
    (EURO_BOND, 4102.09, 26.74),
]
INVESTED = round(sum(value for _, value, _ in POSITIONS), 2)
CASH = 412.66
COST = 35180.00

ME = {
    "username": "ada@example.com",
    "email": "ada@example.com",
    "name": "Ada",
    "surname": "Lovelace",
    "document_type": "nif",
    "document": "00000000T",
    "is_activated": True,
    "accounts": [
        {"account_number": "AB12CD34", "type": "mutual", "status": "active"},
        {"account_number": "EF56GH78", "type": "pension", "status": "active"},
    ],
    "accounts_relations": [],
}

PORTFOLIO = {
    "portfolio": {
        "account_number": "AB12CD34",
        "date": "2026-12-10",
        "total_amount": round(INVESTED + CASH, 2),
        "instruments_amount": INVESTED,
        "instruments_cost": COST,
        "cash_amount": CASH,
    },
    "instrument_accounts": [
        {
            "positions": [
                {
                    "instrument": inst,
                    "amount": value,
                    "price": price,
                    "titles": round(value / price, 4),
                }
                for inst, value, price in POSITIONS
            ]
        }
    ],
}

PENSION_PORTFOLIO = {
    "portfolio": {
        "account_number": "EF56GH78",
        "total_amount": 18306.52,
        "instruments_amount": 18120.40,
        "cash_amount": 186.12,
    }
}

PERFORMANCE = {
    "plan_expected_return": 0.0541,
    "volatility": 0.0912,
    "return": {
        "time_return": 0.2614,
        "time_return_annual": 0.0688,
        "XIRR": 0.0652,
        "time_return_last_week": 0.0037,
        "time_return_last_month": -0.0094,
        "time_return_last_year": 0.1121,
        "pl": round(INVESTED - COST, 2),
        "pl_net_tax": 5792.59,
        "inflows": 35592.66,
        "outflows": 0.0,
    },
    "history": {
        key: {"date": date, "return": index, "benchmark": bench, "percentage_return": change}
        for key, date, index, bench, change in [
            ("20260630", "2026-06-30", 118.21, 116.90, 0.0142),
            ("20260731", "2026-07-31", 119.64, 118.02, 0.0121),
            ("20260831", "2026-08-31", 117.93, 116.48, -0.0143),
            ("20260930", "2026-09-30", 121.30, 119.75, 0.0286),
            ("20261031", "2026-10-31", 124.76, 122.61, 0.0285),
            ("20261130", "2026-11-30", 126.14, 123.88, 0.0111),
        ]
    },
}

FISCAL = {
    "fiscal_results": [
        {
            "date": date,
            "instrument": inst,
            "cost_amount": cost,
            "amount": value,
            "profit_loss": round(value - cost, 2),
            "realized": False,
        }
        for date, inst, cost, value in [
            ("2023-03-15", US500, 4200.00, 6105.32),
            ("2023-09-14", US500, 4100.00, 5381.07),
            ("2024-03-14", EUROPE, 3150.00, 3921.44),
            ("2024-06-13", EMERGING, 2900.00, 3605.12),
            ("2024-09-12", GLOBAL_BOND, 4600.00, 4718.90),
            ("2025-03-13", JAPAN, 1700.00, 1935.40),
            ("2025-09-11", EURO_BOND, 4050.00, 4102.09),
        ]
    ]
}

CASH_TRANSACTIONS = [
    {
        "date": date,
        "reference": ref,
        "operation_type": op,
        "amount": amount,
        "fees": fees,
        "status": "completed",
    }
    for date, ref, op, amount, fees in [
        ("2026-12-02", "CT-208977", "Fund subscription", -497.34, 0.0),
        ("2026-12-01", "CT-208841", "Periodic contribution", 500.00, 0.0),
        ("2026-11-04", "CT-207255", "Fund subscription", -499.12, 0.0),
        ("2026-11-03", "CT-207102", "Periodic contribution", 500.00, 0.0),
        ("2026-10-31", "CT-206630", "Management fee", -41.87, 41.87),
        ("2026-10-02", "CT-205560", "Fund subscription", -498.71, 0.0),
        ("2026-10-01", "CT-205418", "Periodic contribution", 500.00, 0.0),
        ("2026-09-02", "CT-204381", "Fund subscription", -499.40, 0.0),
    ]
]

ROUTES: dict[tuple[str, str], Any] = {
    ("GET", "/users/me"): ME,
    ("GET", "/accounts/AB12CD34/portfolio"): PORTFOLIO,
    ("GET", "/accounts/EF56GH78/portfolio"): PENSION_PORTFOLIO,
    ("GET", "/accounts/AB12CD34/performance"): PERFORMANCE,
    ("GET", "/accounts/AB12CD34/fiscal-results"): FISCAL,
    ("GET", "/accounts/AB12CD34/cash-transactions"): CASH_TRANSACTIONS,
}

# (file name, command line, terminal width)
SHOTS = [
    ("portfolio", "indexa portfolio", 114),
    ("performance", "indexa performance --history", 84),
    ("accounts", "indexa account list --balances", 84),
    ("fiscal", "indexa account fiscal --unrealized", 112),
    ("cash", "indexa account cash-transactions --limit 6", 84),
]


def _mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        body = ROUTES.get((request.method, request.url.path))
        if body is None:
            return httpx.Response(404, json={"message": f"No demo data for {request.url.path}"})
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


def capture(command: str, width: int) -> Console:
    console = Console(
        record=True,
        width=width,
        file=io.StringIO(),
        force_terminal=True,
        color_system="truecolor",
        legacy_windows=False,
    )
    formatters.console = console
    cli.console = console
    console.print(f"[bold green]$[/] [bold]{command}[/]", highlight=False)
    exit_code = cli.app(args=command.split()[1:], prog_name="indexa", standalone_mode=False)
    if exit_code:
        sys.exit(f"{command!r} exited with {exit_code}")
    return console


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as config_home:
        os.environ.update(
            {
                "XDG_CONFIG_HOME": config_home,
                "INDEXA_API_TOKEN": "demo-token",
                "INDEXA_ACCOUNT": "AB12CD34",
            }
        )
        os.environ.pop("INDEXA_BASE_URL", None)
        cli.IndexaClient = functools.partial(IndexaClient, transport=_mock_transport())

        for name, command, width in SHOTS:
            console = capture(command, width)
            for suffix, theme in (("dark", DARK), ("light", LIGHT)):
                path = OUT_DIR / f"{name}-{suffix}.svg"
                console.save_svg(
                    str(path),
                    title=command,
                    theme=theme,
                    clear=False,
                    code_format=SVG_FORMAT,
                    unique_id=f"indexa-{name}-{suffix}",
                )
                print(f"wrote {path.relative_to(OUT_DIR.parent.parent)}")


if __name__ == "__main__":
    main()

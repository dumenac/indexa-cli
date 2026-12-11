from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from indexa_cli.client import IndexaAPIError, IndexaClient


def _recorder_client(
    responses: dict[tuple[str, str], tuple[int, Any]] | None = None,
    default_body: Any = None,
) -> tuple[IndexaClient, list[httpx.Request]]:
    recorded: list[httpx.Request] = []
    mapping = responses or {}

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        key = (request.method, request.url.path)
        if key in mapping:
            status, body = mapping[key]
            return httpx.Response(status, json=body)
        return httpx.Response(200, json=default_body if default_body is not None else {"ok": True})

    client = IndexaClient(token="test-jwt-token", transport=httpx.MockTransport(handler))
    return client, recorded


def test_auth_and_user_endpoints() -> None:
    client, calls = _recorder_client(
        {
            ("POST", "/auth/authenticate"): (200, {"token": "new-tok"}),
            ("GET", "/auth/refresh-token"): (200, {"token": "refreshed-tok"}),
            ("POST", "/users"): (200, {"email": "u@example.com"}),
            ("GET", "/users/me"): (200, {"email": "u@example.com", "accounts": []}),
        }
    )
    with client:
        assert client.authenticate("u@example.com", "12345678A", "Pass1234")["token"] == "new-tok"
        assert client.refresh_token()["token"] == "refreshed-tok"
        assert (
            client.create_user("u@example.com", "+34600111222", "nif", "12345678A", "Pass1234")[
                "email"
            ]
            == "u@example.com"
        )
        assert client.get_me()["email"] == "u@example.com"

    assert all(req.headers["X-AUTH-TOKEN"] == "test-jwt-token" for req in calls)
    assert json.loads(calls[2].content)["document"] == {"type": "nif", "number": "12345678A"}


def test_questions_and_profiles_endpoints() -> None:
    client, calls = _recorder_client()
    with client:
        client.calculate_risk("mutual", {"goal": 3, "age": 32})
        client.create_profile(
            {"type": "mutual", "provider": "CECA", "risk": 7, "investment": 5000, "answers": {}}
        )
        client.get_profile("prof-1")
        client.update_profile("prof-1", {"risk": 8})
        client.open_account_from_profile("prof-1", "u@example.com")

    assert [(r.method, r.url.path) for r in calls] == [
        ("POST", "/questions/mutual/calculate-risk"),
        ("POST", "/profiles"),
        ("GET", "/profiles/prof-1"),
        ("POST", "/profiles/prof-1"),
        ("POST", "/profiles/prof-1/open-account"),
    ]


def test_account_read_and_write_endpoints(tmp_path: Path) -> None:
    sample_pdf = tmp_path / "proof.pdf"
    sample_pdf.write_bytes(b"%PDF-1.4 mock")

    client, calls = _recorder_client()
    with client:
        client.get_account("NK1NUTP1")
        client.get_holders("NK1NUTP1")
        client.add_holder("NK1NUTP1", {"person": {"info": {"name": "Ada"}}})
        client.add_transfer(
            "NK1NUTP1", from_code="IE0032126645", percentage=100, expected_amount=5000.0
        )
        client.add_contribution(
            "NK1NUTP1",
            amount=300,
            iban="ES9121000418450200051332",
            periodicity="monthly",
            start_date="2026\\02\\01",
        )
        client.add_bank_account("NK1NUTP1", iban="ES9121000418450200051332", outgoing=True)
        client.upload_bank_document(
            "NK1NUTP1",
            iban="ES9121000418450200051332",
            file_path=sample_pdf,
            doc_type="bank_account_ownership",
            name="proof",
        )
        client.get_cash_requests("NK1NUTP1")
        client.add_cash_request(
            "NK1NUTP1", request_type="partial", iban="ES9121000418450200051332", amount=250.5
        )
        client.get_documents("NK1NUTP1", signup=True)
        client.upload_document("NK1NUTP1", file_path=sample_pdf, doc_type="bank_account_signature")
        client.get_fiscal_results("NK1NUTP1")
        client.get_invoices("NK1NUTP1")
        client.get_performance("NK1NUTP1")
        client.get_portfolio("NK1NUTP1")
        client.get_instrument_transactions(
            "NK1NUTP1", from_date="2026-01-01 00:00:00", include_from_date=True
        )
        client.get_cash_transactions("NK1NUTP1")
        client.get_pending_transactions("NK1NUTP1")

    expected_paths = [
        ("GET", "/accounts/NK1NUTP1"),
        ("GET", "/accounts/NK1NUTP1/holders"),
        ("POST", "/accounts/NK1NUTP1/holders"),
        ("POST", "/accounts/NK1NUTP1/transfers"),
        ("POST", "/accounts/NK1NUTP1/contributions"),
        ("POST", "/accounts/NK1NUTP1/bank-account"),
        ("POST", "/accounts/NK1NUTP1/bank-account/ES9121000418450200051332/document"),
        ("GET", "/accounts/NK1NUTP1/cash-requests"),
        ("POST", "/accounts/NK1NUTP1/cash-requests"),
        ("GET", "/accounts/NK1NUTP1/documents"),
        ("POST", "/accounts/NK1NUTP1/documents"),
        ("GET", "/accounts/NK1NUTP1/fiscal-results"),
        ("GET", "/accounts/NK1NUTP1/invoices"),
        ("GET", "/accounts/NK1NUTP1/performance"),
        ("GET", "/accounts/NK1NUTP1/portfolio"),
        ("GET", "/accounts/NK1NUTP1/instrument-transactions"),
        ("GET", "/accounts/NK1NUTP1/cash-transactions"),
        ("GET", "/accounts/NK1NUTP1/pending-transactions"),
    ]
    assert [(r.method, r.url.path) for r in calls] == expected_paths

    # Verify multipart endpoints actually send multipart/form-data.
    for idx in (5, 6, 8, 10):
        assert calls[idx].headers["content-type"].startswith("multipart/form-data")

    assert calls[9].url.params["signup"] == "true"
    assert calls[15].url.params["from_date"] == "2026-01-01 00:00:00"
    assert calls[15].url.params["include_from_date"] == "true"


def test_plans_and_stats_endpoints() -> None:
    client, calls = _recorder_client()
    with client:
        client.get_plan_history(
            product="mutual", risk=8, investment=50000, provider="INV", style="capitalization"
        )
        client.get_plan_portfolio(
            product="mutual",
            risk=8,
            investment=50000,
            periodic_investment=200,
            provider="INV",
            style="capitalization",
        )
        client.get_stats_performance(
            from_date="2025-01-01",
            to_date="2025-12-31",
            product="mutual",
            risk=8,
            size="medium",
            country="esp",
        )
        client.get_stats_volume(from_date="2020-01-01")

    assert [(r.method, r.url.path) for r in calls] == [
        ("GET", "/plans/mutual/8/history/50000/INV/capitalization"),
        ("GET", "/plans/mutual/8/portfolio/50000/200/INV/capitalization"),
        ("GET", "/stats/performance"),
        ("GET", "/stats/volume"),
    ]
    assert calls[2].url.params["from"] == "2025-01-01"
    assert calls[2].url.params["risk"] == "8"
    assert calls[3].url.params["from"] == "2020-01-01"
    assert "to" not in calls[3].url.params


def test_api_error_surfaces_status_and_message() -> None:
    client, _ = _recorder_client(
        {("GET", "/users/me"): (403, {"code": 403, "message": "Invalid credentials."})}
    )
    with client, pytest.raises(IndexaAPIError) as exc_info:
        client.get_me()
    assert exc_info.value.status_code == 403
    assert exc_info.value.message == "Invalid credentials."


def test_redirect_is_reported_instead_of_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"location": "https://api.indexacapital.com/users/me"})

    with IndexaClient(token="tok", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(IndexaAPIError, match="Unexpected redirect") as excinfo:
            client.get_me()
    assert excinfo.value.status_code == 301


def test_non_json_success_body_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"})

    with IndexaClient(token="tok", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(IndexaAPIError, match="Expected a JSON response.*text/html"):
            client.get_me()

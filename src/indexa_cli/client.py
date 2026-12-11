from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from indexa_cli.config import DEFAULT_BASE_URL


class IndexaAPIError(Exception):
    def __init__(self, status_code: int, message: str, payload: Any = None) -> None:
        self.status_code = status_code
        self.message = message
        self.payload = payload
        super().__init__(f"HTTP {status_code}: {message}")


class IndexaClient:
    """Thin client for the Indexa Capital REST API v1 (https://api.indexacapital.com)."""

    def __init__(
        self,
        token: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.token = token
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={
                "X-AUTH-TOKEN": token,
                "Accept": "application/json",
            },
            transport=transport,
        )

    def __enter__(self) -> IndexaClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        files: Any = None,
    ) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None}
        response = self._client.request(
            method.upper(),
            path,
            params=clean_params or None,
            json=json_body,
            files=files,
        )
        if response.is_error:
            message = response.reason_phrase or "Request failed"
            payload: Any = None
            try:
                payload = response.json()
                if isinstance(payload, dict) and "message" in payload:
                    message = str(payload["message"])
            except ValueError:
                if response.text.strip():
                    message = response.text.strip()
            raise IndexaAPIError(response.status_code, message, payload)

        if response.is_redirect:
            # Redirects aren't followed, so the token never leaves the configured host.
            location = response.headers.get("location", "another URL")
            raise IndexaAPIError(
                response.status_code,
                f"Unexpected redirect to {location}. Check the base URL.",
            )

        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            content_type = response.headers.get("content-type", "unknown content type")
            raise IndexaAPIError(
                response.status_code,
                f"Expected a JSON response but got {content_type}. Check the base URL.",
            ) from exc

    # Authentication

    def authenticate(self, username: str, document: str, password: str) -> dict[str, Any]:
        return self.request(
            "POST",
            "/auth/authenticate",
            json_body={"username": username, "document": document, "password": password},
        )

    def refresh_token(self) -> dict[str, Any]:
        return self.request("GET", "/auth/refresh-token")

    # Questionnaire

    def calculate_risk(self, product: str, answers: dict[str, Any]) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/questions/{product}/calculate-risk",
            json_body=answers,
        )

    # Profiles

    def create_profile(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", "/profiles", json_body=payload)

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        return self.request("GET", f"/profiles/{profile_id}")

    def update_profile(self, profile_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.request("POST", f"/profiles/{profile_id}", json_body=payload)

    def open_account_from_profile(self, profile_id: str, email: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/profiles/{profile_id}/open-account",
            json_body={"email": email},
        )

    # Users

    def create_user(
        self,
        email: str,
        phone: str,
        document_type: str,
        document_number: str,
        password: str,
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            "/users",
            json_body={
                "email": email,
                "phone": phone,
                "document": {"type": document_type, "number": document_number},
                "password": password,
            },
        )

    def get_me(self) -> dict[str, Any]:
        return self.request("GET", "/users/me")

    # Accounts

    def get_account(self, account_number: str) -> dict[str, Any]:
        return self.request("GET", f"/accounts/{account_number}")

    def get_holders(self, account_number: str) -> Any:
        return self.request("GET", f"/accounts/{account_number}/holders")

    def add_holder(self, account_number: str, payload: dict[str, Any]) -> Any:
        return self.request("POST", f"/accounts/{account_number}/holders", json_body=payload)

    def add_transfer(
        self,
        account_number: str,
        *,
        from_code: str,
        percentage: int,
        external_bank_account: str | None = None,
        expected_amount: float | None = None,
        marketer_from: str | None = None,
    ) -> Any:
        body: dict[str, Any] = {"from_code": from_code, "percentage": percentage}
        if external_bank_account is not None:
            body["external_bank_account"] = external_bank_account
        if expected_amount is not None:
            body["expected_amount"] = expected_amount
        if marketer_from is not None:
            body["marketer_from"] = marketer_from
        return self.request("POST", f"/accounts/{account_number}/transfers", json_body=body)

    def add_contribution(
        self,
        account_number: str,
        *,
        amount: int,
        iban: str,
        periodicity: str,
        start_date: str,
    ) -> Any:
        return self.request(
            "POST",
            f"/accounts/{account_number}/contributions",
            json_body={
                "amount": amount,
                "iban": iban,
                "periodicity": periodicity,
                "start_date": start_date,
            },
        )

    def add_bank_account(self, account_number: str, *, iban: str, outgoing: bool) -> Any:
        # Indexa expects multipart/form-data even without a file upload.
        fields = [
            ("iban", (None, iban)),
            ("outgoing", (None, "true" if outgoing else "false")),
        ]
        return self.request("POST", f"/accounts/{account_number}/bank-account", files=fields)

    def upload_bank_document(
        self,
        account_number: str,
        *,
        iban: str,
        file_path: Path,
        doc_type: str,
        name: str | None = None,
    ) -> Any:
        with file_path.open("rb") as fh:
            multipart: list[tuple[str, Any]] = [
                ("file", (file_path.name, fh, "application/octet-stream")),
                ("type", (None, doc_type)),
            ]
            if name:
                multipart.append(("name", (None, name)))
            return self.request(
                "POST",
                f"/accounts/{account_number}/bank-account/{iban}/document",
                files=multipart,
            )

    def get_cash_requests(self, account_number: str) -> Any:
        return self.request("GET", f"/accounts/{account_number}/cash-requests")

    def add_cash_request(
        self,
        account_number: str,
        *,
        request_type: str,
        iban: str,
        amount: float | None = None,
    ) -> Any:
        fields: list[tuple[str, Any]] = [
            ("type", (None, request_type)),
            ("iban", (None, iban)),
        ]
        if amount is not None:
            fields.append(("amount", (None, str(amount))))
        return self.request("POST", f"/accounts/{account_number}/cash-requests", files=fields)

    def get_documents(self, account_number: str, *, signup: bool | None = None) -> dict[str, Any]:
        params = {"signup": "true" if signup else "false"} if signup is not None else None
        return self.request("GET", f"/accounts/{account_number}/documents", params=params)

    def upload_document(
        self,
        account_number: str,
        *,
        file_path: Path,
        doc_type: str,
        name: str | None = None,
    ) -> Any:
        with file_path.open("rb") as fh:
            multipart: list[tuple[str, Any]] = [
                ("file", (file_path.name, fh, "application/octet-stream")),
                ("type", (None, doc_type)),
            ]
            if name:
                multipart.append(("name", (None, name)))
            return self.request(
                "POST",
                f"/accounts/{account_number}/documents",
                files=multipart,
            )

    def get_fiscal_results(self, account_number: str) -> dict[str, Any]:
        return self.request("GET", f"/accounts/{account_number}/fiscal-results")

    def get_invoices(self, account_number: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/accounts/{account_number}/invoices")

    def get_performance(self, account_number: str) -> dict[str, Any]:
        return self.request("GET", f"/accounts/{account_number}/performance")

    def get_portfolio(self, account_number: str) -> dict[str, Any]:
        return self.request("GET", f"/accounts/{account_number}/portfolio")

    def get_instrument_transactions(
        self,
        account_number: str,
        *,
        from_date: str | None = None,
        include_from_date: bool | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if from_date is not None:
            params["from_date"] = from_date
        if include_from_date is not None:
            params["include_from_date"] = "true" if include_from_date else "false"
        return self.request(
            "GET",
            f"/accounts/{account_number}/instrument-transactions",
            params=params or None,
        )

    def get_cash_transactions(self, account_number: str) -> list[dict[str, Any]]:
        return self.request("GET", f"/accounts/{account_number}/cash-transactions")

    def get_pending_transactions(self, account_number: str) -> dict[str, Any]:
        return self.request("GET", f"/accounts/{account_number}/pending-transactions")

    # Plans

    def get_plan_history(
        self,
        *,
        product: str,
        risk: int,
        investment: int,
        provider: str,
        style: str,
    ) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/plans/{product}/{risk}/history/{investment}/{provider}/{style}",
        )

    def get_plan_portfolio(
        self,
        *,
        product: str,
        risk: int,
        investment: int,
        periodic_investment: int,
        provider: str,
        style: str,
    ) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/plans/{product}/{risk}/portfolio/{investment}/{periodic_investment}/{provider}/{style}",
        )

    # Stats

    def get_stats_performance(
        self,
        *,
        from_date: str,
        product: str,
        to_date: str | None = None,
        risk: int | None = None,
        size: str | None = None,
        style: str | None = None,
        locale: str | None = None,
        country: str | None = None,
    ) -> Any:
        return self.request(
            "GET",
            "/stats/performance",
            params={
                "from": from_date,
                "to": to_date,
                "product": product,
                "risk": risk,
                "size": size,
                "style": style,
                "locale": locale,
                "country": country,
            },
        )

    def get_stats_volume(
        self,
        *,
        from_date: str,
        to_date: str | None = None,
    ) -> Any:
        return self.request(
            "GET",
            "/stats/volume",
            params={"from": from_date, "to": to_date},
        )

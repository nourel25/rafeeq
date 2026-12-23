"""Talk to the Rafeeq API the way any other app would."""

import os

import httpx

API_URL = os.environ.get("RAFEEQ_API_URL", "http://127.0.0.1:8000")
TIMEOUT_SECONDS = 120


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def log_in(username: str, password: str) -> dict | None:
    """The token and the name, or None if the login is wrong."""
    body = {"username": username, "password": password}
    response = httpx.post(f"{API_URL}/login/staff", json=body, timeout=TIMEOUT_SECONDS)
    if response.status_code == 401:
        return None
    return response.raise_for_status().json()


def get_list(token: str, path: str) -> list[dict]:
    response = httpx.get(
        f"{API_URL}{path}", headers=_headers(token), timeout=TIMEOUT_SECONDS
    )
    return response.raise_for_status().json()


def decide_refund(token: str, refund_id: int, decision: dict) -> httpx.Response:
    """The caller handles the status: 409 means someone decided first."""
    return httpx.post(
        f"{API_URL}/approvals/{refund_id}",
        json=decision,
        headers=_headers(token),
        timeout=TIMEOUT_SECONDS,
    )

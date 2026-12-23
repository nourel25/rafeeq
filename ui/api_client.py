"""Talk to the Rafeeq API the way any other app would."""

import json
import os
from collections.abc import Iterable, Iterator

import httpx

API_URL = os.environ.get("RAFEEQ_API_URL", "http://127.0.0.1:8000")
TIMEOUT_SECONDS = 120


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, dict]]:
    """Turn `event:` and `data:` lines into (event name, data) pairs."""
    event = "message"
    for line in lines:
        if line.startswith("event:"):
            event = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            yield event, json.loads(line.removeprefix("data:"))
            event = "message"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def post(path: str, body: dict, headers: dict | None = None) -> httpx.Response:
    return httpx.post(
        f"{API_URL}{path}", json=body, headers=headers, timeout=TIMEOUT_SECONDS
    )


def get(path: str, token: str) -> httpx.Response:
    response = httpx.get(
        f"{API_URL}{path}", headers=bearer(token), timeout=TIMEOUT_SECONDS
    )
    return response.raise_for_status()


def send_code(phone: str) -> str | None:
    """The code itself, because the demo has no SMS provider. None if it was not sent."""
    response = post("/login/code", {"phone": phone})
    return response.raise_for_status().json()["demo_code"]


def log_in(path: str, body: dict) -> dict | None:
    """The token and the name, or None if the code or password is wrong."""
    response = post(path, body)
    if response.status_code == 401:
        return None
    return response.raise_for_status().json()


def chat_events(token: str, body: dict) -> Iterator[tuple[str, dict]]:
    """`body` has a `message` or a `confirmation`, and the `conversation_id`."""
    with httpx.stream(
        "POST",
        f"{API_URL}/chat",
        json=body,
        headers=bearer(token),
        timeout=TIMEOUT_SECONDS,
    ) as response:
        response.raise_for_status()
        yield from parse_sse(response.iter_lines())


def get_conversation(token: str, conversation_id: str) -> dict:
    return get(f"/chat/{conversation_id}", token).json()


def get_steps(token: str, conversation_id: str) -> list[dict]:
    """What the agent did for each message. Empty when the API is not in demo mode."""
    try:
        return get(f"/chat/{conversation_id}/steps", token).json()
    except httpx.HTTPStatusError as error:
        if error.response.status_code != 404:
            raise
        return []


def pending_refunds(token: str) -> list[dict]:
    return get("/approvals", token).json()


def decide_refund(token: str, refund_id: int, decision: dict) -> httpx.Response:
    """The caller handles the status: 409 means someone decided first."""
    return post(f"/approvals/{refund_id}", decision, bearer(token))

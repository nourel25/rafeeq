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


def chat_events(customer_id: int, body: dict) -> Iterator[tuple[str, dict]]:
    """`body` has a `message` or a `confirmation`, and the `conversation_id`."""
    headers = {"X-Customer-Id": str(customer_id)}
    with httpx.stream(
        "POST", f"{API_URL}/chat", json=body, headers=headers, timeout=TIMEOUT_SECONDS
    ) as response:
        response.raise_for_status()
        yield from parse_sse(response.iter_lines())


def get_conversation(customer_id: int, conversation_id: str) -> dict:
    headers = {"X-Customer-Id": str(customer_id)}
    response = httpx.get(
        f"{API_URL}/chat/{conversation_id}", headers=headers, timeout=TIMEOUT_SECONDS
    )
    return response.raise_for_status().json()


def staff_headers(staff_key: str) -> dict[str, bytes]:
    # As bytes, because a key typed in Arabic by mistake is not a valid str header.
    return {"X-Staff-Key": staff_key.encode()}


def pending_refunds(staff_key: str) -> list[dict]:
    response = httpx.get(
        f"{API_URL}/approvals",
        headers=staff_headers(staff_key),
        timeout=TIMEOUT_SECONDS,
    )
    return response.raise_for_status().json()


def decide_refund(staff_key: str, refund_id: int, decision: dict) -> httpx.Response:
    """The caller handles the status: 409 means someone decided first."""
    return httpx.post(
        f"{API_URL}/approvals/{refund_id}",
        json=decision,
        headers=staff_headers(staff_key),
        timeout=TIMEOUT_SECONDS,
    )

"""Talk to the Rafeeq API the way any customer app would: POST /chat, read SSE."""

import json
from collections.abc import Iterable, Iterator

import httpx


def parse_sse(lines: Iterable[str]) -> Iterator[tuple[str, dict]]:
    """Turn `event:` and `data:` lines into (event name, data) pairs."""
    event = "message"
    for line in lines:
        if line.startswith("event:"):
            event = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            yield event, json.loads(line.removeprefix("data:"))
            event = "message"


def chat_events(
    api_url: str, customer_id: int, message: str, conversation_id: str | None
) -> Iterator[tuple[str, dict]]:
    body = {"message": message, "conversation_id": conversation_id}
    headers = {"X-Customer-Id": str(customer_id)}
    with httpx.stream(
        "POST", f"{api_url}/chat", json=body, headers=headers, timeout=120
    ) as response:
        response.raise_for_status()
        yield from parse_sse(response.iter_lines())

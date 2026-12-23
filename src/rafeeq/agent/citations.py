"""Keep only citations that a search in this conversation really returned.

The prompt asks for this too, but models still make up ids or cite tool names, so
it is also checked in code, both in the saved reply and while it streams.
"""

import json
import re

from langchain_core.messages import BaseMessage, ToolMessage

_BRACKETS = re.compile(r"\s?[\[【]([^\[\]【】]*)[\]】]")
# Words joined by - or _, like "returns-general" or "get_order_status". A tracking
# number in brackets has neither, and has to stay. "invoices" is the one policy file
# with a single word as its name.
_SOURCE_ID = re.compile(r"[A-Za-z]+(?:[-_][A-Za-z0-9]+)+|invoices")
_EMPTY_SOURCE_LINE = re.compile(r"\n*(?:المصدر|المصادر|Sources?)\s*:?\s*$")
_LONGEST_CITATION = 200


def retrieved_sources(messages: list[BaseMessage]) -> set[str]:
    sources = set()
    for message in messages:
        if isinstance(message, ToolMessage) and message.name == "search_policies":
            results = json.loads(message.text).get("results", [])
            sources |= {result["source"] for result in results}
    return sources


def split_ids(inside: str) -> list[str] | None:
    """The ids in "a, b", or None when the brackets hold ordinary text."""
    # Models sometimes make the id bold: [**FAQ-002**].
    ids = [part.strip(" *`") for part in re.split(r"[,،;]", inside)]
    return ids if all(_SOURCE_ID.fullmatch(part) for part in ids) else None


def clean_citations(text: str, allowed: set[str]) -> tuple[str, list[str]]:
    """The text without unknown citations, and the ones that were removed."""
    removed: list[str] = []

    def keep_known(match: re.Match) -> str:
        ids = split_ids(match[1])
        if ids is None:
            return match[0]
        known = [source for source in ids if source in allowed]
        removed.extend(source for source in ids if source not in allowed)
        space = match[0][0] if match[0][0].isspace() else ""
        return f"{space}[{', '.join(known)}]" if known else ""

    cleaned = _BRACKETS.sub(keep_known, text)
    if removed:
        cleaned = _EMPTY_SOURCE_LINE.sub("", cleaned)
    return cleaned, removed


class CitationStream:
    """Clean a reply that arrives in pieces, by holding back an open bracket."""

    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed
        self.held = ""

    def feed(self, piece: str) -> str:
        text = self.held + piece
        start = max(text.rfind("["), text.rfind("【"))
        still_open = start >= 0 and not re.search(r"[\]】]", text[start:])
        if still_open and len(text) - start < _LONGEST_CITATION:
            # The space before it goes too, if the citation is dropped.
            if start and text[start - 1].isspace():
                start -= 1
        elif text[-1:].isspace():
            start = len(text) - 1  # An open bracket may be next.
        else:
            start = len(text)
        self.held, text = text[start:], text[:start]
        return clean_citations(text, self.allowed)[0]

    def finish(self) -> str:
        rest, self.held = self.held, ""
        return rest

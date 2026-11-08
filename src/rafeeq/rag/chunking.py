"""Turn the knowledge base files into chunks ready for embedding."""

import re
from dataclasses import dataclass
from pathlib import Path

from rafeeq.rag.normalize_ar import normalize_ar

_FAQ_ENTRY = re.compile(
    r"^### (FAQ-\d{3}): (.+?)\n(.*?)(?=^##|\Z)", re.MULTILINE | re.DOTALL
)
_ARABIC_LETTER = re.compile("[\u0600-\u06ff]")


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_id: str
    source_id: str
    lang: str
    text: str
    text_norm: str


def _make_chunk(chunk_id: str, source_id: str, lang: str, text: str) -> Chunk:
    text = text.strip()
    return Chunk(chunk_id, source_id, lang, text, normalize_ar(text))


def _split_front_matter(raw: str) -> tuple[dict[str, str], str]:
    _, header, body = raw.split("---\n", 2)
    meta = {}
    for line in header.splitlines():
        key, value = line.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta, body


def load_policies(folder: Path) -> list[Chunk]:
    chunks = []
    for path in sorted(folder.glob("*.md")):
        meta, body = _split_front_matter(path.read_text(encoding="utf-8"))
        chunks.append(_make_chunk(f"{meta['id']}#0", meta["id"], meta["lang"], body))
    return chunks


def load_faq(path: Path) -> list[Chunk]:
    _, body = _split_front_matter(path.read_text(encoding="utf-8"))
    chunks = []
    for faq_id, question, answer in _FAQ_ENTRY.findall(body):
        lang = "ar" if _ARABIC_LETTER.search(question) else "en"
        chunks.append(_make_chunk(f"{faq_id}#0", faq_id, lang, f"{question}\n{answer}"))
    return chunks


def load_kb(kb_dir: Path) -> list[Chunk]:
    return load_policies(kb_dir / "policies") + load_faq(kb_dir / "faq.md")

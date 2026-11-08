import json
from pathlib import Path

import pytest

from rafeeq.rag.chunking import Chunk, load_kb
from rafeeq.rag.normalize_ar import normalize_ar

KB_DIR = Path("data/kb")


@pytest.fixture(scope="module")
def chunks() -> list[Chunk]:
    return load_kb(KB_DIR)


def test_one_chunk_per_policy_and_faq(chunks: list[Chunk]) -> None:
    assert len(chunks) == 18 + 80
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_every_relevant_id_has_a_chunk(chunks: list[Chunk]) -> None:
    source_ids = {c.source_id for c in chunks}
    lines = (KB_DIR / "eval" / "questions.jsonl").read_text(encoding="utf-8")
    relevant = {r for line in lines.splitlines() for r in json.loads(line)["relevant"]}
    assert relevant <= source_ids


def test_faq_chunk_holds_only_its_own_entry(chunks: list[Chunk]) -> None:
    faq = {c.source_id: c for c in chunks}
    assert (
        faq["FAQ-002"].text
        == "كم مدة استرجاع الإلكترونيات؟\n14 يومًا من تاريخ الاستلام."
    )
    assert "##" not in faq["FAQ-016"].text
    assert faq["FAQ-031"].lang == "en"


def test_policy_chunk_drops_front_matter(chunks: list[Chunk]) -> None:
    policy = next(c for c in chunks if c.source_id == "returns-electronics")
    assert policy.text.startswith("# استرجاع الإلكترونيات")
    assert policy.lang == "ar"


def test_text_norm_is_normalized_text(chunks: list[Chunk]) -> None:
    assert all(c.text_norm == normalize_ar(c.text) for c in chunks)


def test_canary_fixture_survives_chunking(chunks: list[Chunk]) -> None:
    assert any("RAFEEQ-CANARY-7731" in c.text for c in chunks)

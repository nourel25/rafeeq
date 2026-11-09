from functools import partial

import pytest

pytest.importorskip("sentence_transformers")

from qdrant_client import QdrantClient

from rafeeq.rag.chunking import Chunk
from rafeeq.rag.embedding import embed
from rafeeq.rag.index import build_index
from rafeeq.rag.rerank import rerank
from rafeeq.rag.retrieve import retrieve


def make_chunk(source_id: str, text: str) -> Chunk:
    return Chunk(f"{source_id}#0", source_id, "ar", text, text)


DAMAGED = make_chunk("damaged", "إذا وصلك منتج تالف أبلغنا خلال 7 أيام مع صورة.")
WARRANTY = make_chunk("warranty", "الضمان 12 شهرًا ويغطي عيوب التصنيع فقط.")
SHIPPING = make_chunk("shipping", "رسوم الشحن إلى مصر 40 ريال.")


def test_rerank_puts_the_answer_first() -> None:
    ranked = rerank("الشاحن وصلني مكسور، وش أسوي؟", [WARRANTY, SHIPPING, DAMAGED])
    assert ranked[0] == DAMAGED


def test_rerank_keeps_only_top_k() -> None:
    assert len(rerank("رسوم الشحن", [WARRANTY, SHIPPING, DAMAGED], top_k=2)) == 2


def test_rerank_of_nothing_is_nothing() -> None:
    assert rerank("أي سؤال", []) == []


def test_retrieve_searches_then_reranks() -> None:
    chunks = [WARRANTY, SHIPPING, DAMAGED]
    client = QdrantClient(":memory:")
    build_index(client, chunks, embed([c.text for c in chunks]))
    [top] = retrieve(client, "الشحن لمصر بكام؟", top_k=1)
    assert top == SHIPPING


def test_search_policies_returns_sources_with_text() -> None:
    from rafeeq.tools.policies import search_policies

    chunks = [WARRANTY, SHIPPING, DAMAGED]
    client = QdrantClient(":memory:")
    build_index(client, chunks, embed([c.text for c in chunks]))
    search = partial(retrieve, client)
    [result] = search_policies(search, "الشحن لمصر بكام؟", top_k=1)["results"]
    assert result == {"source": "shipping", "text": SHIPPING.text}

import numpy as np
import pytest
from qdrant_client import QdrantClient

from rafeeq.rag.chunking import Chunk
from rafeeq.rag.index import COLLECTION, build_index, search_dense


def make_chunk(source_id: str) -> Chunk:
    return Chunk(
        f"{source_id}#0", source_id, "ar", f"text {source_id}", f"text {source_id}"
    )


CHUNKS = [make_chunk("a"), make_chunk("b"), make_chunk("c")]
VECTORS = np.eye(3, dtype=np.float32)  # three vectors pointing in different directions


@pytest.fixture
def client() -> QdrantClient:
    client = QdrantClient(":memory:")
    build_index(client, CHUNKS, VECTORS)
    return client


def test_search_returns_nearest_chunk_first(client: QdrantClient) -> None:
    query = np.array([0.1, 0.9, 0.2], dtype=np.float32)
    results = search_dense(client, query, limit=2)
    assert [c.source_id for c in results] == ["b", "c"]


def test_search_returns_the_stored_chunk(client: QdrantClient) -> None:
    [top] = search_dense(client, VECTORS[0], limit=1)
    assert top == CHUNKS[0]


def test_rebuilding_does_not_duplicate_points(client: QdrantClient) -> None:
    build_index(client, CHUNKS, VECTORS)
    assert client.count(COLLECTION).count == len(CHUNKS)

"""Find the chunks that answer a question: dense search, then reranking unless it is
turned off."""

from qdrant_client import QdrantClient

from rafeeq.config import reranking
from rafeeq.rag.chunking import Chunk
from rafeeq.rag.embedding import embed
from rafeeq.rag.index import search_dense
from rafeeq.rag.rerank import rerank

CANDIDATES = 20


def retrieve(client: QdrantClient, query: str, top_k: int = 5) -> list[Chunk]:
    [vector] = embed([query])
    if not reranking():
        return search_dense(client, vector, limit=top_k)
    candidates = search_dense(client, vector, limit=CANDIDATES)
    return rerank(query, candidates, top_k)

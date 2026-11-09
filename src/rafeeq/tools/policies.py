"""Search the store policies and FAQ, and return the passages with their sources."""

from qdrant_client import QdrantClient

from rafeeq.rag.retrieve import retrieve


def search_policies(client: QdrantClient, query: str, top_k: int = 3) -> dict:
    return {
        "results": [
            {"source": chunk.source_id, "text": chunk.text}
            for chunk in retrieve(client, query, top_k=top_k)
        ]
    }

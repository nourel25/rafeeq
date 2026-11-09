"""Search the store policies and FAQ, and return the passages with their sources."""

from collections.abc import Callable

from rafeeq.rag.chunking import Chunk

Retriever = Callable[..., list[Chunk]]


def search_policies(retrieve: Retriever, query: str, top_k: int = 3) -> dict:
    """`retrieve(query, top_k=...)` is passed in, so this module never loads the models."""
    return {
        "results": [
            {"source": chunk.source_id, "text": chunk.text}
            for chunk in retrieve(query, top_k=top_k)
        ]
    }

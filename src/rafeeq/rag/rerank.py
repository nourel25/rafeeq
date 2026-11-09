"""Reorder candidate chunks by reading each one together with the question."""

from functools import cache

import numpy as np
import torch
from sentence_transformers import CrossEncoder

from rafeeq.rag.chunking import Chunk

MODEL_NAME = "BAAI/bge-reranker-v2-m3"
MAX_TOKENS = 512


@cache
def _load_model() -> CrossEncoder:
    if torch.cuda.is_available():
        return CrossEncoder(
            MODEL_NAME,
            device="cuda",
            max_length=MAX_TOKENS,
            model_kwargs={"dtype": torch.float16},
        )
    return CrossEncoder(MODEL_NAME, device="cpu", max_length=MAX_TOKENS)


def rerank(query: str, chunks: list[Chunk], top_k: int = 5) -> list[Chunk]:
    if not chunks:
        return []
    scores = _load_model().predict([(query, c.text) for c in chunks], batch_size=32)
    order = np.argsort(-scores, kind="stable")[:top_k]
    return [chunks[i] for i in order]

"""Turn text into dense vectors with bge-m3."""

from functools import cache

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

MODEL_NAME = "BAAI/bge-m3"
DIMENSIONS = 1024
MAX_TOKENS = 512


@cache
def _load_model() -> SentenceTransformer:
    if torch.cuda.is_available():
        model = SentenceTransformer(
            MODEL_NAME, device="cuda", model_kwargs={"dtype": torch.float16}
        )
    else:
        model = SentenceTransformer(MODEL_NAME, device="cpu")
    model.max_seq_length = MAX_TOKENS
    return model


def embed(texts: list[str]) -> np.ndarray:
    vectors = _load_model().encode(texts, batch_size=16, normalize_embeddings=True)
    return vectors.astype(np.float32)

"""Store chunks and their vectors in Qdrant, and search them."""

import uuid
from dataclasses import asdict

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from rafeeq.rag.chunking import Chunk

COLLECTION = "kb"
DENSE = "dense"


def point_id(chunk: Chunk) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk.chunk_id))


def build_index(client: QdrantClient, chunks: list[Chunk], vectors: np.ndarray) -> None:
    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config={
            DENSE: VectorParams(size=vectors.shape[1], distance=Distance.COSINE)
        },
    )
    client.upsert(
        COLLECTION,
        points=[
            PointStruct(id=point_id(c), vector={DENSE: v.tolist()}, payload=asdict(c))
            for c, v in zip(chunks, vectors, strict=True)
        ],
    )


def search_dense(
    client: QdrantClient, query: np.ndarray, limit: int = 5
) -> list[Chunk]:
    hits = client.query_points(
        COLLECTION, query=query.tolist(), using=DENSE, limit=limit
    )
    return [Chunk(**hit.payload) for hit in hits.points]

"""Build the Qdrant index from data/kb. Run: uv run --group ml python -m rafeeq.rag.ingest"""

import argparse
import os
from pathlib import Path

from qdrant_client import QdrantClient

from rafeeq.config import reranking
from rafeeq.rag.chunking import load_kb
from rafeeq.rag.embedding import embed
from rafeeq.rag.index import COLLECTION, build_index
from rafeeq.rag.rerank import rerank

KB_DIR = Path("data/kb")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--if-missing", action="store_true", help="do nothing if the index exists"
    )
    args = parser.parse_args()
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"))
    # An index without chunks is left behind when an earlier run stopped halfway.
    exists = client.collection_exists(COLLECTION) and client.count(COLLECTION).count
    if args.if_missing and exists:
        print(f"'{COLLECTION}' has {exists} chunks already")
        return

    chunks = load_kb(KB_DIR)
    vectors = embed([c.text for c in chunks])
    # Indexing does not need the reranker. This downloads it, so that the API can
    # start with both models on disk.
    if reranking():
        rerank("warm up", chunks[:1])
    build_index(client, chunks, vectors)
    print(f"Indexed {client.count(COLLECTION).count} chunks into '{COLLECTION}'.")


if __name__ == "__main__":
    main()

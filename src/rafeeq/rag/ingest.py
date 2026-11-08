"""Build the Qdrant index from data/kb. Run: uv run --group ml python -m rafeeq.rag.ingest"""

import os
from pathlib import Path

from qdrant_client import QdrantClient

from rafeeq.rag.chunking import load_kb
from rafeeq.rag.embedding import embed
from rafeeq.rag.index import COLLECTION, build_index

KB_DIR = Path("data/kb")


def main() -> None:
    chunks = load_kb(KB_DIR)
    vectors = embed([c.text for c in chunks])
    client = QdrantClient(url=os.environ.get("QDRANT_URL", "http://127.0.0.1:6333"))
    build_index(client, chunks, vectors)
    print(f"Indexed {client.count(COLLECTION).count} chunks into '{COLLECTION}'.")


if __name__ == "__main__":
    main()

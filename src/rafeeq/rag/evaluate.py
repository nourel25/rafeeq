"""Measure retrieval on data/kb/eval/questions.jsonl, per dialect.

Run from the project folder:
    uv run --group ml python -m rafeeq.rag.evaluate
    uv run --group ml python -m rafeeq.rag.evaluate --dense-only
"""

import argparse
import json
from pathlib import Path

from qdrant_client import QdrantClient

from rafeeq.config import reranking
from rafeeq.rag.chunking import load_kb
from rafeeq.rag.embedding import embed
from rafeeq.rag.index import build_index, search_dense
from rafeeq.rag.metrics import K_VALUES, first_hit, summarize_by_dialect
from rafeeq.rag.retrieve import retrieve

KB_DIR = Path("data/kb")
QUESTIONS = KB_DIR / "eval" / "questions.jsonl"
DEPTH = 20
DIALECTS = ("eg", "sa", "mx", "all")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dense-only", action="store_true", help="skip reranking")
    args = parser.parse_args()

    chunks = load_kb(KB_DIR)
    client = QdrantClient(":memory:")
    build_index(client, chunks, embed([c.text for c in chunks]))

    def search(question: str) -> list[str]:
        if args.dense_only:
            [vector] = embed([question])
            found = search_dense(client, vector, limit=DEPTH)
        else:
            found = retrieve(client, question, top_k=DEPTH)
        return [c.source_id for c in found]

    lines = QUESTIONS.read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    ranks = [first_hit(search(q["question"]), q["relevant"]) for q in questions]
    results = summarize_by_dialect([q["dialect"] for q in questions], ranks)

    dense_only = args.dense_only or not reranking()
    mode = "dense only" if dense_only else f"dense top-{DEPTH} + rerank"
    print(f"Retrieval on {len(questions)} questions ({mode})\n")
    header = ["dialect", *(f"Hit@{k}" for k in K_VALUES), "MRR"]
    print("| " + " | ".join(header) + " |")
    print("|" + " --- |" * len(header))
    for dialect in DIALECTS:
        r = results[dialect]
        cells = [f"{r[f'hit@{k}']:.3f}" for k in K_VALUES] + [f"{r['mrr']:.3f}"]
        print(f"| {dialect} | " + " | ".join(cells) + " |")

    misses = [
        (q, rank) for q, rank in zip(questions, ranks) if rank is None or rank > 5
    ]
    print(f"\nNot in the top 5 ({len(misses)}):")
    for q, rank in misses:
        print(f"- {q['id']} (rank {rank}): {q['question']}")


if __name__ == "__main__":
    main()

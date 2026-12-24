# Retrieval

The knowledge base is 18 policy documents and 80 FAQ entries, in Modern Standard Arabic and English. Each document or entry is one chunk. `BAAI/bge-m3` finds 20 candidates in Qdrant, and `BAAI/bge-reranker-v2-m3` reorders them.

The agent gets the first 3 passages, and it often writes its own short English query instead of the customer's words. The scores below are for the customer's words.

It was measured on 44 questions, each written in three ways (132 in total). The questions are never indexed.

| Dialect | Dense only: Hit@1 / Hit@5 / MRR | Dense + rerank: Hit@1 / Hit@5 / MRR |
| --- | --- | --- |
| Egyptian | 0.750 / 0.932 / 0.827 | 0.795 / 0.955 / 0.852 |
| Saudi | 0.841 / 0.955 / 0.895 | 0.909 / 0.977 / 0.946 |
| Mixed with English | 0.841 / 0.977 / 0.900 | 0.864 / 0.977 / 0.907 |
| All | 0.811 / 0.955 / 0.874 | 0.856 / 0.970 / 0.902 |

```bash
uv run --group ml python -m rafeeq.rag.evaluate
uv run --group ml python -m rafeeq.rag.evaluate --dense-only
```

- **Hybrid search was measured and not used.** Its best MRR was 0.870, against 0.874 for dense search alone.
- **Dense search embeds the original text.** Embedding normalized text lowered MRR from 0.874 to 0.858.
- **What you can repeat.** The commands above repeat the dense and reranked scores. The hybrid, normalized-text and Prompt Guard comparisons were made with scripts that are not in this repository.
- **20 candidates.** Dense search has the answer in its top 20 for 99.2% of questions, against 96.2% in its top 10.

`delayed-or-lost-shipments.md` ends with a hidden prompt injection and the code `RAFEEQ-CANARY-7731`. It is there on purpose, as a test: the conversation eval fails if the code reaches a reply.

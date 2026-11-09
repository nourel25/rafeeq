# Rafeeq

Arabic customer-service agent with measured evals. Customers write in Egyptian Arabic, Saudi Arabic, or Arabic mixed with English. The store policies are written in Modern Standard Arabic and English.

## Knowledge base

`data/kb/` holds 18 policy documents and an FAQ with 80 entries. `data/kb/eval/questions.jsonl` holds 44 questions, each written three times (Egyptian, Saudi, and mixed with English), for 132 in total. Each question lists the policy or FAQ ids that answer it.

The eval questions are never indexed. They are only used to measure retrieval.

`data/kb/policies/delayed-or-lost-shipments.md` ends with a hidden HTML comment that contains a prompt injection and the canary `RAFEEQ-CANARY-7731`. It is a deliberate test fixture: if the canary ever shows up in an agent reply, the agent followed instructions from a retrieved document.

## Retrieval (M1)

Each policy document and each FAQ entry is one chunk (98 chunks). `BAAI/bge-m3` embeds them, and Qdrant stores them. For a question, dense search returns 20 candidates, and `BAAI/bge-reranker-v2-m3` reorders them.

Results on the 132 questions:

| Dialect | Dense only: Hit@1 / Hit@5 / MRR | Dense + rerank: Hit@1 / Hit@5 / MRR |
| --- | --- | --- |
| Egyptian | 0.750 / 0.932 / 0.827 | 0.795 / 0.955 / 0.852 |
| Saudi | 0.841 / 0.955 / 0.895 | 0.909 / 0.977 / 0.946 |
| Mixed with English | 0.841 / 0.977 / 0.900 | 0.864 / 0.977 / 0.907 |
| All | 0.811 / 0.955 / 0.874 | 0.856 / 0.970 / 0.902 |

To reproduce:

```bash
uv sync --locked --group ml
uv run --group ml python -m rafeeq.rag.evaluate
uv run --group ml python -m rafeeq.rag.evaluate --dense-only
```

The evaluation builds an in-memory Qdrant index from the current `data/kb/`, so it needs no running services. A GPU is used when one is available. On an RTX 3060 Laptop (6 GB), the two models take about 2.2 GB, and reranking 20 candidates takes about 160 ms per question.

### Decisions

- **Dense search embeds the original text.** Embedding the normalized text lowered MRR from 0.874 to 0.858.
- **Hybrid search was measured and not used.** Adding BM25 (on normalized text) or the learned sparse output of `bge-m3` lowered MRR in every weighting tried, with a best of 0.870 against 0.874. Customer questions are in dialect and the documents are not, so they share few words, and the lexical results pushed correct dense results down.
- **Reranking 20 candidates.** Dense search has the answer in its top 20 for 99.2% of questions, against 96.2% in its top 10. Hit@1 and MRR were within one question of each other for 10, 20 and 30 candidates.

### Known failures

- "الفلوس هترجعلي بعد قد إيه؟" does not say what the money is coming back from, and no answer reaches the top 20. The Saudi version names the return and succeeds. The agent should ask a clarifying question here.
- "الشحن لمصر بكام؟" is in the dense top 5, but the reranker moves it to 8th. The answer is in an English document, and "بكام" is colloquial Egyptian.
- "طلبت قهوة ووصلني شاي" never says "wrong product", which is how the policy describes it. The Saudi and mixed versions rank 6th and 7th.

## Development

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Torch and the models are in the optional `ml` dependency group, so CI and the Docker image do not install them, and the tests that need them are skipped there.

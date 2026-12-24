# Running it

The quick start with Docker is in the [README](../README.md#run-it).

## Docker

The first start took 9 minutes on the laptop used here, with this image already built and the Postgres and Qdrant images already downloaded. Most of it is the 2.3 GB embedding model, and indexing the policies on the CPU. The image itself is 1.8 GB and takes longer to build the first time. Later starts took under a minute. The API uses about 0.9 GB of memory, and up to 2.3 GB while it indexes.

Docker uses dense search without the reranker, because on a CPU the reranker did not finish 20 candidates in 45 seconds. Hit@1 falls from 0.856 to 0.811 and Hit@5 from 0.970 to 0.955 ([retrieval](retrieval.md)). The [conversation results](../README.md#results) were measured with the reranker, not with this setup.

The store is made up, and its date is always 1 November 2026, so that return windows and late orders stay the same in every run.

To start the demo over, reset the store and log in again:

```bash
docker compose run --rm setup python -m data.seed --reset
```

## Without Docker for the app

This way uses the reranker too. You also need [uv](https://docs.astral.sh/uv/) and a GPU: it was only tested on one with 6 GB. The two retrieval models are a 4.5 GB download on the first run.

```bash
docker compose up -d postgres qdrant
uv sync --locked --group ml --group ui
uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m data.seed
uv run --env-file .env python -m rafeeq.rag.ingest
```

Then the API and the staff page, in two terminals:

```bash
uv run --env-file .env uvicorn rafeeq.api.main:app --port 8000
uv run --env-file .env python -m streamlit run ui/staff.py --server.address 127.0.0.1
```

## Tests

```bash
uv run ruff check .
uv run pytest
```

Most tests need no Docker, no models and no API keys: they use SQLite and a scripted LLM. `tests/test_postgres.py` runs when `RAFEEQ_TEST_DATABASE_URL` points at a migrated database, as it does in CI.

The eval with real conversations is in [evaluation](evaluation.md#run-the-eval).

## Login

- A customer logs in with a phone number and a 6-digit code. The code works once, for 5 minutes and 5 tries, and the database only keeps its HMAC.
- Staff have their own accounts, with passwords hashed by scrypt. The name on a refund decision and in the audit log comes from the login, not from the request.
- Both get a signed token (JWT, HS256): 2 hours for a customer, 8 for staff. It carries the role, so a customer's token never opens the staff endpoints. The customer number comes only from the token, and the agent's tools read it from there, never from the LLM.
- A token cannot be cancelled before it expires.

## Tracing

With Langfuse keys in `.env`, every turn is a trace with its nodes, LLM calls, tokens and tool calls, and the turns of a conversation share a session. Without the keys, or when Langfuse is down, the chat works the same.

```bash
docker compose --profile langfuse up -d        # needs about 2 GB of memory
```

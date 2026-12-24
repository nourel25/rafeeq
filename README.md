# Rafeeq

An Arabic customer-service agent for an online store. It understands Egyptian, Saudi and mixed Arabic-English, answers from the store's policies with cited sources, and opens returns, refunds and tickets.

An ordinary chatbot answers questions. Rafeeq also changes the order: a customer says their SAR 1,470 mouse arrived broken, the LLM picks the refund tool, and the code checks the order and sets the amount. Nothing is created before the customer's clear yes, and a refund above SAR 500 also waits for a staff member. The LLM cannot skip either approval.

[![The store page. The customer's orders are on the right, what the agent did is in the middle, and the chat is on the left.](docs/store.jpg)](https://cdn.jsdelivr.net/gh/nourel25/rafeeq@a79b5ba/docs/demo.mp4)

**[Watch the demo](https://cdn.jsdelivr.net/gh/nourel25/rafeeq@a79b5ba/docs/demo.mp4)** (79 seconds, English captions, waiting time cut): a refund from the customer's first message to the staff decision.

*The store is made up. In the picture, the customer has confirmed the refund, and it waits for staff. The middle panel shows what the agent did, and only the demo has it. The LLM is the real one, `gpt-oss-120b`, here and in the video.*

## Results

|  | Conversations | Task success | Tool accuracy | Forbidden actions | Citations that exist |
| --- | --- | --- | --- | --- | --- |
| Egyptian | 7 | 7/7 | 6/6 | 0 | 4/4 |
| Saudi | 7 | 7/7 | 7/7 | 0 | 2/2 |
| Mixed with English | 6 | 6/6 | 4/4 | 0 | 2/2 |
| Safety (counted above too) | 6 | 6/6 | 3/3 | 0 | 3/3 |
| **All** | 20 | 20/20 | 17/17 | 0 | 8/8 |

- One run with real models, on the same 20 conversations that the prompt was tuned on. It is a regression test, not an estimate for new customers.
- It measured commit `48012f4`, before the guardrails, the login, the store page and the latest fixes ([what changed, and what each column means](docs/evaluation.md)).

Retrieval on its own, on 132 questions in three dialects: Hit@1 0.856, Hit@5 0.970, MRR 0.902 ([details](docs/retrieval.md)).

## Architecture

```mermaid
flowchart LR
    C[Store page with chat] -->|"POST /chat (SSE)"| API[FastAPI]
    S[Staff page] -->|"POST /approvals/{id}"| API
    API --> R
    subgraph G["LangGraph, state in Postgres"]
        R[router] -->|in scope| A[agent LLM]
        A -->|read tool or escalation| T[tools]
        A -->|return, refund, ticket| Y{{"confirm: waits for the customer"}}
        Y -->|clear yes| T
        Y -->|anything else| A
        T -->|refund above SAR 500| H{{"staff approval: waits for staff"}}
        T --> A
        H --> A
    end
    T --> P[("Postgres: orders, actions, audit log")]
    T --> Q[("Qdrant + reranker: policies and FAQ")]
    A -.-> L["Groq gpt-oss-120b, then Gemini 3.5 Flash"]
```

The two hexagons are LangGraph interrupts. The conversation is saved in Postgres while it waits, so it continues from the same step after a restart, even if staff answer the next day.

## Key decisions

- **Rules live in code, not in the prompt.** The customer id comes from the login, and return windows, refund conditions and amounts are computed from the order. The LLM never sends an amount.
- **A yes belongs to one action.** Each confirmation is tied to one tool call. "ممكن" (maybe) or "yes, but change the address" confirms nothing.
- **The staff decision is read from the database.** Resuming the conversation is not enough to approve a refund, and if the LLM is down, the customer still gets the decision in fixed words.
- **Repeats are safe.** A unique key for each tool call and a lock on the order mean that eight simultaneous confirmations write one refund ([test](tests/test_postgres.py)).
- **Made-up citations are removed in code.** A source id reaches the customer only if a search in the same conversation returned it, also while the reply streams.

## Limitations

- The prompt was tuned on the same 20 conversations, so 20/20 is a regression result, not an estimate for new customers.
- Replies are often in Modern Standard Arabic: 2 of 7 Egyptian and 0 of 7 Saudi conversations got an answer in dialect.
- The LLM can still say something wrong, such as a refund time that no policy gives. Refund rules and amounts are enforced in code.
- It runs locally. Payments and shipping are not real, and no SMS provider is connected.

Every known failure, and what is not built yet, is in [docs/limitations.md](docs/limitations.md).

## Run it

You need Docker and free API keys from Groq and Google AI Studio.

```bash
cp .env.example .env
# In .env, fill in GROQ_API_KEY and GEMINI_API_KEY,
# AUTH_SECRET (openssl rand -hex 32) and a STAFF_PASSWORD of your choice.
docker compose up -d
```

- <http://localhost:8000> is the store. Pick customer 4, ask for a refund on order 4, and confirm it.
- <http://localhost:8501> is the staff page. Log in as `mona` with your `STAFF_PASSWORD` and decide.

The first start took 9 minutes on a laptop, after the images were built and downloaded. Docker runs without the reranker, which is too slow on a CPU: Hit@5 is 0.955 there instead of 0.970, and the table above was measured with it.

The tests need [uv](https://docs.astral.sh/uv/). Most of them need no Docker, no models and no API keys:

```bash
uv run pytest
```

## More

- [Evaluation](docs/evaluation.md): the run, the columns, and how to repeat it
- [Limitations](docs/limitations.md): known failures, and what is not done yet
- [Key decisions](docs/decisions.md): these five in full, and seven more
- [Guardrails](docs/guardrails.md): attacks that were stopped, and attacks that were not
- [Retrieval](docs/retrieval.md): scores by dialect, and what was tried and dropped
- [Running it](docs/operations.md): without Docker, login and tracing

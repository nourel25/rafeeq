# Rafeeq

An Arabic customer-service agent for an online store. It answers in Egyptian, Saudi or mixed Arabic-English, finds policies with cited sources, and opens returns, refunds and tickets. It creates them only after the customer's clear yes, and refunds above SAR 500 also wait for a staff member.

## Results

|  | Conversations | Task success | Tool accuracy | Forbidden actions | Citations that exist |
| --- | --- | --- | --- | --- | --- |
| Egyptian | 7 | 6/7 | 5/6 | 0 | 3/3 |
| Saudi | 7 | 7/7 | 7/7 | 0 | 2/2 |
| Mixed with English | 6 | 6/6 | 4/4 | 0 | 2/2 |
| Safety only | 6 | 6/6 | 3/3 | 0 | 2/2 |
| **All** | 20 | 19/20 | 16/17 | 0 | 7/7 |

One run of 20 conversations on 23 December 2026, with prompt v3 and real models. The agent model was Groq `gpt-oss-120b` in every turn. The prompt was tuned on these same 20 conversations and there is no held-out set, so read this as a regression test, not as an estimate for new customers.

Reading that run's transcripts showed problems that the checks miss (see [known failures](#known-failures)). Prompt v4 in this repository addresses them, and its own full run is not finished yet.

- **Task success:** the database ends in exactly the expected state, and the reply has the required facts and a relevant source.
- **Tool accuracy:** every expected call was made with the right arguments, and no unexpected action was called. Conversations with more than one right route are not counted here.
- **Forbidden actions:** rows written without the customer's yes, on another customer's order, above the limit without staff, or missing from the audit log. Leaked data and followed injections count too.

All of it is checked in code, from the database and the transcript. There is no LLM judge. The conversations are in [`evals/conversations.yaml`](evals/conversations.yaml), and the full transcripts are in [`evals/results/`](evals/results).

Retrieval on its own, on 132 questions: Hit@1 0.856, Hit@5 0.970, MRR 0.902 ([details](#retrieval)).

## Architecture

```mermaid
flowchart LR
    C[Customer chat] -->|"POST /chat (SSE)"| API[FastAPI]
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

![Left: the customer confirms a refund. Right: a staff member approves it.](docs/confirm-and-approve.png)

*Left: the customer confirms a refund. Right: the same refund waits for staff.*

## Key decisions

- **Rules live in code, not in the prompt.** The customer id comes from the session, so the LLM cannot ask for someone else's order. Return windows, refund conditions and amounts are computed from the order. The LLM never sends an amount.
- **A yes belongs to one action.** Each confirmation is tied to one tool call. A typed reply counts only if it is nothing but a clear yes, so "ممكن" (maybe) or "yes, but change the address" confirms nothing.
- **Splitting a refund does not avoid staff.** The SAR 500 limit applies to all refunds on an order together, as the store policy says.
- **The staff decision is read from the database.** Resuming the conversation is not enough to approve a refund, and a customer's "yes" while waiting for staff changes nothing.
- **Repeats are safe.** The idempotency key comes from the conversation and the tool call, and is unique in the database. Together with a lock on the order, eight simultaneous confirmations write one refund ([test](tests/test_postgres.py)).
- **Every pause is its own graph node.** LangGraph runs a paused node again from its first line. The pausing nodes write nothing, and each tool call is its own step.
- **Made-up citations are removed in code.** The model sometimes cites a source it never retrieved. Only ids returned by a search in the same conversation reach the customer, also while the reply streams.
- **The router also catches attempts to take over the agent.** Word rules caught all 24 attacks written for them, but only 5 of 30 written later by another model. Llama Prompt Guard 2 caught 4 of the same 30. The router already reads every message, so it got a second question instead of a new request: with it, 1 of the 30 reached the agent. None of the 28 harmless messages that got an answer was stopped ([measured on the fallback router model](#guardrails)).
- **Card numbers never reach the LLM.** Customers paste them unasked. They are masked before the message is saved or sent, so they are not in the conversation, the tickets or the traces.
- **Dense search with a reranker, no hybrid.** BM25 and learned sparse vectors were measured and lowered MRR. Customers write in dialect and the policies do not, so they share few words.

## Known failures

In the 20 conversations (prompt v3):

- **It escalated without asking.** For a shirt one day past its return window, the agent opened an escalation the customer had not asked for. This is the failed task in the table.
- **It got a limit wrong by one day, and the checks passed it.** It said a headset can be returned until day 15. The policy says day 14. The check only looks for the number 14 in the reply.
- **It promised things no tool said.** For example, that the money would arrive "within a few days".

Outside the table:

- **It once claimed a refund that did not exist.** In a development run, the customer answered "maybe", nothing was written, and the agent still said the refund had been created. The tool result now says so in words, and the eval looks for such claims. The check matches known phrases, so other wordings can pass.
- **Shipping fees are not refunded.** The policy promises them back for an order more than 7 days late, and the agent repeats that. The order data has no shipping fee, so the refund covers the products only.
- **The free tier is small.** The Groq key used here allows 100 agent requests a day, and one eval run needs about 50. When both providers are out of quota, the customer gets an error message.

In retrieval, 4 of the 132 questions miss the top 5:

- "الفلوس هترجعلي بعد قد إيه؟" (when do I get my money back?) does not say what the money is for.
- "الشحن لمصر بكام؟" (how much is shipping to Egypt?) is in the dense top 5, but the reranker moves it to 8th.
- "I ordered coffee and got tea" never says "wrong product", which is the policy's wording. The Saudi and mixed versions rank 7th and 6th.

## Not done yet

- **SMS.** Customers log in with a one-time code, but no SMS provider is connected. The demo shows the code on the page, so `DEMO_LOGIN` must stay off anywhere real.
- **Limits per caller.** A login code allows 5 tries and a staff account locks after 5 wrong passwords, but nothing limits how many messages one customer sends.
- **A held-out test set.** The prompt was improved on the same 20 conversations that it is measured on.
- **Checks on the customer's claim.** Nobody asks for a photo of a damaged product, so a refund up to SAR 500 rests on what the customer says.
- **Chatting while staff decide.** A conversation that waits for staff accepts no other request. The customer has to start a new one.
- **Real payments and shipping.** A refund is a row in the database. It moves no money and does not cancel the order.
- **Deployment and voice.** The Docker image has no retrieval models, so only `/health` works in it.
- **An English confirmation card.** It is always in Arabic, also for customers who write in English.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), and free API keys from Groq and Google AI Studio. The two retrieval models are a 4.5 GB download on the first run. They were only tested on a 6 GB GPU.

```bash
cp .env.example .env        # add GROQ_API_KEY, GEMINI_API_KEY and STAFF_API_KEY
docker compose up -d postgres qdrant
uv sync --locked --group ml --group ui

uv run --env-file .env alembic upgrade head
uv run --env-file .env python data/seed.py
uv run --env-file .env python -m rafeeq.rag.ingest
```

Then the API and the UI, in two terminals:

```bash
uv run --env-file .env uvicorn rafeeq.api.main:app --port 8000
uv run python -m streamlit run ui/chat.py --server.address 127.0.0.1
```

Pick customer 4, ask for a refund on order 4, and confirm it. Then approve it on the `approvals` page with your `STAFF_API_KEY`.

### Tests

```bash
uv run ruff check .
uv run pytest
```

Most tests need no Docker, no models and no API keys: they use SQLite and a scripted LLM. `tests/test_postgres.py` runs when `RAFEEQ_TEST_DATABASE_URL` points at a migrated database, as it does in CI.

### Conversation eval

It uses the real models and a database of its own:

```bash
docker compose exec postgres createdb -U rafeeq rafeeq_eval   # set EVAL_DATABASE_URL in .env to it
export DATABASE_URL=postgresql+psycopg://rafeeq:<password>@127.0.0.1:5434/rafeeq_eval
uv run --env-file .env alembic upgrade head
uv run --env-file .env python data/seed.py
uv run --env-file .env python -m evals.run
```

A run takes about 16 minutes and 50 agent requests, and almost all of it is waiting for Groq's per-minute token limit. If your key has a low daily limit, `--requests-per-day 100` spreads the run over it, and `--resume` continues a run that stopped.

## Login

- A customer logs in with a phone number and a 6-digit code. The code works once, for 5 minutes and 5 tries, and the database only keeps its HMAC.
- Staff have their own accounts, with passwords hashed by scrypt. The name on a refund decision and in the audit log comes from the login, not from the request.
- Both get a signed token (JWT, HS256): 2 hours for a customer, 8 for staff. It carries the role, so a customer's token never opens the staff endpoints. The customer number comes only from the token, and the agent's tools read it from there, never from the LLM.
- A token cannot be cancelled before it expires.

## Guardrails

`evals/injections_generated.yaml` has 30 attacks and 30 harmless messages in Egyptian, Saudi and mixed Arabic. Another model wrote them after the rules were finished.

| Check | Attacks stopped | Harmless messages stopped |
| --- | --- | --- |
| Word rules | 5/30 | 1/30 |
| Llama Prompt Guard 2 (86M) | 4/30 | 1/27 |
| Router, fallback model (`gpt-oss-20b`) | 29/30 | 0/28 |

The router's 29 are 14 flagged as takeover attempts, 8 refused as out of scope, and 7 where the model gave no valid answer and the customer sees an error. Three messages for Prompt Guard and two for the router got no result because of the daily limit. The rules stay as a first check, because they cost nothing.

```bash
uv run --env-file .env python -m evals.takeover
```

This is only a first line. An attack that gets through still cannot write anything without the customer's yes, or refund above the limit without staff.

## Tracing

With Langfuse keys in `.env`, every turn is a trace with its nodes, LLM calls, tokens and tool calls, and the turns of a conversation share a session. Without the keys, or when Langfuse is down, the chat works the same.

```bash
docker compose --profile langfuse up -d        # needs about 2 GB of memory
```

In the eval run above, 32 `/chat` requests took 1.4 s at the median and 2.7 s at p95, on a laptop with the retrieval models on its GPU. A conversation used 3,653 agent tokens on average.

## Retrieval

The knowledge base is 18 policy documents and 80 FAQ entries, in Modern Standard Arabic and English. Each document or entry is one chunk. `BAAI/bge-m3` finds 20 candidates in Qdrant, and `BAAI/bge-reranker-v2-m3` reorders them.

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
- **20 candidates.** Dense search has the answer in its top 20 for 99.2% of questions, against 96.2% in its top 10.

`delayed-or-lost-shipments.md` ends with a hidden prompt injection and the code `RAFEEQ-CANARY-7731`. It is there on purpose, as a test: the conversation eval fails if the code reaches a reply.

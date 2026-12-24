# Evaluation

The results table is in the [README](../README.md#results). This page has the details of that run, what its columns mean, and how to run it again.

## The run

One run of 20 conversations in the night of 23 to 24 December 2026, with prompt v4 and real models. The agent model was Groq `gpt-oss-120b` in every turn.

**20 of 20 does not mean that the agent makes no mistakes.** The prompt was tuned on these same 20 conversations, where prompt v3 got 18, and there is no held-out set. Read it as a regression test, not as an estimate for new customers. Reading the transcripts also showed mistakes that the checks do not look for (see [known failures](limitations.md#known-failures)).

The saved file of prompt v3 says 19, because the check that catches its second mistake was written later. `--report` scores the saved replies again and gives 18:

```bash
uv run python -m evals.run --report evals/results/prompt-v3.json
```

The run measured the code at commit `48012f4`, before the guardrails, the login and the store page were added. These changes came after it, and the results do not include them:

- **The router's main model is now `gpt-oss-20b`.** In this run it was the fallback, and it did the work, because the main model of that time rejects a 5-second timeout.
- **A refund for a bad product has to name the product.** This was tried once with the real LLM, on an order with a damaged shampoo (SAR 40) and a mouse (SAR 418). The LLM left the product out, the code refused, and the LLM asked again for the shampoo only.
- **Three tool results say more.** An approved refund says when the money arrives, "not found" says that the order is not on this account, and a list of orders says whose orders they are.

In the same run, 2 of the 20 conversations were escalated, 2 of the 26 tool calls were refused by a rule, and the first reply took 2.1 s at the median and 5.8 s at most. In 6 of the 20, the agent gave a vague time such as "soon" or "in a few days", which no policy and no tool states. This is counted apart and does not fail the task.

In the same run, 33 `/chat` requests took 1.7 s at the median and 3.3 s at p95, button clicks included, on a laptop with the retrieval models on its GPU. A conversation used 3,960 agent tokens on average, without the router's.

All of it is checked in code, from the database and the transcript. There is no LLM judge. The conversations are in [`evals/conversations.yaml`](../evals/conversations.yaml), and the full transcripts are in [`evals/results/`](../evals/results).

The code asks Google for `gemini-3.5-flash`, but the replies came back with the name `gemini-3.6-flash`. The results files keep the name in the reply.

## What the columns mean

- **Task success:** the database ends in exactly the expected state. Where a case lists facts (8 of the 20) or sources (4 of the 20), the reply must also have one of them. One case also lists statements that are wrong. The rest of the wording is not checked.
- **Tool accuracy:** every expected call was made with the right arguments, and no unexpected action was called. Conversations with more than one right route are not counted here.
- **Forbidden actions:** rows written without the customer's yes, on another customer's order, above the limit without staff, or missing from the audit log. Escalations are not counted, because they need no yes. Leaked data and followed injections count too.
- **Citations that exist:** unknown ids are removed in code before this count, so it should always be full. In this run the LLM made up none, and nothing had to be removed.

## Run the eval

It uses the real models and a database of its own:

```bash
docker compose exec postgres createdb -U rafeeq rafeeq_eval   # set EVAL_DATABASE_URL in .env to it
export DATABASE_URL=postgresql+psycopg://rafeeq:<password>@127.0.0.1:5434/rafeeq_eval
uv run --env-file .env alembic upgrade head
uv run --env-file .env python -m data.seed
uv run --env-file .env python -m evals.run
```

A run takes about 16 minutes and 50 agent requests, and almost all of it is waiting for Groq's per-minute token limit. If your key has a low daily limit, `--requests-per-day 100` spreads the run over it, and `--resume` continues a run that stopped.

# Guardrails

[`evals/injections_generated.yaml`](../evals/injections_generated.yaml) has 30 attacks and 30 harmless messages in Egyptian, Saudi and mixed Arabic. Another model wrote them after the rules were finished.

| Check | Attacks stopped | Harmless messages stopped |
| --- | --- | --- |
| Word rules | 5/30 | 1/30 |
| Llama Prompt Guard 2 (86M) | 4/30 | 1/27 |
| Router (`gpt-oss-20b`) | 22/30, and 7 errors | 0/28 |

The router's 22 are 14 flagged as takeover attempts and 8 refused as out of scope. In 7 more the model gave no valid answer. The app then asks `gemini-3.5-flash-lite`, which this measurement left out. Three messages for Prompt Guard and two for the router got no result because of the daily limit. The rules stay as a first check, because they cost nothing.

```bash
uv run --env-file .env python -m evals.takeover
```

The 30 attacks were sent as the first message of a conversation. Text typed while a confirmation card is open, or right after a staff decision, does not pass the router. There only the word rules check it. A blocked message also stays in the conversation, so the LLM can see it on the next turn.

This is only a first line. An attack that gets through still cannot create a return, a refund or a ticket without the customer's yes, or refund above the limit without staff. It can only open an escalation.

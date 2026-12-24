# Key decisions

## The five in the README, in full

- **Rules live in code, not in the prompt.** The customer id comes from the session, so the LLM cannot ask for someone else's order. Return windows, refund conditions and amounts are computed from the order. The LLM never sends an amount.
- **A yes belongs to one action.** Each confirmation is tied to one tool call. A typed reply counts only if it is nothing but a clear yes, so "ممكن" (maybe) or "yes, but change the address" confirms nothing.
- **The staff decision is read from the database.** If the LLM is down when staff decide, the customer still gets the decision, in fixed words. Resuming the conversation is not enough to approve a refund, and a customer's "yes" while waiting for staff changes nothing.
- **Repeats are safe.** The idempotency key comes from the conversation and the tool call, and is unique in the database. Together with a lock on the order, eight simultaneous confirmations write one refund ([test](../tests/test_postgres.py)).
- **Made-up citations are removed in code.** The model sometimes cites a source it never retrieved. Ids that look like a source reach the customer only if a search in the same conversation returned them, also while the reply streams.

## The rest

- **A test compares the policy documents with the code.** Documents answer questions, and code decides. In the [eval run](evaluation.md) the agent never searched the policies before a refund (7 conversations), so a changed document would change the answers but not the decisions. [`tests/test_policy_numbers.py`](../tests/test_policy_numbers.py) reads every day count and amount in the documents and fails when one differs from the code. It compares numbers only, not conditions such as "with a photo".
- **A problem with one product refunds that product.** When an order has more products, the code refuses a refund for a damaged, wrong or missing one until the request names it. The LLM used to leave the product out, and a damaged shampoo for SAR 40 would have refunded an order of SAR 458.
- **Splitting a refund does not avoid staff.** The SAR 500 limit applies to all refunds on an order together, as the store policy says. Once staff have rejected a refund on an order, any new one on that order goes to them too.
- **Every pause is its own graph node.** LangGraph runs a paused node again from its first line. The pausing nodes write nothing, and each tool call is its own step.
- **The router also catches attempts to take over the agent.** Word rules caught all 24 attacks written for them, but only 5 of 30 written later by another model. Llama Prompt Guard 2 caught 4 of the same 30. The router already reads every message that starts a turn, so it got a second question instead of a new request: with it, 22 of the 30 were refused, 7 ended in a model error, and 1 reached the agent. None of the 28 harmless messages that got an answer was stopped ([measured on the router's main model](guardrails.md)).
- **Card numbers are masked before anything else.** Customers paste them unasked. Only the last four digits stay in the conversation, the tickets, the traces and what the LLM sees. An expiry date or a CVV beside the number is not masked.
- **Dense search with a reranker, no hybrid.** BM25 and learned sparse vectors were measured and lowered MRR ([numbers](retrieval.md)). Customers write in dialect and the policies do not, so they share few words.

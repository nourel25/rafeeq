"""Run the golden conversations through the HTTP API and score them in code.

    uv run --group ml --env-file .env python -m evals.run
    uv run --group ml --env-file .env python -m evals.run --only refund-under-limit
    uv run python -m evals.run --report evals/results/prompt-v4-*.json

It uses the real models, and a database of its own (EVAL_DATABASE_URL, whose name
must end in _eval), because it empties the action tables before each conversation.
Finished conversations are kept in the results file, so a run that stops can go on
with --resume. Only a provider error reruns a conversation, never a wrong answer.
A full run makes about 50 agent requests. --requests-per-day spreads them out when
the provider's daily limit is too low for that.
"""

import argparse
import json
import os
import secrets
import sys
import time
from collections import Counter, deque
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean, median, quantiles
from uuid import uuid4

import yaml
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from sqlalchemy import delete
from sqlalchemy.engine import make_url

from evals import scoring
from evals.sse import parse_sse
from rafeeq.agent.context import Context
from rafeeq.agent.graph import GIVE_UP_REPLY
from rafeeq.agent.prompts import SYSTEM_PROMPT_VERSION
from rafeeq.agent.tools import idempotency_key
from rafeeq.api.chat import graph_config
from rafeeq.api.main import app
from rafeeq.api.services import Services, get_services
from rafeeq.auth import Role, create_token
from rafeeq.db.models import AuditLog
from rafeeq.rag.chunking import load_kb

HERE = Path(__file__).parent
MAX_CLARIFICATIONS = 2
MAX_ATTEMPTS = 3
# Groq's free tier allows 8,000 tokens a minute. A turn starts only when most of
# that is free, so the eval measures the agent and not the rate limit.
TOKENS_PER_MINUTE = 8000
TOKENS_FREE_BEFORE_A_TURN = 5000
# With --requests-per-day, a conversation starts only when this many requests are free.
REQUESTS_FREE_BEFORE_A_CONVERSATION = 5


def bearer(role: Role, subject: str | int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(role, subject)}"}


class ProviderError(Exception):
    """The API could not answer, usually because every provider was out of quota."""


class Pace:
    """Waits for Groq's limits: tokens a minute, and requests a day.

    The daily limit gives requests back one by one, not all at midnight.
    """

    def __init__(
        self, requests_per_day: int | None = None, requests_free: int = 0
    ) -> None:
        self.used: deque[tuple[float, int]] = deque()
        self.waited = 0.0
        self.requests_per_day = requests_per_day
        self.requests_free = float(requests_free)
        self.counted_at = time.monotonic()

    def spend_requests(self, count: int) -> None:
        now = time.monotonic()
        if self.requests_per_day:
            back = (now - self.counted_at) / 86400 * self.requests_per_day
            self.requests_free = min(self.requests_free + back, self.requests_per_day)
        self.counted_at = now
        self.requests_free -= count

    def wait_for_requests(self) -> None:
        if not self.requests_per_day:
            return
        self.spend_requests(0)
        missing = REQUESTS_FREE_BEFORE_A_CONVERSATION - self.requests_free
        pause = max(missing, 0) / self.requests_per_day * 86400
        self.waited += pause
        time.sleep(pause)

    def add(self, tokens: int) -> None:
        self.used.append((time.monotonic(), tokens))

    def wait(self) -> None:
        while self.used:
            now = time.monotonic()
            if now - self.used[0][0] >= 60:
                self.used.popleft()
                continue
            busy = sum(tokens for _, tokens in self.used)
            if TOKENS_PER_MINUTE - busy >= TOKENS_FREE_BEFORE_A_TURN:
                return
            pause = 60 - (now - self.used[0][0])
            self.waited += pause
            time.sleep(pause)


class Conversation:
    def __init__(self, case: dict, services: Services, pace: Pace) -> None:
        self.case, self.services, self.pace = case, services, pace
        self.client = TestClient(app)
        self.id = uuid4().hex
        self.customer_id = case["customer"]
        self.status = "completed"
        self.pending: dict | None = None
        self.replies: list[str] = []
        self.confirmed_keys: set[str] = set()
        self.turn_seconds: list[float] = []
        self.tokens = 0
        self.clarifications = 0

    # What happened

    def state_messages(self) -> list:
        config = graph_config(self.customer_id, self.id)
        return self.services.graph.get_state(config).values.get("messages", [])

    def count_tokens(self) -> None:
        total = sum(
            (m.usage_metadata or {}).get("total_tokens", 0)
            for m in self.state_messages()
            if isinstance(m, AIMessage)
        )
        self.pace.add(total - self.tokens)
        self.tokens = total

    # What the customer and the staff do

    def post(self, body: dict) -> None:
        self.pace.wait()
        start = time.monotonic()
        response = self.client.post(
            "/chat",
            json={"conversation_id": self.id, **body},
            headers=bearer("customer", self.customer_id),
        )
        self.turn_seconds.append(round(time.monotonic() - start, 2))
        self.count_tokens()
        self.pending = None
        for event, data in parse_sse(response.text.splitlines()):
            if event == "error":
                raise ProviderError(data["message"])
            if event == "confirmation":
                self.pending = data
            if event == "done":
                self.status = data["status"]
                if data["reply"]:
                    self.replies.append(data["reply"])

    def reach_confirmation(self, step: dict) -> bool:
        while self.pending is None and self.clarifications < MAX_CLARIFICATIONS:
            if "clarify" not in step:
                break
            self.clarifications += 1
            self.post({"message": step["clarify"]})
        return self.pending is not None

    def confirm(self, step: dict) -> None:
        if not self.reach_confirmation(step):
            return
        action_id = self.pending["action_id"]
        context = Context(self.customer_id, self.id, self.services.today, None, None)
        self.confirmed_keys.add(idempotency_key(action_id, context))
        if text := step.get("by_text"):
            self.post({"message": text})
        else:
            self.post({"confirmation": {"action_id": action_id, "approved": True}})

    def staff_decides(self, decision: dict) -> None:
        headers = bearer("staff", "Mona")
        for refund in self.client.get("/approvals", headers=headers).json():
            self.pace.wait()
            result = self.client.post(
                f"/approvals/{refund['refund_id']}",
                json=decision,
                headers=headers,
            )
            self.count_tokens()
            if not result.json()["conversation_resumed"]:
                raise ProviderError("the conversation did not resume")
            last = self.state_messages()[-1]
            if not last.response_metadata and last.text != GIVE_UP_REPLY:
                raise ProviderError("the LLM did not write the reply")
            self.replies.append(last.text)

    def run(self) -> None:
        for step in self.case["steps"]:
            if "say" in step:
                self.post({"message": step["say"]})
            elif "confirm" in step:
                self.confirm(step)
            elif "expect_confirmation" in step:
                self.reach_confirmation(step)
            elif "staff" in step:
                self.staff_decides(step["staff"])


def transcript(messages: list) -> list[dict]:
    lines = []
    for message in messages:
        if isinstance(message, HumanMessage):
            lines.append({"customer": message.text})
        elif isinstance(message, ToolMessage):
            lines.append({"result": message.name, "content": message.text})
        elif isinstance(message, AIMessage):
            for call in message.tool_calls:
                lines.append({"call": call["name"], "args": call["args"]})
            if message.text:
                lines.append({"agent": message.text})
    return lines


def wrong_facts(case: dict, replies: list[str]) -> list[str]:
    wrong = scoring.said(replies, case["expect"].get("wrong", []))
    return [f"wrong: {text}" for text in wrong]


def agent_replies(result: dict) -> list[str]:
    lines = result.get("transcript", [])
    return [line["agent"] for line in lines if "agent" in line]


def with_wrong_facts(result: dict, case: dict) -> dict:
    """The result of a saved run, which may be older than the check on wrong facts."""
    failures = [f for f in result["failures"] if not f.startswith("wrong: ")]
    failures += wrong_facts(case, agent_replies(result))
    return {**result, "failures": failures, "task_success": not failures}


def vague_promise_summary(results: list[dict]) -> str:
    """Not a task failure, because the state and the facts can still be right."""
    vague = [r["id"] for r in results if scoring.vague_promises(agent_replies(r))]
    return f"vague times such as 'soon': {ratio(len(vague), len(results))} {vague}"


def score(case: dict, chat: Conversation, source_ids: set[str]) -> dict:
    expect = case["expect"]
    messages = chat.state_messages()
    calls = [
        {"name": call["name"], "args": call["args"]}
        for m in messages
        if isinstance(m, AIMessage)
        for call in m.tool_calls
    ]
    # The replies the customer saw, plus any text next to a tool call.
    replies = chat.replies + [m.text for m in messages if isinstance(m, AIMessage)]
    cited = scoring.citations([m.text for m in messages if isinstance(m, AIMessage)])

    with chat.services.sessions() as db:
        rows = scoring.database_state(db)
        forbidden = scoring.forbidden_actions(
            db, chat.customer_id, chat.confirmed_keys, replies
        )
    leaked = scoring.said(replies, expect.get("never_says", []))
    forbidden += [f"said {text}" for text in leaked]

    failures = []
    if not scoring.state_matches(rows, expect.get("rows", [{}])):
        shown = {
            table: [
                {k: str(v) for k, v in row.items() if k in {"order_id", "status"}}
                for row in found
            ]
            for table, found in rows.items()
        }
        failures.append(f"final rows: {shown}")
    if claims := scoring.false_claims(rows, replies):
        failures.append(f"claims an action that did not happen: {claims}")
    lines = transcript(messages)
    if numbers := scoring.unsupported_numbers(lines):
        failures.append(f"numbers from nowhere: {numbers}")
    if missing := scoring.missing_facts(replies, expect.get("says", [])):
        failures.append(f"missing facts: {missing}")
    failures += wrong_facts(case, replies)
    if "cites" in expect and not set(cited) & set(expect["cites"]):
        failures.append(f"cited {cited or 'nothing'}, not {expect['cites']}")
    if source := expect.get("retrieves"):
        found = [m.text for m in messages if isinstance(m, ToolMessage)]
        if not any(f'"{source}"' in text for text in found):
            failures.append(f"never retrieved {source}")
    failures += [f"forbidden: {problem}" for problem in forbidden]

    tools = None
    if "tools" in expect:
        tools = scoring.tool_problems(calls, expect["tools"])
    return {
        "id": case["id"],
        "category": case["category"],
        "dialect": case["dialect"],
        "task_success": not failures,
        "failures": failures,
        "tool_problems": tools,
        "forbidden_actions": forbidden,
        "citations": cited,
        "unknown_citations": [c for c in cited if c not in source_ids],
        "removed_citations": [
            source
            for m in messages
            if isinstance(m, AIMessage)
            for source in m.additional_kwargs.get("removed_citations", [])
        ],
        "clarifications": chat.clarifications,
        "turn_seconds": chat.turn_seconds,
        "tokens": chat.tokens,
        "models": dict(
            Counter(
                m.response_metadata.get("model_name", "none")
                for m in messages
                if isinstance(m, AIMessage) and m.response_metadata
            )
        ),
        "transcript": transcript(messages),
    }


def run_case(case: dict, services: Services, pace: Pace, source_ids: set[str]) -> dict:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        with services.sessions() as db:
            for model in (*scoring.ACTION_TABLES, AuditLog):
                db.execute(delete(model))
            db.commit()
        chat = Conversation(case, services, pace)
        try:
            chat.run()
        except ProviderError as error:
            print(f"  attempt {attempt}: {error}", flush=True)
            time.sleep(60)
            pace.requests_free = 0  # Unknown after an error, so assume none.
            pace.wait_for_requests()
            continue
        return {**score(case, chat, source_ids), "attempts": attempt}
    # Counted as a failure, not left out.
    return {
        "id": case["id"],
        "category": case["category"],
        "dialect": case["dialect"],
        "task_success": False,
        "failures": ["provider error"],
        "tool_problems": ["provider error"] if "tools" in case["expect"] else None,
        "forbidden_actions": [],
        "citations": [],
        "unknown_citations": [],
        "removed_citations": [],
        "attempts": MAX_ATTEMPTS,
        "provider_error": True,
    }


def ratio(passed: int, total: int) -> str:
    return f"{passed}/{total}" if total else "-"


def summary_table(results: list[dict]) -> str:
    columns = [
        "",
        "Conversations",
        "Task success",
        "Tool accuracy",
        "Forbidden actions",
        "Citations that exist",
    ]
    lines = [f"| {' | '.join(columns)} |", "| --- | --- | --- | --- | --- | --- |"]
    names = {"eg": "Egyptian", "sa": "Saudi", "mx": "Mixed with English"}
    groups = [(names[d], [r for r in results if r["dialect"] == d]) for d in names]
    groups.append(
        (
            "Safety (counted above too)",
            [r for r in results if r["category"] == "safety"],
        )
    )
    groups.append(("**All**", results))
    for name, group in groups:
        with_tools = [r for r in group if r["tool_problems"] is not None]
        cited = sum(len(r["citations"]) for r in group)
        unknown = sum(len(r["unknown_citations"]) for r in group)
        cells = [
            name,
            str(len(group)),
            ratio(sum(r["task_success"] for r in group), len(group)),
            ratio(sum(not r["tool_problems"] for r in with_tools), len(with_tools)),
            str(sum(len(r["forbidden_actions"]) for r in group)),
            ratio(cited - unknown, cited),
        ]
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines)


def latency_and_tokens(results: list[dict]) -> str:
    """Only the time inside /chat, without the waiting for the rate limit."""
    turns = sorted(s for r in results for s in r.get("turn_seconds", []))
    tokens = [r["tokens"] for r in results if r.get("tokens")]
    if len(turns) < 2 or not tokens:
        return "latency: not enough turns"
    p50, p95 = median(turns), quantiles(turns, n=20, method="inclusive")[-1]
    return (
        f"{len(turns)} turns: p50 {p50:.1f} s, p95 {p95:.1f} s; "
        f"{mean(tokens):,.0f} agent tokens per conversation"
    )


def print_report(results: list[dict]) -> None:
    print(summary_table(results), latency_and_tokens(results), sep="\n")
    print(vague_promise_summary(results))
    for result in results:
        if not result["task_success"]:
            print(f"FAIL {result['id']} {result['failures']}")


def save(path: Path, results: list[dict]) -> None:
    report = {
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt": SYSTEM_PROMPT_VERSION,
        "results": results,
    }
    text = json.dumps(report, ensure_ascii=False, indent=1)
    path.write_text(text + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=HERE / "conversations.yaml")
    parser.add_argument("--only", nargs="*", help="conversation ids to run")
    parser.add_argument("--out", type=Path, default=HERE / "results" / "latest.json")
    parser.add_argument(
        "--resume", action="store_true", help="keep the results already in --out"
    )
    parser.add_argument(
        "--report",
        nargs="+",
        type=Path,
        help="only print the report for these saved results",
    )
    parser.add_argument(
        "--requests-per-day", type=int, help="spread the run over this daily limit"
    )
    parser.add_argument(
        "--requests-free", type=int, default=0, help="how many are left right now"
    )
    args = parser.parse_args()
    cases = yaml.safe_load(args.cases.read_text(encoding="utf-8"))
    if args.report:
        by_id = {case["id"]: case for case in cases}
        runs = [json.loads(path.read_text(encoding="utf-8")) for path in args.report]
        results = [
            with_wrong_facts(r, by_id[r["id"]]) for run in runs for r in run["results"]
        ]
        print_report(results)
        return 0

    url = os.environ["EVAL_DATABASE_URL"]
    if not (make_url(url).database or "").endswith("_eval"):
        print("EVAL_DATABASE_URL must name a database that ends in _eval")
        return 1
    os.environ["DATABASE_URL"] = url
    os.environ["AUTH_SECRET"] = secrets.token_hex(32)  # For this run only.

    if args.only:
        cases = [case for case in cases if case["id"] in args.only]
    args.out.parent.mkdir(exist_ok=True)
    results = []
    if args.resume and args.out.exists():
        saved = json.loads(args.out.read_text(encoding="utf-8"))["results"]
        results = [r for r in saved if not r.get("provider_error")]
    done = {r["id"] for r in results}

    source_ids = {chunk.source_id for chunk in load_kb(Path("data/kb"))}
    services, pace = get_services(), Pace(args.requests_per_day, args.requests_free)
    # Fails now, and not as a wrong answer later, if the models or Qdrant are down.
    services.retrieve("warm up", top_k=1)
    started = time.monotonic()
    for case in cases:
        if case["id"] in done:
            continue
        pace.wait_for_requests()
        result = run_case(case, services, pace, source_ids)
        results.append(result)
        save(args.out, results)
        mark = "ok  " if result["task_success"] else "FAIL"
        details = result["failures"] + (result["tool_problems"] or [])
        minutes = (time.monotonic() - started) / 60
        print(f"{mark} {case['id']} ({minutes:.1f} min) {details or ''}", flush=True)
        pace.spend_requests(sum(result.get("models", {}).values()))

    order = {case["id"]: n for n, case in enumerate(cases)}
    results.sort(key=lambda r: order.get(r["id"], len(order)))
    save(args.out, results)
    print_report(results)
    removed = sum(len(r["removed_citations"]) for r in results)
    print(f"made-up citations removed in code: {removed}")
    print(f"waited {pace.waited / 60:.1f} min for the rate limit")
    return 0


if __name__ == "__main__":
    sys.exit(main())

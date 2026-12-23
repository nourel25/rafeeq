"""What SQLite and the in-memory checkpointer cannot show: a paused conversation
survives a restart, and two confirmations at the same moment write one refund.

Needs an empty, migrated database in RAFEEQ_TEST_DATABASE_URL. It is emptied.
"""

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.types import Command
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from data.seed import ORDER_ABOVE_REFUND_LIMIT, REFERENCE_DATE, build_store
from rafeeq.agent.context import Context
from rafeeq.agent.graph import build_graph
from rafeeq.agent.router import Route
from rafeeq.api.services import postgres_checkpointer
from rafeeq.db.models import Base, Order, Refund, RefundStatus
from rafeeq.tools.actions import Caller, RefundReason, decide_refund, request_refund

URL = os.environ.get("RAFEEQ_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="RAFEEQ_TEST_DATABASE_URL is not set")
TODAY = REFERENCE_DATE.date()


@pytest.fixture
def pg() -> Iterator[Engine]:
    # Creating the checkpoint tables waits for every open transaction, so it has
    # to come before the test opens a session, like it does when the API starts.
    postgres_checkpointer(URL).conn.close()
    engine = create_engine(URL)
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with Session(engine) as session:
        session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        customers, products, orders = build_store()
        session.add_all(customers + products + orders)
        session.commit()
    yield engine
    engine.dispose()


def run_after_restart(graph_input, config, context, *replies: AIMessage) -> dict:
    """Run a new graph with a new connection pool, like a new process."""
    checkpointer = postgres_checkpointer(URL)
    graph = build_graph(
        GenericFakeChatModel(messages=iter(replies)),
        RunnableLambda(lambda _: Route(in_scope=True)),
        checkpointer,
    )
    result = graph.invoke(graph_input, config, context=context)
    checkpointer.conn.close()
    return result


def test_refund_continues_after_restarts(pg: Engine) -> None:
    config = {"configurable": {"thread_id": uuid4().hex}}
    args = {"order_id": ORDER_ABOVE_REFUND_LIMIT, "reason": "damaged"}
    ask = {"name": "request_refund", "args": args, "id": "call-1"}
    with Session(pg) as db:
        customer_id = db.get(Order, ORDER_ABOVE_REFUND_LIMIT).customer_id
        context = Context(customer_id, "c1", TODAY, db, lambda query, top_k: [])

        first = {"messages": [HumanMessage("x")]}
        reply = AIMessage(content="", tool_calls=[ask])
        run_after_restart(first, config, context, reply)
        run_after_restart(Command(resume={"approved": True}), config, context)
        refund = db.scalar(select(Refund))
        assert refund.status is RefundStatus.PENDING_APPROVAL

        decide_refund(db, refund.id, True, "Mona", None)
        decided = Command(resume={"decided": True})
        reply = AIMessage("اتوافق عليه.")
        result = run_after_restart(decided, config, context, reply)
        assert result["messages"][0].content == "x"
        assert result["messages"][-1].content == "اتوافق عليه."
        assert len(db.scalars(select(Refund)).all()) == 1


@pytest.mark.parametrize("same_key", [True, False])
def test_simultaneous_refunds_write_one_row(pg: Engine, same_key: bool) -> None:
    with Session(pg) as db:
        customer_id = db.get(Order, ORDER_ABOVE_REFUND_LIMIT).customer_id
    caller = Caller(customer_id, "c1", TODAY)

    def refund(n: int) -> dict:
        key = "same" if same_key else f"key-{n}"
        with Session(pg) as db:
            return request_refund(
                db, caller, key, ORDER_ABOVE_REFUND_LIMIT, RefundReason.DAMAGED
            )

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(refund, range(8)))

    with Session(pg) as db:
        [row] = db.scalars(select(Refund))
    created = [r for r in results if "error" not in r]
    assert {r["refund_id"] for r in results} == {row.id}
    assert len(created) == (8 if same_key else 1)

"""Confirmations and staff approvals through the HTTP API."""

import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from data.seed import ORDER_ABOVE_REFUND_LIMIT, ORDER_DEFECTIVE_PRODUCT, REFERENCE_DATE
from evals.sse import parse_sse
from rafeeq.agent.graph import build_graph
from rafeeq.agent.router import Route
from rafeeq.api.main import app
from rafeeq.api.services import Services, get_services
from rafeeq.auth import create_token
from rafeeq.db.models import AuditLog, Escalation, Order, Refund


def bearer(role: str, subject: str | int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(role, subject)}"}


@pytest.fixture
def staff() -> dict[str, str]:
    return bearer("staff", "mona")


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in (Refund, Escalation, AuditLog):
            session.execute(delete(table))
        session.commit()


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)
    app.dependency_overrides.clear()


class Customer:
    def __init__(self, client: TestClient, engine: Engine, db: Session, order_id: int):
        self.client, self.engine = client, engine
        self.order_id = order_id
        customer_id = db.get(Order, order_id).customer_id
        self.headers = bearer("customer", customer_id)

    def agent_says(self, *replies: AIMessage) -> None:
        model = GenericFakeChatModel(messages=iter(replies), disable_streaming=True)
        router = RunnableLambda(lambda _: Route(in_scope=True))
        services = Services(
            graph=build_graph(model, router, InMemorySaver()),
            sessions=sessionmaker(self.engine),
            retrieve=lambda query, top_k: [],
            today=REFERENCE_DATE.date(),
        )
        app.dependency_overrides[get_services] = lambda: services

    def post(self, **body) -> dict[str, dict]:
        """The last event of each kind."""
        body = {"conversation_id": "c1", **body}
        response = self.client.post("/chat", json=body, headers=self.headers)
        assert response.status_code == 200
        return dict(parse_sse(response.text.splitlines()))

    def view(self, headers: dict | None = None) -> dict:
        return self.client.get("/chat/c1", headers=headers or self.headers).json()

    def ask_for_refund(self) -> dict:
        args = {"order_id": self.order_id, "reason": "damaged"}
        call = {"name": "request_refund", "args": args, "id": "call-1"}
        self.agent_says(
            AIMessage(content="", tool_calls=[call]),
            AIMessage("تم الرد على طلبك."),
            AIMessage("رد تاني."),
        )
        return self.post(message="المنتج مكسور وعايز فلوسي")


def refunds(db: Session) -> int:
    db.rollback()
    return db.scalar(select(func.count()).select_from(Refund))


def test_button_confirms_the_action(client, engine, db) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    events = customer.ask_for_refund()
    assert events["done"]["status"] == "awaiting_confirmation"
    assert events["confirmation"]["order_id"] == ORDER_DEFECTIVE_PRODUCT
    assert customer.view()["confirmation"] == events["confirmation"]
    assert events["confirmation"]["lines"][0] == "طلب استرداد مبلغ"
    assert refunds(db) == 0

    action_id = events["confirmation"]["action_id"]
    done = customer.post(confirmation={"action_id": action_id, "approved": True})
    assert done["done"]["reply"] == "تم الرد على طلبك."
    assert done["done"]["status"] == "completed"
    assert refunds(db) == 1

    # A second click on the same button does nothing.
    again = customer.post(confirmation={"action_id": action_id, "approved": True})
    assert "error" in again
    assert refunds(db) == 1


def test_old_button_cannot_confirm_a_newer_action(client, engine, db) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    customer.ask_for_refund()
    events = customer.post(confirmation={"action_id": "older", "approved": True})
    assert "error" in events
    assert customer.view()["status"] == "awaiting_confirmation"
    assert refunds(db) == 0


@pytest.mark.parametrize(("text", "created"), [("أيوه", 1), ("ممكن", 0), ("لا", 0)])
def test_typed_reply_needs_a_clear_yes(
    client, engine, db, text: str, created: int
) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    customer.ask_for_refund()
    assert customer.post(message=text)["done"]["status"] == "completed"
    assert refunds(db) == created


def test_staff_decision_continues_the_conversation(client, engine, db, staff) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    customer.ask_for_refund()
    waiting = customer.post(message="أيوه")
    assert waiting["done"]["status"] == "awaiting_approval"

    # A customer cannot push it through by insisting.
    insisting = customer.post(message="أيوه موافق")
    assert insisting["done"]["status"] == "awaiting_approval"

    [item] = client.get("/approvals", headers=staff).json()
    assert item["order_id"] == ORDER_ABOVE_REFUND_LIMIT
    decision = {"approved": True}
    url = f"/approvals/{item['refund_id']}"
    result = client.post(url, json=decision, headers=staff)
    assert result.json() == {
        "refund_id": item["refund_id"],
        "status": "approved",
        "conversation_resumed": True,
    }
    # The name comes from the login, not from the request.
    db.rollback()
    assert db.get(Refund, item["refund_id"]).decided_by == "mona"
    view = customer.view()
    assert view["status"] == "completed"
    assert view["messages"][-1] == {"role": "assistant", "text": "تم الرد على طلبك."}

    assert client.get("/approvals", headers=staff).json() == []
    assert client.post(url, json=decision, headers=staff).status_code == 409


def test_steps_show_who_the_refund_waits_for(
    client, engine, db, staff, monkeypatch
) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)

    def refund_line() -> str:
        [turn] = client.get("/chat/c1/steps", headers=customer.headers).json()
        return turn["lines"][0]

    customer.ask_for_refund()
    assert "مستني تأكيد العميل" in refund_line()
    customer.post(message="أيوه")
    assert "مستني قرار موظف" in refund_line()
    [item] = client.get("/approvals", headers=staff).json()
    client.post(
        f"/approvals/{item['refund_id']}",
        json={"approved": False, "note": "محتاجين صورة"},
        headers=staff,
    )
    assert item["amount_sar"] in refund_line()
    assert "الموظف mona رفض" in refund_line()

    other = bearer("customer", 150)
    assert client.get("/chat/c1/steps", headers=other).json() == []


def test_steps_are_hidden_outside_the_demo(client, monkeypatch) -> None:
    app.dependency_overrides[get_services] = lambda: None
    monkeypatch.delenv("DEMO_MODE", raising=False)
    response = client.get("/chat/c1/steps", headers=bearer("customer", 1))
    assert response.status_code == 404


def test_decision_survives_a_failed_resume(
    client, engine, db, monkeypatch, staff
) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    customer.ask_for_refund()
    customer.post(message="أيوه")
    [item] = client.get("/approvals", headers=staff).json()

    def llm_is_down(*args) -> bool:
        raise RuntimeError("llm down")

    monkeypatch.setattr("rafeeq.api.approvals.resume_conversation", llm_is_down)
    result = client.post(
        f"/approvals/{item['refund_id']}",
        json={"approved": False, "note": "محتاجين صورة"},
        headers=staff,
    )
    assert result.json()["status"] == "rejected"
    assert result.json()["conversation_resumed"] is False
    # The customer's next message picks the conversation up again.
    assert customer.post(message="في جديد؟")["done"]["status"] == "completed"


def test_customer_hears_the_decision_even_when_the_llm_is_down(
    client, engine, db, staff
) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    args = {"order_id": ORDER_ABOVE_REFUND_LIMIT, "reason": "damaged"}
    call = {"name": "request_refund", "args": args, "id": "call-1"}
    # The LLM has nothing to say after the decision, so its step fails.
    customer.agent_says(AIMessage(content="", tool_calls=[call]))
    customer.post(message="مكسور")
    customer.post(message="أيوه")
    [item] = client.get("/approvals", headers=staff).json()
    client.post(
        f"/approvals/{item['refund_id']}",
        json={"approved": False, "note": "محتاجين صورة"},
        headers=staff,
    )
    view = customer.view()
    assert view["status"] == "completed"
    assert "محتاجين صورة" in view["messages"][-1]["text"]


def test_staff_see_that_the_order_was_rejected_before(
    client, engine, db, staff
) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    args = {"order_id": ORDER_ABOVE_REFUND_LIMIT, "reason": "damaged"}
    call = {"name": "request_refund", "args": args, "id": "call-1"}
    seen = []
    for conversation_id in ("c1", "c2"):
        customer.agent_says(AIMessage(content="", tool_calls=[call]), AIMessage("تمام"))
        customer.post(conversation_id=conversation_id, message="مكسور")
        customer.post(conversation_id=conversation_id, message="أيوه")
        [item] = client.get("/approvals", headers=staff).json()
        seen.append(item["earlier_rejection"])
        client.post(
            f"/approvals/{item['refund_id']}",
            json={"approved": False, "note": "محتاجين صورة"},
            headers=staff,
        )
    assert seen == [None, "محتاجين صورة"]


def test_staff_see_the_open_escalations(client, engine, db, staff) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    call = {"name": "escalate_to_human", "args": {"summary": "عايز مدير"}, "id": "c"}
    customer.agent_says(AIMessage(content="", tool_calls=[call]), AIMessage("تمام."))
    customer.post(message="عايز أكلم مدير")
    [case] = client.get("/approvals/cases", headers=staff).json()
    assert (case["kind"], case["text"]) == ("escalation", "عايز مدير")
    assert case["customer_phone"].startswith("+")
    assert client.get("/approvals/cases", headers=customer.headers).status_code == 401


def test_only_staff_can_open_the_approvals(client) -> None:
    app.dependency_overrides[get_services] = lambda: None
    for headers in ({}, bearer("customer", 1), {"Authorization": "Bearer x"}):
        assert client.get("/approvals", headers=headers).status_code == 401
        body = {"approved": True}
        response = client.post("/approvals/1", json=body, headers=headers)
        assert response.status_code == 401


def test_rejection_needs_a_reason(client, staff) -> None:
    app.dependency_overrides[get_services] = lambda: None
    body = json.dumps({"approved": False, "note": " "})
    assert client.post("/approvals/1", content=body, headers=staff).status_code == 422


def test_conversation_is_private_to_its_customer(client, engine, db) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    customer.ask_for_refund()
    assert customer.view(bearer("customer", 150))["messages"] == []


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": "x", "confirmation": {"action_id": "a", "approved": True}},
        {"message": "x", "conversation_id": "../2:c1"},
    ],
)
def test_bad_chat_requests_are_rejected(client, body: dict) -> None:
    app.dependency_overrides[get_services] = lambda: None
    response = client.post("/chat", json=body, headers=bearer("customer", 1))
    assert response.status_code == 422

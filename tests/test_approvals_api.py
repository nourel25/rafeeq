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
from rafeeq.agent.graph import build_graph
from rafeeq.agent.router import Route
from rafeeq.api.main import app
from rafeeq.api.services import Services, get_services
from rafeeq.db.models import AuditLog, Order, Refund
from ui.api_client import parse_sse

STAFF = {"X-Staff-Key": "test-staff-key"}


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in (Refund, AuditLog):
            session.execute(delete(table))
        session.commit()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("STAFF_API_KEY", STAFF["X-Staff-Key"])
    yield TestClient(app)
    app.dependency_overrides.clear()


class Customer:
    def __init__(self, client: TestClient, engine: Engine, db: Session, order_id: int):
        self.client, self.engine = client, engine
        self.order_id = order_id
        customer_id = db.get(Order, order_id).customer_id
        self.headers = {"X-Customer-Id": str(customer_id)}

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


def test_staff_decision_continues_the_conversation(client, engine, db) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    customer.ask_for_refund()
    waiting = customer.post(message="أيوه")
    assert waiting["done"]["status"] == "awaiting_approval"

    # A customer cannot push it through by insisting.
    insisting = customer.post(message="أيوه موافق")
    assert insisting["done"]["status"] == "awaiting_approval"

    [item] = client.get("/approvals", headers=STAFF).json()
    assert item["order_id"] == ORDER_ABOVE_REFUND_LIMIT
    decision = {"approved": True, "staff": "Mona"}
    url = f"/approvals/{item['refund_id']}"
    result = client.post(url, json=decision, headers=STAFF)
    assert result.json() == {
        "refund_id": item["refund_id"],
        "status": "approved",
        "conversation_resumed": True,
    }
    view = customer.view()
    assert view["status"] == "completed"
    assert view["messages"][-1] == {"role": "assistant", "text": "تم الرد على طلبك."}

    assert client.get("/approvals", headers=STAFF).json() == []
    assert client.post(url, json=decision, headers=STAFF).status_code == 409


def test_decision_survives_a_failed_resume(client, engine, db, monkeypatch) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    customer.ask_for_refund()
    customer.post(message="أيوه")
    [item] = client.get("/approvals", headers=STAFF).json()

    def llm_is_down(*args) -> bool:
        raise RuntimeError("llm down")

    monkeypatch.setattr("rafeeq.api.approvals.resume_conversation", llm_is_down)
    result = client.post(
        f"/approvals/{item['refund_id']}",
        json={"approved": False, "staff": "Mona", "note": "محتاجين صورة"},
        headers=STAFF,
    )
    assert result.json()["status"] == "rejected"
    assert result.json()["conversation_resumed"] is False
    # The customer's next message picks the conversation up again.
    assert customer.post(message="في جديد؟")["done"]["status"] == "completed"


def test_conversation_is_in_progress_until_the_agent_replies(
    client, engine, db
) -> None:
    customer = Customer(client, engine, db, ORDER_ABOVE_REFUND_LIMIT)
    args = {"order_id": ORDER_ABOVE_REFUND_LIMIT, "reason": "damaged"}
    call = {"name": "request_refund", "args": args, "id": "call-1"}
    # The LLM has nothing to say after the decision, so its step fails.
    customer.agent_says(AIMessage(content="", tool_calls=[call]))
    customer.post(message="مكسور")
    customer.post(message="أيوه")
    [item] = client.get("/approvals", headers=STAFF).json()
    client.post(
        f"/approvals/{item['refund_id']}",
        json={"approved": True, "staff": "Mona"},
        headers=STAFF,
    )
    assert customer.view()["status"] == "in_progress"


@pytest.mark.parametrize("headers", [{}, {"X-Staff-Key": "wrong"}])
def test_approvals_need_the_staff_key(client, headers: dict) -> None:
    app.dependency_overrides[get_services] = lambda: None
    assert client.get("/approvals", headers=headers).status_code == 401
    body = {"approved": True, "staff": "me"}
    assert client.post("/approvals/1", json=body, headers=headers).status_code == 401


def test_approvals_are_closed_without_a_configured_key(client, monkeypatch) -> None:
    app.dependency_overrides[get_services] = lambda: None
    monkeypatch.delenv("STAFF_API_KEY")
    assert client.get("/approvals", headers={"X-Staff-Key": ""}).status_code == 401


def test_rejection_needs_a_reason(client) -> None:
    app.dependency_overrides[get_services] = lambda: None
    body = json.dumps({"approved": False, "staff": "Mona", "note": " "})
    assert client.post("/approvals/1", content=body, headers=STAFF).status_code == 422


def test_conversation_is_private_to_its_customer(client, engine, db) -> None:
    customer = Customer(client, engine, db, ORDER_DEFECTIVE_PRODUCT)
    customer.ask_for_refund()
    assert customer.view({"X-Customer-Id": "150"})["messages"] == []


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
    response = client.post("/chat", json=body, headers={"X-Customer-Id": "1"})
    assert response.status_code == 422

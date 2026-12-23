"""The orders on the store page."""

from collections.abc import Iterator
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session, sessionmaker

from data.seed import ORDER_ABOVE_REFUND_LIMIT, REFERENCE_DATE
from rafeeq.api.main import app
from rafeeq.api.services import get_services
from rafeeq.auth import create_token
from rafeeq.db.models import Order, Refund, RefundStatus


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    services = SimpleNamespace(
        sessions=sessionmaker(engine), today=REFERENCE_DATE.date()
    )
    app.dependency_overrides[get_services] = lambda: services
    with Session(engine) as session:
        yield session
        session.rollback()
        session.execute(delete(Refund))
        session.commit()
    app.dependency_overrides.clear()


def orders(customer_id: int) -> dict[int, dict]:
    headers = {"Authorization": f"Bearer {create_token('customer', customer_id)}"}
    response = TestClient(app).get("/orders", headers=headers)
    return {order["order_id"]: order for order in response.json()["orders"]}


def test_a_customer_sees_only_their_own_orders(db: Session) -> None:
    order = db.get(Order, ORDER_ABOVE_REFUND_LIMIT)
    mine = orders(order.customer_id)
    assert Decimal(mine[order.id]["total_sar"]) == order.total
    assert order.id not in orders(order.customer_id + 1)
    assert TestClient(app).get("/orders").status_code == 401
    staff = {"Authorization": f"Bearer {create_token('staff', 'mona')}"}
    assert TestClient(app).get("/orders", headers=staff).status_code == 401


def test_an_order_shows_its_newest_refund(db: Session) -> None:
    order = db.get(Order, ORDER_ABOVE_REFUND_LIMIT)
    assert orders(order.customer_id)[order.id]["items"][0]["refund_status"] is None
    for number, status in enumerate((RefundStatus.REJECTED, RefundStatus.APPROVED)):
        refund = Refund(
            order_id=order.id,
            amount=order.total,
            reason="damaged",
            conversation_id="c1",
            status=status,
            decision_note=f"note {number}",
            idempotency_key=f"key-{number}",
        )
        db.add(refund)
        db.commit()
        [item, *_] = orders(order.customer_id)[order.id]["items"]
        assert item["refund_status"] == status.value
        assert item["staff_note"] == f"note {number}"


def test_the_store_page_runs_only_its_own_scripts() -> None:
    response = TestClient(app).get("/")
    assert "متجر رفيق" in response.text
    assert "script-src 'self'" in response.headers["content-security-policy"]

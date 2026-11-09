from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data.seed import (
    ORDER_DEFECTIVE_PRODUCT,
    ORDER_DELAYED_OVER_A_WEEK,
    ORDER_ONE_DAY_PAST_RETURN,
    REFERENCE_DATE,
    build_store,
)
from rafeeq.db.models import Base, Order, OrderStatus, ProductCategory
from rafeeq.tools.orders import get_order_status, list_customer_orders
from rafeeq.tools.returns import check_return_eligibility

TODAY = REFERENCE_DATE.date()


@pytest.fixture(scope="module")
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        customers, products, orders = build_store()
        session.add_all(customers + products + orders)
        session.commit()
        yield session


def owner_of(session: Session, order_id: int) -> int:
    return session.get(Order, order_id).customer_id


def test_order_status_for_its_owner(session: Session) -> None:
    result = get_order_status(
        session, owner_of(session, ORDER_DELAYED_OVER_A_WEEK), ORDER_DELAYED_OVER_A_WEEK
    )
    assert result["status"] == "delayed"
    assert result["tracking_number"] == "RFQ00000001"


def test_other_customers_order_looks_like_a_missing_order(session: Session) -> None:
    stranger = owner_of(session, ORDER_DELAYED_OVER_A_WEEK) + 1
    assert get_order_status(session, stranger, ORDER_DELAYED_OVER_A_WEEK) == {
        "error": "order_not_found"
    }
    assert get_order_status(session, stranger, 999_999) == {"error": "order_not_found"}


def test_list_shows_only_the_customers_newest_orders(session: Session) -> None:
    customer_id = owner_of(session, ORDER_DEFECTIVE_PRODUCT)
    orders = list_customer_orders(session, customer_id, limit=3)["orders"]
    own_ids = {
        o.id
        for o in session.scalars(select(Order).where(Order.customer_id == customer_id))
    }
    assert {o["order_id"] for o in orders} <= own_ids
    dates = [o["ordered_on"] for o in orders]
    assert dates == sorted(dates, reverse=True)


def test_one_day_past_the_return_window(session: Session) -> None:
    customer_id = owner_of(session, ORDER_ONE_DAY_PAST_RETURN)
    result = check_return_eligibility(
        session, customer_id, ORDER_ONE_DAY_PAST_RETURN, TODAY
    )
    [item] = result["items"]
    assert item["reason"] == "return_window_passed"
    assert result["days_since_delivery"] == item["return_window_days"] + 1


@pytest.mark.parametrize(("days", "eligible"), [(14, True), (15, False)])
def test_last_return_day_is_still_accepted(
    session: Session, days: int, eligible: bool
) -> None:
    order = session.get(Order, ORDER_DEFECTIVE_PRODUCT)
    today = order.delivered_at.date() + timedelta(days=days)
    result = check_return_eligibility(session, order.customer_id, order.id, today)
    assert result["items"][0]["eligible"] is eligible


def test_undelivered_order_cannot_be_returned(session: Session) -> None:
    customer_id = owner_of(session, ORDER_DELAYED_OVER_A_WEEK)
    result = check_return_eligibility(
        session, customer_id, ORDER_DELAYED_OVER_A_WEEK, TODAY
    )
    assert result["reason"] == "not_delivered"


def test_consumables_are_never_returnable(session: Session) -> None:
    order = next(
        o
        for o in session.scalars(
            select(Order).where(Order.status == OrderStatus.DELIVERED)
        )
        if any(i.product.category is ProductCategory.CONSUMABLE for i in o.items)
    )
    result = check_return_eligibility(session, order.customer_id, order.id, TODAY)
    reasons = {i["category"]: i["reason"] for i in result["items"]}
    assert reasons["consumable"] == "category_not_returnable"

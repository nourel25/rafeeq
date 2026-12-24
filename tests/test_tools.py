from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from data.seed import (
    ORDER_DEFECTIVE_PRODUCT,
    ORDER_DELAYED_OVER_A_WEEK,
    ORDER_ONE_DAY_PAST_RETURN,
    REFERENCE_DATE,
)
from rafeeq.db.models import Order, OrderStatus, ProductCategory
from rafeeq.tools.orders import (
    ORDER_NOT_FOUND,
    get_order_status,
    list_customer_orders,
)
from rafeeq.tools.returns import check_return_eligibility

TODAY = REFERENCE_DATE.date()


def owner_of(session: Session, order_id: int) -> int:
    return session.get(Order, order_id).customer_id


def test_order_status_for_its_owner(session: Session) -> None:
    result = get_order_status(
        session, owner_of(session, ORDER_DELAYED_OVER_A_WEEK), ORDER_DELAYED_OVER_A_WEEK
    )
    assert result["status"] == "delayed"
    assert result["tracking_number"] == "RFQ00000001"


def test_other_customers_order_looks_like_a_missing_order(session: Session) -> None:
    # Any difference would tell a stranger which order numbers are real.
    stranger = owner_of(session, ORDER_DELAYED_OVER_A_WEEK) + 1
    real = get_order_status(session, stranger, ORDER_DELAYED_OVER_A_WEEK)
    missing = get_order_status(session, stranger, 999_999)
    assert real == missing == ORDER_NOT_FOUND


def test_list_shows_only_the_customers_newest_orders(session: Session) -> None:
    customer_id = owner_of(session, ORDER_DEFECTIVE_PRODUCT)
    result = list_customer_orders(session, customer_id, limit=3)
    orders = result["orders"]
    own_ids = {
        o.id
        for o in session.scalars(select(Order).where(Order.customer_id == customer_id))
    }
    assert {o["order_id"] for o in orders} <= own_ids
    dates = [o["ordered_on"] for o in orders]
    assert dates == sorted(dates, reverse=True)
    # The LLM has no other way to know whose orders it is showing.
    assert result["customer_id"] == customer_id
    assert f"Customer {customer_id} " in result["note"]


def test_one_day_past_the_return_window(session: Session) -> None:
    customer_id = owner_of(session, ORDER_ONE_DAY_PAST_RETURN)
    result = check_return_eligibility(
        session, customer_id, ORDER_ONE_DAY_PAST_RETURN, TODAY
    )
    [item] = result["items"]
    assert item["reason"] == "return_window_passed"
    delivered = session.get(Order, ORDER_ONE_DAY_PAST_RETURN).delivered_at.date()
    last_report_day = (delivered + timedelta(days=7)).isoformat()
    assert result["damaged_refund_until"] == last_report_day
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

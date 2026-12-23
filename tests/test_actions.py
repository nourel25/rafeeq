"""The rules on writing: policy, money, idempotency and the audit log."""

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session

from data.seed import (
    ORDER_ABOVE_REFUND_LIMIT,
    ORDER_DEFECTIVE_PRODUCT,
    ORDER_DELAYED_OVER_A_WEEK,
    ORDER_ONE_DAY_PAST_RETURN,
    REFERENCE_DATE,
)
from rafeeq.config import REFUND_APPROVAL_LIMIT
from rafeeq.db.models import (
    AuditLog,
    Escalation,
    Order,
    OrderStatus,
    ProductCategory,
    Refund,
    RefundStatus,
    ReturnRequest,
    Ticket,
    TicketCategory,
)
from rafeeq.tools.actions import (
    MONEY_ARRIVES,
    Caller,
    RefundReason,
    create_return,
    create_ticket,
    decide_refund,
    describe_refund,
    escalate_to_human,
    propose_refund,
    propose_return,
    request_refund,
)
from rafeeq.tools.orders import ORDER_NOT_FOUND

TODAY = REFERENCE_DATE.date()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in (ReturnRequest, Refund, Ticket, Escalation, AuditLog):
            session.execute(delete(table))
        session.commit()


def owner(db: Session, order_id: int, **changes) -> Caller:
    values = {
        "customer_id": db.get(Order, order_id).customer_id,
        "conversation_id": "conv-1",
        "today": TODAY,
    }
    return Caller(**(values | changes))


def first_item(db: Session, order_id: int) -> int:
    return db.get(Order, order_id).items[0].id


def count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model))


def recent_order_with_split_total(db: Session) -> Order:
    """Delivered, several items, each within the limit but not together."""
    return next(
        order
        for order in db.scalars(
            select(Order).where(Order.status == OrderStatus.DELIVERED)
        )
        if len(order.items) > 1
        and order.total > REFUND_APPROVAL_LIMIT
        and all(i.quantity * i.unit_price <= REFUND_APPROVAL_LIMIT for i in order.items)
    )


def test_return_is_written_once_with_one_audit_entry(db: Session) -> None:
    caller = owner(db, ORDER_DEFECTIVE_PRODUCT)
    item = first_item(db, ORDER_DEFECTIVE_PRODUCT)
    args = (ORDER_DEFECTIVE_PRODUCT, item, "changed my mind")

    first = create_return(db, caller, "key-1", *args)
    again = create_return(db, caller, "key-1", *args)

    assert first["status"] == "requested"
    assert again == first
    assert count(db, ReturnRequest) == 1
    [entry] = db.scalars(select(AuditLog))
    assert (entry.actor, entry.action, entry.entity_id) == (
        "agent",
        "create_return",
        first["return_id"],
    )


def test_second_return_for_the_same_item_is_refused(db: Session) -> None:
    caller = owner(db, ORDER_DEFECTIVE_PRODUCT)
    item = first_item(db, ORDER_DEFECTIVE_PRODUCT)
    create_return(db, caller, "key-1", ORDER_DEFECTIVE_PRODUCT, item, "no need")
    result = create_return(
        db, caller, "key-2", ORDER_DEFECTIVE_PRODUCT, item, "no need"
    )
    assert result["error"] == "return_already_exists"
    assert count(db, ReturnRequest) == 1


def test_return_one_day_late_is_refused(db: Session) -> None:
    result = create_return(
        db,
        owner(db, ORDER_ONE_DAY_PAST_RETURN),
        "key-1",
        ORDER_ONE_DAY_PAST_RETURN,
        first_item(db, ORDER_ONE_DAY_PAST_RETURN),
        "too small",
    )
    assert result["error"] == "return_window_passed"
    assert count(db, ReturnRequest) == 0
    assert count(db, AuditLog) == 0


def test_item_must_belong_to_the_order(db: Session) -> None:
    result = propose_return(
        db,
        owner(db, ORDER_DEFECTIVE_PRODUCT),
        ORDER_DEFECTIVE_PRODUCT,
        first_item(db, ORDER_ABOVE_REFUND_LIMIT),
        "x",
    )
    assert result == {"error": "item_not_in_order"}


def test_nobody_can_act_on_another_customers_order(db: Session) -> None:
    stranger = owner(db, ORDER_DEFECTIVE_PRODUCT, customer_id=150)
    order, item = ORDER_DEFECTIVE_PRODUCT, first_item(db, ORDER_DEFECTIVE_PRODUCT)
    results = [
        create_return(db, stranger, "k1", order, item, "x"),
        request_refund(db, stranger, "k2", order, RefundReason.DAMAGED, item),
        create_ticket(db, stranger, "k3", TicketCategory.DAMAGED, "x", order),
    ]
    assert results == [ORDER_NOT_FOUND] * 3


def test_small_refund_is_approved_with_the_amount_from_the_order(db: Session) -> None:
    result = request_refund(
        db,
        owner(db, ORDER_DEFECTIVE_PRODUCT),
        "key-1",
        ORDER_DEFECTIVE_PRODUCT,
        RefundReason.DAMAGED,
    )
    assert result["status"] == "approved"
    assert Decimal(result["amount_sar"]) == db.get(Order, ORDER_DEFECTIVE_PRODUCT).total
    assert result["money_arrives"] == MONEY_ARRIVES


def test_refund_above_the_limit_waits_for_staff(db: Session) -> None:
    caller = owner(db, ORDER_ABOVE_REFUND_LIMIT)
    result = request_refund(
        db, caller, "key-1", ORDER_ABOVE_REFUND_LIMIT, RefundReason.DAMAGED
    )
    assert result["status"] == "pending_approval"
    assert "money_arrives" not in result

    decided = decide_refund(db, result["refund_id"], True, "Mona", None)
    assert describe_refund(decided)["money_arrives"] == MONEY_ARRIVES
    assert decided.status is RefundStatus.APPROVED
    assert decided.decided_by == "Mona"
    # The decision is final: a second click changes nothing.
    assert decide_refund(db, result["refund_id"], False, "Ali", "no") is None
    assert [(a.actor, a.action) for a in db.scalars(select(AuditLog))] == [
        ("agent", "request_refund"),
        ("staff:Mona", "approve_refund"),
    ]


@pytest.mark.parametrize(("price", "waits"), [("500.00", False), ("500.01", True)])
def test_limit_itself_does_not_need_staff(db: Session, price: str, waits: bool) -> None:
    order = db.get(Order, ORDER_DEFECTIVE_PRODUCT)
    order.items[0].unit_price = Decimal(price)
    proposal = propose_refund(
        db,
        owner(db, ORDER_DEFECTIVE_PRODUCT),
        ORDER_DEFECTIVE_PRODUCT,
        RefundReason.DAMAGED,
    )
    assert proposal["needs_staff_approval"] is waits


def order_with_a_large_and_a_small_item(db: Session) -> Order:
    """Delivered, with one product above the approval limit and one within it."""
    for order in db.scalars(select(Order).where(Order.status == OrderStatus.DELIVERED)):
        above = [i.quantity * i.unit_price > REFUND_APPROVAL_LIMIT for i in order.items]
        if any(above) and not all(above):
            return order
    raise AssertionError("the seed store has no such order")


@pytest.mark.parametrize(
    "reason",
    [RefundReason.DAMAGED, RefundReason.WRONG_ITEM, RefundReason.MISSING_ITEM],
)
def test_one_bad_product_does_not_refund_the_whole_order(
    db: Session, reason: RefundReason
) -> None:
    order = recent_order_with_split_total(db)
    caller = owner(db, order.id, today=order.delivered_at.date())

    refused = request_refund(db, caller, "k1", order.id, reason)

    assert refused["error"] == "item_id_required"
    assert [i["item_id"] for i in refused["items"]] == [i.id for i in order.items]
    assert count(db, Refund) == 0
    item = order.items[0]
    refund = request_refund(db, caller, "k2", order.id, reason, item.id)
    assert Decimal(refund["amount_sar"]) == item.quantity * item.unit_price


def test_the_customer_sees_how_many_pieces_are_refunded(db: Session) -> None:
    order = next(
        o
        for o in db.scalars(select(Order).where(Order.status == OrderStatus.DELIVERED))
        if len(o.items) == 1 and o.items[0].quantity == 2
    )
    caller = owner(db, order.id, today=order.delivered_at.date())
    named = [f"{order.items[0].product.name} × 2"]
    proposal = propose_refund(db, caller, order.id, RefundReason.DAMAGED)
    assert proposal["products"] == named
    refund = request_refund(db, caller, "k1", order.id, RefundReason.DAMAGED)
    assert refund["products"] == named


def test_a_late_order_is_refunded_as_a_whole(db: Session) -> None:
    order = next(
        o
        for o in db.scalars(select(Order).where(Order.status == OrderStatus.DELAYED))
        if len(o.items) > 1
    )
    caller = owner(db, order.id, today=order.expected_delivery + timedelta(days=8))
    proposal = propose_refund(db, caller, order.id, RefundReason.LATE_DELIVERY)
    assert Decimal(proposal["amount_sar"]) == order.total


def test_splitting_a_refund_does_not_avoid_staff(db: Session) -> None:
    order = recent_order_with_split_total(db)
    caller = owner(db, order.id, today=order.delivered_at.date())
    statuses = [
        request_refund(
            db, caller, f"key-{item.id}", order.id, RefundReason.DAMAGED, item.id
        )["status"]
        for item in order.items
    ]
    assert statuses[0] == "approved"
    assert statuses[-1] == "pending_approval"


def test_a_smaller_refund_after_a_rejection_needs_staff_again(db: Session) -> None:
    order = order_with_a_large_and_a_small_item(db)
    caller = owner(db, order.id, today=order.delivered_at.date())
    by_amount = sorted(order.items, key=lambda i: i.quantity * i.unit_price)
    small, large = by_amount[0].id, by_amount[-1].id
    first = request_refund(db, caller, "k1", order.id, RefundReason.DAMAGED, large)
    rejected = decide_refund(db, first["refund_id"], False, "mona", "no")
    assert "money_arrives" not in describe_refund(rejected)
    second = request_refund(db, caller, "k2", order.id, RefundReason.DAMAGED, small)
    assert second["status"] == "pending_approval"


def test_an_impossible_order_number_is_not_found(db: Session) -> None:
    caller = owner(db, ORDER_DEFECTIVE_PRODUCT)
    result = propose_refund(db, caller, 966500000001, RefundReason.DAMAGED)
    assert result == ORDER_NOT_FOUND


def test_same_item_is_not_refunded_twice(db: Session) -> None:
    order_id = ORDER_DEFECTIVE_PRODUCT
    caller, item = owner(db, order_id), first_item(db, order_id)
    request_refund(db, caller, "k1", order_id, RefundReason.DAMAGED, item)
    for key, item_id in (("k2", item), ("k3", None)):
        result = request_refund(
            db, caller, key, order_id, RefundReason.DAMAGED, item_id
        )
        assert result["error"] == "refund_already_exists"
    assert count(db, Refund) == 1


def test_changed_mind_needs_a_return_first(db: Session) -> None:
    order_id = ORDER_DEFECTIVE_PRODUCT
    caller, item = owner(db, order_id), first_item(db, order_id)
    args = (order_id, RefundReason.CHANGED_MIND, item)
    assert request_refund(db, caller, "k1", *args) == {"error": "return_required_first"}
    create_return(db, caller, "k2", order_id, item, "changed my mind")
    assert request_refund(db, caller, "k3", *args)["status"] == "approved"


@pytest.mark.parametrize(("days", "allowed"), [(7, True), (8, False)])
def test_damage_must_be_reported_within_a_week(
    db: Session, days: int, allowed: bool
) -> None:
    order = db.get(Order, ORDER_DEFECTIVE_PRODUCT)
    today = order.delivered_at.date() + timedelta(days=days)
    caller = owner(db, order.id, today=today)
    result = propose_refund(db, caller, order.id, RefundReason.DAMAGED)
    assert ("error" not in result) is allowed


@pytest.mark.parametrize(("days", "allowed"), [(8, True), (7, False)])
def test_late_refund_needs_more_than_a_week(
    db: Session, days: int, allowed: bool
) -> None:
    order = db.get(Order, ORDER_DELAYED_OVER_A_WEEK)
    caller = owner(db, order.id, today=order.expected_delivery + timedelta(days=days))
    result = propose_refund(db, caller, order.id, RefundReason.LATE_DELIVERY)
    assert ("error" not in result) is allowed


def test_damaged_consumable_can_be_refunded_but_not_returned(db: Session) -> None:
    order = next(
        o
        for o in db.scalars(select(Order).where(Order.status == OrderStatus.DELIVERED))
        if o.items[0].product.category is ProductCategory.CONSUMABLE
    )
    caller = owner(db, order.id, today=order.delivered_at.date())
    item = order.items[0].id
    refused = propose_return(db, caller, order.id, item, "x")
    assert refused["error"] == "category_not_returnable"
    refund = propose_refund(db, caller, order.id, RefundReason.DAMAGED, item)
    assert "error" not in refund


def test_one_open_ticket_per_order_and_problem(db: Session) -> None:
    order_id = ORDER_DELAYED_OVER_A_WEEK
    caller = owner(db, order_id)
    args = (TicketCategory.LATE_DELIVERY, "10 days late", order_id)
    first = create_ticket(db, caller, "k1", *args)
    assert first["status"] == "open"
    assert create_ticket(db, caller, "k2", *args) == {
        "error": "ticket_already_exists",
        "ticket_id": first["ticket_id"],
    }


def test_one_open_escalation_per_conversation(db: Session) -> None:
    caller = owner(db, ORDER_DELAYED_OVER_A_WEEK)
    first = escalate_to_human(db, caller, "k1", "wants a new address")
    assert escalate_to_human(db, caller, "k2", "again") == first
    assert count(db, Escalation) == 1

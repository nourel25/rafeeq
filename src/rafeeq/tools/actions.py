"""Tools that write: returns, refunds, tickets and escalations.

Every rule is checked here, in code, whatever the LLM asked for: who owns the
order, whether the policy allows the action, and how much money it is. The LLM
never sends an amount.

`propose` checks an action and describes it without writing anything. `execute`
checks it again and writes the row and its audit entry in one transaction. The
idempotency key makes a repeated `execute` return the row that already exists.
"""

import enum
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rafeeq.config import REFUND_APPROVAL_LIMIT
from rafeeq.db.models import (
    AuditLog,
    CaseStatus,
    Escalation,
    Order,
    OrderItem,
    OrderStatus,
    Refund,
    RefundStatus,
    ReturnRequest,
    Ticket,
    TicketCategory,
)
from rafeeq.tools.orders import ORDER_NOT_FOUND, find_customer_order
from rafeeq.tools.returns import PROBLEM_REPORT_DAYS, check_return_eligibility

LATE_REFUND_AFTER_DAYS = 7  # Past the expected delivery date.
REFUND_BUSINESS_DAYS = 7
BANK_BUSINESS_DAYS = 5
# Without a date in the tool result, the LLM promised "a few business days".
MONEY_ARRIVES = (
    f"Within {REFUND_BUSINESS_DAYS} business days. If the product has to come back, "
    "they start when it is accepted after inspection. The bank can add up to "
    f"{BANK_BUSINESS_DAYS} business days."
)

AGENT = "agent"


class RefundReason(enum.StrEnum):
    CHANGED_MIND = "changed_mind"
    DAMAGED = "damaged"
    WRONG_ITEM = "wrong_item"
    MISSING_ITEM = "missing_item"
    LATE_DELIVERY = "late_delivery"


# These are about a product. A request for the whole order would also refund the
# products that arrived fine.
PRODUCT_PROBLEMS = {
    RefundReason.DAMAGED,
    RefundReason.WRONG_ITEM,
    RefundReason.MISSING_ITEM,
}


@dataclass(frozen=True)
class Caller:
    """Who is asking, from the session. Never filled in by the LLM."""

    customer_id: int
    conversation_id: str
    today: date


def _error(code: str, **details) -> dict:
    return {"error": code, **details}


def _write(session: Session, row, action: str, details: dict, key: str) -> None:
    """Insert the row and its audit entry together, or neither."""
    row.idempotency_key = key
    session.add(row)
    session.flush()
    record(session, AGENT, action, row, details)
    session.commit()


def record(session: Session, actor: str, action: str, row, details: dict) -> None:
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            entity=row.__tablename__,
            entity_id=row.id,
            details=details,
        )
    )


def _run_once(
    session: Session, model: type, key: str, write: Callable, describe: Callable
) -> dict:
    """Return the row that already has this key, or call `write` to create it."""
    by_key = select(model).where(model.idempotency_key == key)
    if existing := session.scalar(by_key):
        return describe(existing)
    try:
        result = write()
    except IntegrityError:
        # The same call ran twice at once, and the other one won.
        session.rollback()
        if existing := session.scalar(by_key):
            return describe(existing)
        raise
    # Releases the order lock when a rule stopped the write.
    session.rollback()
    # The rule may have stopped it because of this same call, which ran at the
    # same moment and got the lock first.
    if "error" in result and (existing := session.scalar(by_key)):
        return describe(existing)
    return result


def _find_item(order: Order, item_id: int) -> OrderItem | None:
    return next((item for item in order.items if item.id == item_id), None)


def _name_with_quantity(item: OrderItem) -> str:
    """A refund covers every piece, so the customer has to see how many."""
    name = item.product.name
    return f"{name} × {item.quantity}" if item.quantity > 1 else name


def _lock_order(session: Session, order_id: int) -> None:
    # Two refunds for one order must not both pass the checks. SQLite, used in
    # the tests, ignores FOR UPDATE.
    session.execute(select(Order.id).where(Order.id == order_id).with_for_update())


# Returns


def propose_return(
    session: Session, caller: Caller, order_id: int, item_id: int, reason: str
) -> dict:
    eligibility = check_return_eligibility(
        session, caller.customer_id, order_id, caller.today
    )
    if "error" in eligibility:
        return eligibility
    if "items" not in eligibility:
        return _error(eligibility["reason"])
    item = next((i for i in eligibility["items"] if i["item_id"] == item_id), None)
    if item is None:
        return _error("item_not_in_order")
    if not item["eligible"]:
        return _error(item["reason"], last_return_day=item["last_return_day"])
    open_return = session.scalar(
        select(ReturnRequest).where(ReturnRequest.order_item_id == item_id)
    )
    if open_return:
        return _error("return_already_exists", return_id=open_return.id)
    return {
        "action": "create_return",
        "order_id": order_id,
        "item_id": item_id,
        "product": item["product"],
        "reason": reason,
    }


def create_return(
    session: Session,
    caller: Caller,
    key: str,
    order_id: int,
    item_id: int,
    reason: str,
) -> dict:
    def write() -> dict:
        _lock_order(session, order_id)
        proposal = propose_return(session, caller, order_id, item_id, reason)
        if "error" in proposal:
            return proposal
        row = ReturnRequest(order_item_id=item_id, reason=reason)
        _write(session, row, "create_return", proposal, key)
        return describe(row)

    def describe(row: ReturnRequest) -> dict:
        return {"return_id": row.id, "status": row.status.value, "order_id": order_id}

    return _run_once(session, ReturnRequest, key, write, describe)


# Refunds


def _active_refunds(session: Session, order_id: int) -> list[Refund]:
    return list(
        session.scalars(
            select(Refund).where(
                Refund.order_id == order_id, Refund.status != RefundStatus.REJECTED
            )
        )
    )


def _refund_blocked(
    session: Session,
    order: Order,
    items: list[OrderItem],
    reason: RefundReason,
    today: date,
) -> str | None:
    """The policy rule that forbids this refund, or None."""
    if reason is RefundReason.LATE_DELIVERY:
        undelivered = order.status in {OrderStatus.SHIPPED, OrderStatus.DELAYED}
        days_late = (today - order.expected_delivery).days
        if undelivered and days_late > LATE_REFUND_AFTER_DAYS:
            return None
        return "not_late_enough"
    if order.status is not OrderStatus.DELIVERED or order.delivered_at is None:
        return "not_delivered"
    if reason is RefundReason.CHANGED_MIND:
        returned = set(
            session.scalars(
                select(ReturnRequest.order_item_id).where(
                    ReturnRequest.order_item_id.in_([item.id for item in items])
                )
            )
        )
        if returned != {item.id for item in items}:
            return "return_required_first"
        return None
    if (today - order.delivered_at.date()).days > PROBLEM_REPORT_DAYS:
        return "report_window_passed"
    return None


def propose_refund(
    session: Session,
    caller: Caller,
    order_id: int,
    reason: RefundReason,
    item_id: int | None = None,
) -> dict:
    order = find_customer_order(session, caller.customer_id, order_id)
    if order is None:
        return dict(ORDER_NOT_FOUND)
    if item_id is None:
        items = list(order.items)
    elif item := _find_item(order, item_id):
        items = [item]
    else:
        return _error("item_not_in_order")
    if blocked := _refund_blocked(session, order, items, reason, caller.today):
        return _error(blocked)
    if item_id is None and reason in PRODUCT_PROBLEMS and len(items) > 1:
        return _error(
            "item_id_required",
            items=[{"item_id": i.id, "product": i.product.name} for i in items],
            note="Call request_refund once for each product with the problem. Ask "
            "which product it is if the customer did not say.",
        )

    active = _active_refunds(session, order_id)
    for refund in active:
        if item_id is None or refund.order_item_id in {None, item_id}:
            return _error(
                "refund_already_exists",
                refund_id=refund.id,
                refund_status=refund.status.value,
            )
    amount = sum((i.quantity * i.unit_price for i in items), Decimal(0))
    # The limit is on the order's total, so splitting a refund does not avoid it.
    order_total = amount + sum((r.amount for r in active), Decimal(0))
    # After staff said no, a smaller request must not get through without them.
    rejected = session.scalar(
        select(Refund.id).where(
            Refund.order_id == order_id, Refund.status == RefundStatus.REJECTED
        )
    )
    return {
        "action": "request_refund",
        "order_id": order_id,
        "item_id": item_id,
        "products": [_name_with_quantity(item) for item in items],
        "reason": reason.value,
        "amount_sar": str(amount),
        "needs_staff_approval": order_total > REFUND_APPROVAL_LIMIT
        or rejected is not None,
    }


def describe_refund(refund: Refund) -> dict:
    result = {
        "refund_id": refund.id,
        "order_id": refund.order_id,
        "products": [
            _name_with_quantity(item)
            for item in refund.order.items
            if refund.order_item_id in {None, item.id}
        ],
        "amount_sar": str(refund.amount),
        "status": refund.status.value,
    }
    if refund.decision_note:
        result["staff_note"] = refund.decision_note
    if refund.status is RefundStatus.APPROVED:
        result["money_arrives"] = MONEY_ARRIVES
    return result


def request_refund(
    session: Session,
    caller: Caller,
    key: str,
    order_id: int,
    reason: RefundReason,
    item_id: int | None = None,
) -> dict:
    def write() -> dict:
        _lock_order(session, order_id)
        proposal = propose_refund(session, caller, order_id, reason, item_id)
        if "error" in proposal:
            return proposal
        waits = proposal["needs_staff_approval"]
        row = Refund(
            order_id=order_id,
            order_item_id=item_id,
            amount=Decimal(proposal["amount_sar"]),
            reason=reason.value,
            conversation_id=caller.conversation_id,
            status=RefundStatus.PENDING_APPROVAL if waits else RefundStatus.APPROVED,
        )
        _write(session, row, "request_refund", proposal, key)
        return describe_refund(row)

    return _run_once(session, Refund, key, write, describe_refund)


def decide_refund(
    session: Session, refund_id: int, approved: bool, staff: str, note: str | None
) -> Refund | None:
    """Record a staff decision. Returns None unless the refund was waiting for one."""
    refund = session.scalar(
        select(Refund).where(Refund.id == refund_id).with_for_update()
    )
    if refund is None or refund.status is not RefundStatus.PENDING_APPROVAL:
        session.rollback()
        return None
    refund.status = RefundStatus.APPROVED if approved else RefundStatus.REJECTED
    refund.decided_by = staff
    refund.decided_at = datetime.now(UTC)
    refund.decision_note = note
    action = "approve_refund" if approved else "reject_refund"
    record(session, f"staff:{staff}"[:50], action, refund, {"note": note})
    session.commit()
    return refund


# Tickets and escalations


def propose_ticket(
    session: Session,
    caller: Caller,
    category: TicketCategory,
    description: str,
    order_id: int | None = None,
) -> dict:
    if order_id is not None:
        if find_customer_order(session, caller.customer_id, order_id) is None:
            return dict(ORDER_NOT_FOUND)
        open_ticket = session.scalar(
            select(Ticket).where(
                Ticket.order_id == order_id,
                Ticket.category == category,
                Ticket.status == CaseStatus.OPEN,
            )
        )
        if open_ticket:
            return _error("ticket_already_exists", ticket_id=open_ticket.id)
    return {
        "action": "create_ticket",
        "order_id": order_id,
        "category": category.value,
        "description": description,
    }


def create_ticket(
    session: Session,
    caller: Caller,
    key: str,
    category: TicketCategory,
    description: str,
    order_id: int | None = None,
) -> dict:
    def write() -> dict:
        if order_id is not None:
            _lock_order(session, order_id)
        proposal = propose_ticket(session, caller, category, description, order_id)
        if "error" in proposal:
            return proposal
        row = Ticket(
            customer_id=caller.customer_id,
            order_id=order_id,
            category=category,
            description=description,
        )
        _write(session, row, "create_ticket", proposal, key)
        return describe(row)

    def describe(row: Ticket) -> dict:
        return {"ticket_id": row.id, "status": row.status.value}

    return _run_once(session, Ticket, key, write, describe)


def escalate_to_human(session: Session, caller: Caller, key: str, summary: str) -> dict:
    """Hand the conversation to staff. Always allowed, once per conversation."""

    def write() -> dict:
        open_escalation = session.scalar(
            select(Escalation).where(
                Escalation.customer_id == caller.customer_id,
                Escalation.conversation_id == caller.conversation_id,
                Escalation.status == CaseStatus.OPEN,
            )
        )
        if open_escalation:
            return describe(open_escalation)
        row = Escalation(
            customer_id=caller.customer_id,
            conversation_id=caller.conversation_id,
            summary=summary,
        )
        _write(session, row, "escalate_to_human", {"summary": summary}, key)
        return describe(row)

    def describe(row: Escalation) -> dict:
        return {"escalation_id": row.id, "status": row.status.value}

    return _run_once(session, Escalation, key, write, describe)

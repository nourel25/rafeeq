"""Read-only order tools. The customer id always comes from the session, never from the LLM."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from rafeeq.db.models import Order

# The same for a missing order and for another customer's order, so that nobody
# learns which numbers are real. Without the note, the LLM told a customer that a
# real order does not exist.
ORDER_NOT_FOUND = {
    "error": "order_not_found",
    "note": "No order with this number on this customer's account. Say it like that, "
    "not that the order does not exist.",
}
# Customer 84 asked for the orders of customer 81, and the LLM showed them their own
# orders as "the orders of customer 81". Without the number, it still did.
OWN_ORDERS_NOTE = (
    "Customer {customer_id} is the one who is logged in, and these are their orders. "
    "You cannot see the orders of any other customer. If they asked for them, say so."
)
LARGEST_ID = 2**31 - 1  # Postgres raises an error for a larger INTEGER.


def find_customer_order(
    session: Session, customer_id: int, order_id: int
) -> Order | None:
    if order_id > LARGEST_ID:
        return None
    order = session.get(Order, order_id)
    if order is None or order.customer_id != customer_id:
        return None
    return order


def get_order_status(session: Session, customer_id: int, order_id: int) -> dict:
    order = find_customer_order(session, customer_id, order_id)
    if order is None:
        return dict(ORDER_NOT_FOUND)
    return {
        "order_id": order.id,
        "status": order.status.value,
        "ordered_on": order.ordered_at.date().isoformat(),
        "expected_delivery": order.expected_delivery.isoformat(),
        "delivered_on": order.delivered_at.date().isoformat()
        if order.delivered_at
        else None,
        "tracking_number": order.tracking_number,
        "items": [
            {"product": item.product.name, "quantity": item.quantity}
            for item in order.items
        ],
    }


def list_customer_orders(session: Session, customer_id: int, limit: int = 5) -> dict:
    orders = session.scalars(
        select(Order)
        .where(Order.customer_id == customer_id)
        .order_by(Order.ordered_at.desc())
        .limit(limit)
    )
    return {
        "customer_id": customer_id,
        "orders": [
            {
                "order_id": order.id,
                "status": order.status.value,
                "ordered_on": order.ordered_at.date().isoformat(),
                "total_sar": str(order.total),
                "products": [item.product.name for item in order.items],
            }
            for order in orders
        ],
        "note": OWN_ORDERS_NOTE.format(customer_id=customer_id),
    }

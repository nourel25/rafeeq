"""The customer's own orders, for the store page. The agent does not use this."""

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from rafeeq.api.login import CustomerId, ServicesDep
from rafeeq.db.models import Order, Refund, ReturnRequest

router = APIRouter()

MAX_ORDERS = 10


class ItemView(BaseModel):
    product: str
    quantity: int
    price_sar: Decimal  # For the whole quantity.
    # The newest refund that covers this product, and its return if there is one.
    refund_status: str | None
    staff_note: str | None
    return_status: str | None


class OrderView(BaseModel):
    order_id: int
    status: str
    ordered_on: date
    expected_delivery: date
    delivered_on: date | None
    total_sar: Decimal
    items: list[ItemView]


class StoreOrders(BaseModel):
    today: date  # The demo store lives on a fixed day.
    orders: list[OrderView]


def view_order(db: Session, order: Order) -> OrderView:
    by_order = select(Refund).where(Refund.order_id == order.id).order_by(Refund.id)
    refunds = list(db.scalars(by_order))
    item_ids = [item.id for item in order.items]
    by_item = select(ReturnRequest).where(ReturnRequest.order_item_id.in_(item_ids))
    returns = {row.order_item_id: row.status.value for row in db.scalars(by_item)}

    items = []
    for item in order.items:
        # A refund without an item covers the whole order.
        covering = [r for r in refunds if r.order_item_id in {None, item.id}]
        refund = covering[-1] if covering else None
        items.append(
            ItemView(
                product=item.product.name,
                quantity=item.quantity,
                price_sar=item.quantity * item.unit_price,
                refund_status=refund.status.value if refund else None,
                staff_note=refund.decision_note if refund else None,
                return_status=returns.get(item.id),
            )
        )
    return OrderView(
        order_id=order.id,
        status=order.status.value,
        ordered_on=order.ordered_at.date(),
        expected_delivery=order.expected_delivery,
        delivered_on=order.delivered_at.date() if order.delivered_at else None,
        total_sar=order.total,
        items=items,
    )


@router.get("/orders")
def my_orders(
    customer_id: CustomerId, services: ServicesDep, response: Response
) -> StoreOrders:
    """Newest first. The customer comes only from the login."""
    response.headers["Cache-Control"] = "no-store"
    newest = (
        select(Order)
        .where(Order.customer_id == customer_id)
        .order_by(Order.ordered_at.desc())
        .limit(MAX_ORDERS)
    )
    with services.sessions() as db:
        orders = [view_order(db, order) for order in db.scalars(newest)]
    return StoreOrders(today=services.today, orders=orders)

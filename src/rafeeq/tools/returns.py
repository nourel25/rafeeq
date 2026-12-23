"""Return eligibility, decided in code from the order data, not by the LLM."""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from rafeeq.db.models import OrderStatus
from rafeeq.tools.orders import ORDER_NOT_FOUND, find_customer_order


def check_return_eligibility(
    session: Session, customer_id: int, order_id: int, today: date
) -> dict:
    order = find_customer_order(session, customer_id, order_id)
    if order is None:
        return dict(ORDER_NOT_FOUND)
    if order.status is not OrderStatus.DELIVERED or order.delivered_at is None:
        return {"order_id": order.id, "eligible": False, "reason": "not_delivered"}

    delivered_on = order.delivered_at.date()
    days_since_delivery = (today - delivered_on).days
    items = []
    for item in order.items:
        window = item.product.return_window_days
        if window == 0:
            reason = "category_not_returnable"
        elif days_since_delivery > window:
            reason = "return_window_passed"
        else:
            reason = "eligible"
        items.append(
            {
                "item_id": item.id,
                "product": item.product.name,
                "category": item.product.category.value,
                "return_window_days": window,
                "last_return_day": (delivered_on + timedelta(days=window)).isoformat(),
                "eligible": reason == "eligible",
                "reason": reason,
            }
        )
    return {
        "order_id": order.id,
        "delivered_on": delivered_on.isoformat(),
        "days_since_delivery": days_since_delivery,
        "items": items,
    }

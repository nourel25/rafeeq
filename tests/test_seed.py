from datetime import timedelta

from sqlalchemy.orm import configure_mappers

from data.seed import (
    ORDER_ABOVE_REFUND_LIMIT,
    ORDER_COUNT,
    ORDER_DEFECTIVE_PRODUCT,
    ORDER_DELAYED_OVER_A_WEEK,
    ORDER_ONE_DAY_PAST_RETURN,
    REFERENCE_DATE,
    build_store,
)
from rafeeq.config import REFUND_APPROVAL_LIMIT
from rafeeq.db.models import OrderStatus, ProductCategory


def fingerprint() -> list[tuple]:
    customers, products, orders = build_store()
    rows = [(c.id, c.name, c.phone, c.city) for c in customers]
    rows += [(p.id, p.name, p.category, p.price) for p in products]
    rows += [
        (
            o.id,
            o.customer.id,
            o.status,
            o.ordered_at,
            o.delivered_at,
            [(i.product.id, i.quantity, i.unit_price) for i in o.items],
        )
        for o in orders
    ]
    return rows


def orders_by_id() -> dict:
    _, _, orders = build_store()
    return {order.id: order for order in orders}


def test_relationships_are_valid() -> None:
    configure_mappers()


def test_same_data_on_every_run() -> None:
    assert fingerprint() == fingerprint()


def test_row_counts() -> None:
    customers, products, orders = build_store()
    assert len(customers) == 200
    assert len(products) == 100
    assert len(orders) == ORDER_COUNT


def test_phones_are_unique() -> None:
    customers, _, _ = build_store()
    assert len({customer.phone for customer in customers}) == len(customers)


def test_consumables_cannot_be_returned() -> None:
    _, products, _ = build_store()
    for product in products:
        if product.category is ProductCategory.CONSUMABLE:
            assert product.return_window_days == 0
        else:
            assert product.return_window_days > 0


def test_order_fields_match_status() -> None:
    _, _, orders = build_store()
    for order in orders:
        assert (order.delivered_at is not None) == (
            order.status is OrderStatus.DELIVERED
        )
        assert order.ordered_at <= REFERENCE_DATE
        assert order.items
        if order.delivered_at:
            assert order.delivered_at <= REFERENCE_DATE
        if order.status is OrderStatus.DELAYED:
            assert order.expected_delivery < REFERENCE_DATE.date()
        if order.status in {OrderStatus.SHIPPED, OrderStatus.PREPARING}:
            assert order.expected_delivery > REFERENCE_DATE.date()


def test_special_order_delayed_over_a_week() -> None:
    order = orders_by_id()[ORDER_DELAYED_OVER_A_WEEK]
    assert order.status is OrderStatus.DELAYED
    assert REFERENCE_DATE.date() - order.expected_delivery > timedelta(days=7)


def test_special_order_defective_product_is_returnable() -> None:
    order = orders_by_id()[ORDER_DEFECTIVE_PRODUCT]
    product = order.items[0].product
    assert product.category is ProductCategory.ELECTRONICS
    age = REFERENCE_DATE - order.delivered_at
    assert age <= timedelta(days=product.return_window_days)
    assert order.total <= REFUND_APPROVAL_LIMIT


def test_special_order_one_day_past_return_window() -> None:
    order = orders_by_id()[ORDER_ONE_DAY_PAST_RETURN]
    window = timedelta(days=order.items[0].product.return_window_days)
    assert REFERENCE_DATE - order.delivered_at == window + timedelta(days=1)


def test_special_order_above_refund_limit() -> None:
    order = orders_by_id()[ORDER_ABOVE_REFUND_LIMIT]
    assert order.total > REFUND_APPROVAL_LIMIT

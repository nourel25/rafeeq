"""Fill the store tables with the same fake data on every run.

Usage:
    uv run --env-file .env python data/seed.py
    uv run --env-file .env python data/seed.py --reset
"""

import argparse
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from rafeeq.auth import add_staff
from rafeeq.db.models import (
    Base,
    Customer,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    ProductCategory,
)

SEED = 42
# Dates count back from this day, so the data does not change as time passes.
REFERENCE_DATE = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)

CUSTOMER_COUNT = 200
ORDER_COUNT = 1000

# Fixed orders that the evals will ask about by id.
ORDER_DELAYED_OVER_A_WEEK = 1
ORDER_DEFECTIVE_PRODUCT = 2
ORDER_ONE_DAY_PAST_RETURN = 3
ORDER_ABOVE_REFUND_LIMIT = 4
SPECIAL_ORDER_COUNT = 4

FIRST_NAMES = [
    "محمد", "أحمد", "خالد", "عبدالله", "سعد", "فهد", "محمود", "مصطفى", "كريم", "عمر",
    "فاطمة", "نورة", "سارة", "ريم", "هند", "منى", "مريم", "ياسمين", "دينا", "ليلى",
]  # fmt: skip
LAST_NAMES = [
    "العتيبي", "القحطاني", "الغامدي", "الشهري", "الدوسري",
    "حسن", "إبراهيم", "السيد", "عبدالرحمن", "فؤاد",
]  # fmt: skip
CITIES = {
    "SA": ["الرياض", "جدة", "الدمام", "مكة", "المدينة"],
    "EG": ["القاهرة", "الإسكندرية", "الجيزة", "المنصورة", "أسيوط"],
}
PHONE_PREFIX = {"SA": "+9665", "EG": "+2010"}

# Each category: (product names, brands or sizes, lowest price, highest price, days).
CATALOG = {
    ProductCategory.ELECTRONICS: (
        [
            "سماعة",
            "شاحن",
            "ماوس",
            "كيبورد",
            "ساعة ذكية",
            "باور بانك",
            "كاميرا",
            "راوتر",
        ],
        ["أساسي", "برو", "ماكس", "لايت", "بلس"],
        80,
        1500,
        14,
    ),
    ProductCategory.CLOTHING: (
        ["قميص", "بنطلون", "فستان", "جاكيت", "حذاء", "عباية", "تيشيرت"],
        ["S", "M", "L", "XL", "XXL"],
        40,
        400,
        30,
    ),
    ProductCategory.CONSUMABLE: (
        ["قهوة", "شاي", "شامبو", "صابون", "عطر"],
        ["صغير", "وسط", "كبير", "عائلي", "هدية"],
        10,
        150,
        0,
    ),
}

# The products of the demo orders, with names that fit their random prices.
DEMO_NAMES = {11: "ماوس ألعاب لاسلكي احترافي", 16: "كيبورد ميكانيكي للألعاب"}

# Status: (share of orders, lowest days ago, highest days ago).
STATUS_PLAN = {
    OrderStatus.DELIVERED: (55, 8, 120),
    OrderStatus.SHIPPED: (15, 1, 4),
    OrderStatus.PREPARING: (10, 0, 2),
    OrderStatus.DELAYED: (10, 12, 25),
    OrderStatus.CANCELLED: (10, 1, 120),
}


def build_customers(rng: random.Random) -> list[Customer]:
    customers = []
    for customer_id in range(1, CUSTOMER_COUNT + 1):
        country = "SA" if customer_id % 2 == 1 else "EG"
        customers.append(
            Customer(
                id=customer_id,
                name=f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
                # The id keeps every phone number unique.
                phone=f"{PHONE_PREFIX[country]}{customer_id:08d}",
                city=rng.choice(CITIES[country]),
                country=country,
            )
        )
    return customers


def build_products(rng: random.Random) -> list[Product]:
    products = []
    for category, plan in CATALOG.items():
        names, variants, low, high, return_days = plan
        for name in names:
            for variant in variants:
                products.append(
                    Product(
                        id=len(products) + 1,
                        name=DEMO_NAMES.get(len(products) + 1, f"{name} {variant}"),
                        category=category,
                        price=Decimal(rng.randint(low, high)).quantize(Decimal("0.01")),
                        return_window_days=return_days,
                    )
                )
    return products


def make_order(
    order_id: int,
    customer: Customer,
    status: OrderStatus,
    days_ago: int,
    items: list[tuple[Product, int]],
    rng: random.Random,
) -> Order:
    ordered_at = REFERENCE_DATE - timedelta(days=days_ago)
    # An order is delayed once this date has passed, and on time before it.
    delivery_days = rng.randint(3, 7) if days_ago > 5 else rng.randint(6, 10)
    delivered_at = None
    if status is OrderStatus.DELIVERED:
        delivered_at = ordered_at + timedelta(days=rng.randint(2, 6))

    has_tracking = status in {
        OrderStatus.SHIPPED,
        OrderStatus.DELAYED,
        OrderStatus.DELIVERED,
    }
    order = Order(
        id=order_id,
        customer=customer,
        status=status,
        ordered_at=ordered_at,
        expected_delivery=(ordered_at + timedelta(days=delivery_days)).date(),
        delivered_at=delivered_at,
        tracking_number=f"RFQ{order_id:08d}" if has_tracking else None,
    )
    for product, quantity in items:
        order.items.append(
            OrderItem(product=product, quantity=quantity, unit_price=product.price)
        )
    return order


def by_price(products: list[Product], category: ProductCategory) -> list[Product]:
    in_category = [product for product in products if product.category is category]
    return sorted(in_category, key=lambda product: product.price)


def build_special_orders(
    customers: list[Customer], products: list[Product], rng: random.Random
) -> list[Order]:
    all_electronics = by_price(products, ProductCategory.ELECTRONICS)
    electronics, expensive = all_electronics[0], all_electronics[-1]
    clothing = by_price(products, ProductCategory.CLOTHING)[0]

    delayed = make_order(
        ORDER_DELAYED_OVER_A_WEEK,
        customers[0],
        OrderStatus.DELAYED,
        20,
        [(electronics, 1)],
        rng,
    )
    delayed.expected_delivery = (REFERENCE_DATE - timedelta(days=10)).date()

    defective = make_order(
        ORDER_DEFECTIVE_PRODUCT,
        customers[1],
        OrderStatus.DELIVERED,
        6,
        [(electronics, 1)],
        rng,
    )
    defective.delivered_at = REFERENCE_DATE - timedelta(days=2)

    # Delivered one day before the return window allows.
    past_return = make_order(
        ORDER_ONE_DAY_PAST_RETURN,
        customers[2],
        OrderStatus.DELIVERED,
        40,
        [(clothing, 1)],
        rng,
    )
    past_return.delivered_at = REFERENCE_DATE - timedelta(
        days=clothing.return_window_days + 1
    )

    above_limit = make_order(
        ORDER_ABOVE_REFUND_LIMIT,
        customers[3],
        OrderStatus.DELIVERED,
        6,
        [(expensive, 1)],
        rng,
    )
    above_limit.delivered_at = REFERENCE_DATE - timedelta(days=2)

    return [delayed, defective, past_return, above_limit]


def build_orders(
    customers: list[Customer], products: list[Product], rng: random.Random
) -> list[Order]:
    orders = build_special_orders(customers, products, rng)
    statuses = list(STATUS_PLAN)
    weights = [STATUS_PLAN[status][0] for status in statuses]

    for order_id in range(SPECIAL_ORDER_COUNT + 1, ORDER_COUNT + 1):
        status = rng.choices(statuses, weights)[0]
        _, low, high = STATUS_PLAN[status]
        chosen = rng.sample(products, rng.randint(1, 3))
        orders.append(
            make_order(
                order_id,
                rng.choice(customers),
                status,
                rng.randint(low, high),
                [(product, rng.randint(1, 2)) for product in chosen],
                rng,
            )
        )
    return orders


def build_store() -> tuple[list[Customer], list[Product], list[Order]]:
    """Build every row in memory, without touching the database."""
    rng = random.Random(SEED)
    customers = build_customers(rng)
    products = build_products(rng)
    orders = build_orders(customers, products, rng)
    return customers, products, orders


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset", action="store_true", help="delete all store data first"
    )
    parser.add_argument(
        "--if-empty", action="store_true", help="do nothing if there is data already"
    )
    args = parser.parse_args()

    engine = create_engine(os.environ["DATABASE_URL"])
    customers, products, orders = build_store()

    with Session(engine) as session:
        existing = session.scalar(select(func.count()).select_from(Customer))
        if existing and args.if_empty:
            print(f"customers has {existing} rows already")
            return 0
        if existing and not args.reset:
            print(f"customers has {existing} rows. Use --reset to replace them.")
            return 1

        table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
        session.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))
        # Saved conversations point at refunds by number, and the numbers restart.
        for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
            if session.scalar(text(f"SELECT to_regclass('{table}')")):
                session.execute(text(f"TRUNCATE {table}"))
        session.add_all(customers + products + orders)
        # The one staff account of the demo, for the approvals page.
        if password := os.environ.get("STAFF_PASSWORD"):
            add_staff(session, "mona", password)
        session.flush()

        # Rows have explicit ids, so point each id sequence past the largest one.
        for table in Base.metadata.sorted_tables:
            session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{table.name}', 'id'), "
                    f"(SELECT max(id) FROM {table.name}))"
                )
            )
        session.commit()

    print(
        f"seeded {len(customers)} customers, {len(products)} products, "
        f"{len(orders)} orders"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

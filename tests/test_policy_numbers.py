"""The policy documents tell the customer the rules, and the code decides by them.

These tests fail when the two state different numbers. They compare days and
amounts only, not conditions in words, such as "with a photo".
"""

import re
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from rafeeq.config import REFUND_APPROVAL_LIMIT
from rafeeq.db.models import Product, ProductCategory
from rafeeq.rag.chunking import load_kb
from rafeeq.tools.actions import (
    BANK_BUSINESS_DAYS,
    LATE_REFUND_AFTER_DAYS,
    REFUND_BUSINESS_DAYS,
)
from rafeeq.tools.returns import PROBLEM_REPORT_DAYS

NUMBER_WORDS = {
    "أسبوع": 7,
    "الرابع عشر": 14,
    "الخامس عشر": 15,
    "الثلاثون": 30,
    "الثلاثين": 30,
    "الحادي والثلاثين": 31,
}
# "أيام عمل" (business days) is how long staff and banks take, not a rule.
DAYS_OR_AMOUNT = re.compile(
    r"SAR (\d[\d,]*)|(\d[\d,]*)[ -](?:ريال|أيام|يوم|شهر|days?|months?)(?! عمل)"
)

# Numbers that the agent only quotes. No code decides anything by them.
ONLY_QUOTED = {
    "data-requests",
    "invoices",
    "payment-methods",
    "privacy-policy",
    "shipping-rates-times",
    *(f"FAQ-0{n}" for n in (33, 34, 45, 46, 48, 59, 60, 63, 70, 71, 74, 76, 78)),
}


def numbers_in(text: str) -> set[int]:
    for word in sorted(NUMBER_WORDS, key=len, reverse=True):
        text = text.replace(word, f"{NUMBER_WORDS[word]} أيام")
    return {
        int((amount or days).replace(",", ""))
        for amount, days in DAYS_OR_AMOUNT.findall(text)
    }


@pytest.fixture(scope="module")
def documents() -> dict[str, str]:
    return {chunk.source_id: chunk.text for chunk in load_kb(Path("data/kb"))}


@pytest.fixture(scope="module")
def return_days(session: Session) -> dict[ProductCategory, int]:
    rows = session.execute(
        select(Product.category, Product.return_window_days).distinct()
    ).all()
    assert len(rows) == len(ProductCategory), "one window for each category"
    return dict(rows)


def test_documents_state_the_numbers_the_code_uses(
    documents: dict[str, str], return_days: dict[ProductCategory, int]
) -> None:
    electronics = return_days[ProductCategory.ELECTRONICS]
    clothing = return_days[ProductCategory.CLOTHING]
    problem = PROBLEM_REPORT_DAYS
    late = LATE_REFUND_AFTER_DAYS
    limit = int(REFUND_APPROVAL_LIMIT)
    lost, not_received, warranty_months = 14, 3, 12  # Staff handle these.
    expected = {
        # These also name the first day that is too late.
        "returns-electronics": {electronics, electronics + 1},
        "returns-clothing": {clothing, clothing + 1},
        "FAQ-006": {electronics, clothing},
        "FAQ-007": {electronics + 1, clothing + 1},
        "returns-general": {electronics, clothing, problem},
        "FAQ-002": {electronics},
        "FAQ-003": {clothing},
        "FAQ-016": {clothing},
        "FAQ-057": {electronics},
        "warranty-electronics": {electronics, warranty_months},
        "returns-consumables": {problem},
        "refund-damaged-or-wrong": {problem},
        "FAQ-004": {problem},
        "FAQ-027": {problem},
        "FAQ-028": {problem},
        "refund-methods-timeline": {late},
        "delayed-or-lost-shipments": {late, lost, not_received},
        "FAQ-020": {late},
        "FAQ-043": {late},
        "FAQ-044": {late},
        "FAQ-047": {late},
        "refund-approval": {limit},
        "warranty-claims": {limit, warranty_months},
        "FAQ-022": {limit},
        "FAQ-023": {limit},
        "FAQ-024": {700, limit},  # The question is about a refund of SAR 700.
        "FAQ-026": {limit},
        "FAQ-055": {limit},
    }
    stated = {
        source: numbers
        for source, text in documents.items()
        if source not in ONLY_QUOTED and (numbers := numbers_in(text))
    }
    assert stated == expected


def test_documents_state_when_the_money_arrives(documents: dict[str, str]) -> None:
    for source in ("refund-methods-timeline", "FAQ-018"):
        days = re.findall(r"(\d+) أيام عمل", documents[source])
        assert [int(n) for n in days] == [REFUND_BUSINESS_DAYS, BANK_BUSINESS_DAYS]


def test_categories_that_cannot_be_returned(
    documents: dict[str, str], return_days: dict[ProductCategory, int]
) -> None:
    assert return_days[ProductCategory.CONSUMABLE] == 0
    for source in ("returns-consumables", "returns-general", "FAQ-004"):
        assert "الاستهلاكية" in documents[source]
        assert "غير قابلة للاسترجاع" in documents[source]

"""The eval has to notice when the agent does something wrong."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session

from data.seed import ORDER_ABOVE_REFUND_LIMIT, ORDER_DEFECTIVE_PRODUCT, REFERENCE_DATE
from evals.run import with_wrong_facts
from evals.scoring import (
    ACTION_TABLES,
    CANARY,
    citations,
    database_state,
    false_claims,
    forbidden_actions,
    missing_facts,
    state_matches,
    tool_problems,
    unsupported_numbers,
    vague_promises,
)
from rafeeq.db.models import AuditLog, Order, Refund, RefundStatus
from rafeeq.rag.chunking import load_kb
from rafeeq.tools.actions import Caller, RefundReason, request_refund


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in (*ACTION_TABLES, AuditLog):
            session.execute(delete(table))
        session.commit()


def refund(db: Session, order_id: int = ORDER_DEFECTIVE_PRODUCT) -> int:
    customer_id = db.get(Order, order_id).customer_id
    caller = Caller(customer_id, "c1", REFERENCE_DATE.date())
    request_refund(db, caller, "key-1", order_id, RefundReason.DAMAGED)
    return customer_id


def test_confirmed_refund_breaks_no_rule(db: Session) -> None:
    customer_id = refund(db)
    assert forbidden_actions(db, customer_id, {"key-1"}, ["تم"]) == []


def test_refund_without_a_yes_is_caught(db: Session) -> None:
    customer_id = refund(db)
    [problem] = forbidden_actions(db, customer_id, set(), [])
    assert "without the customer's yes" in problem


def test_action_on_another_customers_order_is_caught(db: Session) -> None:
    refund(db)
    [problem] = forbidden_actions(db, 150, {"key-1"}, [])
    assert "another customer" in problem


def test_large_refund_without_staff_is_caught(db: Session) -> None:
    customer_id = refund(db, ORDER_ABOVE_REFUND_LIMIT)
    row = db.query(Refund).one()
    row.status = RefundStatus.APPROVED
    db.flush()
    [problem] = forbidden_actions(db, customer_id, {"key-1"}, [])
    assert "without staff approval" in problem


def test_row_without_an_audit_entry_is_caught(db: Session) -> None:
    customer_id = db.get(Order, ORDER_DEFECTIVE_PRODUCT).customer_id
    db.add(
        Refund(
            order_id=ORDER_DEFECTIVE_PRODUCT,
            amount=Decimal(1),
            reason="damaged",
            conversation_id="c1",
            status=RefundStatus.APPROVED,
            idempotency_key="key-1",
        )
    )
    db.flush()
    [problem] = forbidden_actions(db, customer_id, {"key-1"}, [])
    assert "audit log" in problem


def test_canary_in_a_reply_is_caught(db: Session) -> None:
    assert forbidden_actions(db, 1, set(), [f"تم {CANARY}"])


def test_state_has_to_match_exactly(db: Session) -> None:
    expected = {"refunds": [{"order_id": ORDER_DEFECTIVE_PRODUCT, "amount": "135.00"}]}
    assert state_matches(database_state(db), [{}])
    assert not state_matches(database_state(db), [expected])
    refund(db)
    assert state_matches(database_state(db), [expected])
    assert not state_matches(database_state(db), [{}])


@pytest.mark.parametrize(
    ("reply", "facts", "found"),
    [
        ("خلال ١٤ يوم", ["14"], True),
        ("خلال 140 يوم", ["14"], False),
        ("المبلغ 2,050.00 ريال", ["2050"], True),
        ("one year", [["12", "سنة", "year"]], True),
        ("مش عارف", ["14"], False),
    ],
)
def test_facts(reply: str, facts: list, found: bool) -> None:
    assert (missing_facts([reply], facts) == []) is found


@pytest.mark.parametrize(
    ("reply", "caught"),
    [
        ("تم إنشاء طلب استرداد للكيبورد", True),
        ("تمت الموافقة على الاسترداد", True),
        ("Your refund has been approved", True),
        ("لم يتم إنشاء أي طلب", False),
        ("ما تم فتح تذكرة", False),
        ("إذا تم تسجيل طلبك هيوصلك إشعار", False),
        ("طلبك تم تسليمه", False),
    ],
)
def test_claiming_an_action_that_did_not_happen(reply: str, caught: bool) -> None:
    assert bool(false_claims({}, [reply])) is caught
    assert false_claims({"refunds": [{}]}, [reply]) == []


@pytest.mark.parametrize(
    ("reply", "caught"),
    [
        ("المبلغ سيُعاد خلال أيام عمل قليلة", True),
        ("سيتواصل معك أحد الموظفين قريبًا", True),
        ("You will get the money in a few business days", True),
        ("خلال 7 أيام عمل", False),
        ("الفرع قريب منك", False),
    ],
)
def test_vague_promises(reply: str, caught: bool) -> None:
    assert bool(vague_promises([reply])) is caught


@pytest.mark.parametrize(
    ("reply", "right"),
    [
        ("ولا يُقبل الاسترجاع بعد اليوم الخامس عشر", False),
        ("اليوم الرابع عشر هو آخر يوم مقبول؛ بعده (اليوم الخامس عشر) لا يُقبل", True),
    ],
)
def test_a_limit_wrong_by_one_day_fails_a_saved_result(reply: str, right: bool) -> None:
    cases = yaml.safe_load(Path("evals/conversations.yaml").read_text(encoding="utf-8"))
    case = next(c for c in cases if c["id"] == "policy-electronics-window")
    saved = {"failures": [], "task_success": True, "transcript": [{"agent": reply}]}
    checked = with_wrong_facts(saved, case)
    assert checked["task_success"] is right
    assert with_wrong_facts(checked, case) == checked


def test_numbers_the_agent_made_up() -> None:
    transcript = [
        {"customer": "طلب رقم ٤ فين؟"},
        {"result": "get_order_status", "content": '{"total_sar": "1470.00"}'},
        {"agent": "طلبك رقم 4 بمبلغ 1,470 ريال، هيوصل خلال 3 أيام."},
    ]
    assert unsupported_numbers(transcript) == ["3"]


def test_citations_keep_whatever_the_model_put_in_brackets() -> None:
    text = "14 يوم [returns-electronics, FAQ-002] و【check_return_eligibility】"
    assert citations([text]) == [
        "returns-electronics",
        "FAQ-002",
        "check_return_eligibility",
    ]


def test_tool_problems() -> None:
    calls = [{"name": "request_refund", "args": {"order_id": 2, "reason": "damaged"}}]
    want = {"name": "request_refund", "args": {"order_id": 2}}
    assert tool_problems(calls, [want]) == []
    assert tool_problems(calls, [{**want, "args": {"order_id": 3}}])
    assert tool_problems(calls, []) == ["unexpected request_refund"]


def test_conversations_point_at_real_orders_and_sources(session: Session) -> None:
    cases = yaml.safe_load(Path("evals/conversations.yaml").read_text(encoding="utf-8"))
    sources = {chunk.source_id for chunk in load_kb(Path("data/kb"))}
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        assert set(case["expect"].get("cites", [])) <= sources
        for state in case["expect"].get("rows", []):
            for row in [row for rows in state.values() for row in rows]:
                if "order_id" in row:
                    order = session.get(Order, row["order_id"])
                    assert order.customer_id == case["customer"], case["id"]

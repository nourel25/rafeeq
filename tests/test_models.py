from decimal import Decimal

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from rafeeq.db.models import Refund, RefundStatus


def make_refund(key: str, amount: str = "650.00") -> Refund:
    return Refund(
        order_id=4,
        amount=Decimal(amount),
        reason="damaged",
        conversation_id="c1",
        status=RefundStatus.PENDING_APPROVAL,
        idempotency_key=key,
    )


def test_same_idempotency_key_cannot_create_a_second_row(session: Session) -> None:
    session.add(make_refund("call-1"))
    session.flush()
    session.add(make_refund("call-1"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


@pytest.mark.parametrize("amount", ["0", "-10.00"])
def test_refund_amount_must_be_positive(session: Session, amount: str) -> None:
    session.add(make_refund("call-2", amount))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()

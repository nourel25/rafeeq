"""Staff endpoints: list the refunds waiting for a decision, and decide."""

import logging
import secrets
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from langgraph.types import Command
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from rafeeq.api.chat import ServicesDep, graph_config, pause_of
from rafeeq.api.services import Services
from rafeeq.config import staff_api_key
from rafeeq.db.models import Refund, RefundStatus
from rafeeq.tools.actions import decide_refund

logger = logging.getLogger(__name__)


def require_staff(x_staff_key: Annotated[str, Header()] = "") -> None:
    """Without a configured key nobody gets in, so customers can never approve
    their own refunds by default."""
    expected = staff_api_key()
    if expected is None or not secrets.compare_digest(
        x_staff_key.encode(), expected.encode()
    ):
        raise HTTPException(401, "invalid staff key")


router = APIRouter(prefix="/approvals", dependencies=[Depends(require_staff)])


class PendingRefund(BaseModel):
    refund_id: int
    order_id: int
    customer_id: int
    customer_name: str
    products: list[str]
    amount_sar: Decimal
    reason: str
    created_at: datetime


class Decision(BaseModel):
    approved: bool
    staff: str = Field(min_length=1, max_length=40)
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def rejection_has_a_reason(self) -> "Decision":
        # The refund policy promises the customer a reason.
        if not self.approved and not (self.note and self.note.strip()):
            raise ValueError("a rejection needs a note")
        return self


class DecisionResult(BaseModel):
    refund_id: int
    status: RefundStatus
    conversation_resumed: bool


@router.get("")
def pending(services: ServicesDep) -> list[PendingRefund]:
    with services.sessions() as db:
        refunds = db.scalars(
            select(Refund)
            .where(Refund.status == RefundStatus.PENDING_APPROVAL)
            .order_by(Refund.created_at, Refund.id)
        )
        return [
            PendingRefund(
                refund_id=refund.id,
                order_id=refund.order_id,
                customer_id=refund.order.customer_id,
                customer_name=refund.order.customer.name,
                products=[
                    item.product.name
                    for item in refund.order.items
                    if refund.order_item_id in {None, item.id}
                ],
                amount_sar=refund.amount,
                reason=refund.reason,
                created_at=refund.created_at,
            )
            for refund in refunds
        ]


@router.post("/{refund_id}")
def decide(refund_id: int, decision: Decision, services: ServicesDep) -> DecisionResult:
    with services.sessions() as db:
        refund = decide_refund(
            db, refund_id, decision.approved, decision.staff, decision.note
        )
        if refund is None:
            raise HTTPException(409, "this refund is not waiting for a decision")
        status = refund.status
        customer_id, conversation_id = refund.order.customer_id, refund.conversation_id
    # The decision is saved. If the LLM is down now, the customer's next message
    # resumes the conversation instead.
    try:
        resumed = resume_conversation(services, customer_id, conversation_id, refund_id)
    except Exception:
        logger.exception("could not resume the conversation of refund %s", refund_id)
        resumed = False
    return DecisionResult(
        refund_id=refund_id, status=status, conversation_resumed=resumed
    )


def resume_conversation(
    services: Services, customer_id: int, conversation_id: str, refund_id: int
) -> bool:
    config = graph_config(customer_id, conversation_id)
    pause = pause_of(services.graph.get_state(config))
    if pause is None or pause.get("refund_id") != refund_id:
        return False
    with services.sessions() as db:
        context = services.context(db, customer_id, conversation_id)
        services.graph.invoke(
            Command(resume={"decided": True}), config, context=context
        )
    return True

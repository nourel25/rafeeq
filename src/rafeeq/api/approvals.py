"""Staff endpoints: list the refunds waiting for a decision, and decide."""

import logging
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from langchain_core.messages import AIMessage
from langgraph.types import Command
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from rafeeq.api.chat import graph_config, pause_of
from rafeeq.api.login import ServicesDep, StaffName, current_staff
from rafeeq.api.services import Services
from rafeeq.api.tracing import traced
from rafeeq.db.models import (
    CaseStatus,
    Customer,
    Escalation,
    Refund,
    RefundStatus,
    Ticket,
)
from rafeeq.tools.actions import decide_refund, describe_refund

logger = logging.getLogger(__name__)

# For when the LLM cannot write the reply itself.
APPROVED_REPLY = "تمت الموافقة على الاسترداد رقم {refund_id} بمبلغ {amount} ريال."
REJECTED_REPLY = "تم رفض طلب الاسترداد رقم {refund_id}. السبب: {note}"

# Every endpoint here needs a staff login, also the ones that do not use the name.
router = APIRouter(prefix="/approvals", dependencies=[Depends(current_staff)])


class PendingRefund(BaseModel):
    refund_id: int
    order_id: int
    customer_id: int
    customer_name: str
    products: list[str]
    amount_sar: Decimal
    reason: str
    earlier_rejection: str | None  # The staff note on the last one, if any.
    created_at: datetime


class OpenCase(BaseModel):
    """A ticket or an escalation. Staff can read them here, but not close them yet."""

    kind: Literal["ticket", "escalation"]
    case_id: int
    customer_id: int
    customer_name: str
    customer_phone: str
    order_id: int | None
    text: str
    created_at: datetime


class Decision(BaseModel):
    approved: bool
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


def last_rejection(db: Session, order_id: int) -> str | None:
    return db.scalar(
        select(Refund.decision_note)
        .where(Refund.order_id == order_id, Refund.status == RefundStatus.REJECTED)
        .order_by(Refund.id.desc())
        .limit(1)
    )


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
                products=describe_refund(refund)["products"],
                amount_sar=refund.amount,
                reason=refund.reason,
                earlier_rejection=last_rejection(db, refund.order_id),
                created_at=refund.created_at,
            )
            for refund in refunds
        ]


@router.get("/cases")
def open_cases(services: ServicesDep) -> list[OpenCase]:
    """Oldest first."""
    cases = []
    with services.sessions() as db:
        for kind, model in (("ticket", Ticket), ("escalation", Escalation)):
            rows = db.execute(
                select(model, Customer.name, Customer.phone)
                .join(Customer, Customer.id == model.customer_id)
                .where(model.status == CaseStatus.OPEN)
            )
            for row, name, phone in rows:
                is_ticket = kind == "ticket"
                cases.append(
                    OpenCase(
                        kind=kind,
                        case_id=row.id,
                        customer_id=row.customer_id,
                        customer_name=name,
                        customer_phone=phone,
                        order_id=row.order_id if is_ticket else None,
                        text=row.description if is_ticket else row.summary,
                        created_at=row.created_at,
                    )
                )
    return sorted(cases, key=lambda case: case.created_at)


@router.post("/{refund_id}")
def decide(
    refund_id: int, decision: Decision, staff: StaffName, services: ServicesDep
) -> DecisionResult:
    with services.sessions() as db:
        refund = decide_refund(db, refund_id, decision.approved, staff, decision.note)
        if refund is None:
            raise HTTPException(409, "this refund is not waiting for a decision")
        status = refund.status
        customer_id, conversation_id = refund.order.customer_id, refund.conversation_id
        template = APPROVED_REPLY if decision.approved else REJECTED_REPLY
        reply = template.format(
            refund_id=refund.id, amount=refund.amount, note=refund.decision_note
        )
    # The decision is saved, so an LLM that is down must not leave the customer
    # waiting for it.
    try:
        resumed = resume_conversation(services, customer_id, conversation_id, refund_id)
    except Exception:
        logger.exception("could not resume the conversation of refund %s", refund_id)
        resumed = reply_without_llm(services, customer_id, conversation_id, reply)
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
            Command(resume={"decided": True}),
            traced(config, customer_id, conversation_id),
            context=context,
        )
    return True


def reply_without_llm(
    services: Services, customer_id: int, conversation_id: str, reply: str
) -> bool:
    """End the turn with a fixed reply, if only the LLM's reply is missing. Otherwise
    the customer's next message resumes the conversation."""
    config = graph_config(customer_id, conversation_id)
    if services.graph.get_state(config).next != ("agent",):
        return False
    message = {"messages": [AIMessage(reply)]}
    services.graph.update_state(config, message, as_node="agent")
    return True

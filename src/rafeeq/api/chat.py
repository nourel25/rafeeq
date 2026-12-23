"""POST /chat: run the agent and stream its reply as Server-Sent Events.

A turn ends in one of three ways, given by `status` in the `done` event:
`completed`, `awaiting_confirmation` (the customer has to say yes or no) or
`awaiting_approval` (a staff member has to decide on a refund).
"""

import logging
from collections.abc import Iterator
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, StateSnapshot
from pydantic import BaseModel, Field, field_validator, model_validator

from rafeeq.agent.citations import CitationStream, retrieved_sources
from rafeeq.agent.confirmation import read_confirmation
from rafeeq.agent.context import Context, thread_id
from rafeeq.agent.guardrails import mask_card_numbers
from rafeeq.api.labels import confirmation_lines
from rafeeq.api.login import CustomerId, ServicesDep
from rafeeq.api.services import Services
from rafeeq.api.tracing import traced
from rafeeq.db.models import Refund, RefundStatus

logger = logging.getLogger(__name__)
router = APIRouter()

WAITING_FOR_STAFF = (
    "طلب الاسترداد رقم {refund_id} بمبلغ {amount} ريال عند موظف للمراجعة، "
    "وهنكمّل هنا أول ما يرد، والقرار هيظهر كمان على كارت الطلب. لو محتاج حاجة تانية، ابدأ محادثة جديدة."
)
STALE_CONFIRMATION = "الطلب ده مش مستني تأكيد دلوقتي."

# in_progress shows up only in GET: the agent is still working on its reply.
Status = Literal[
    "completed", "awaiting_confirmation", "awaiting_approval", "in_progress"
]
ConversationId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


class Confirmation(BaseModel):
    # Ties the click to the action on screen, so an old button cannot confirm a
    # newer action.
    action_id: str
    approved: bool


class ChatRequest(BaseModel):
    message: str | None = Field(default=None, min_length=1, max_length=2000)
    confirmation: Confirmation | None = None
    conversation_id: ConversationId | None = None

    @field_validator("message")
    @classmethod
    def without_card_numbers(cls, message: str | None) -> str | None:
        """Before anything else sees the message, so no card number is ever saved."""
        return mask_card_numbers(message) if message else message

    @model_validator(mode="after")
    def one_input(self) -> "ChatRequest":
        if (self.message is None) == (self.confirmation is None):
            raise ValueError("send either a message or a confirmation")
        return self


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class ConversationView(BaseModel):
    conversation_id: str
    status: Status
    messages: list[Turn]
    confirmation: dict | None = None
    notice: str | None = None


def graph_config(customer_id: int, conversation_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": thread_id(customer_id, conversation_id)}}


def pause_of(state: StateSnapshot) -> dict | None:
    return state.interrupts[0].value if state.interrupts else None


def confirmation_card(pause: dict) -> dict:
    return {**pause, "lines": confirmation_lines(pause)}


def status_of(state: StateSnapshot) -> Status:
    pause = pause_of(state)
    if pause is None:
        return "in_progress" if state.next else "completed"
    if pause["type"] == "confirmation":
        return "awaiting_confirmation"
    return "awaiting_approval"


def waiting_notice(context: Context, pause: dict) -> str:
    refund = context.db.get(Refund, pause["refund_id"])
    return WAITING_FOR_STAFF.format(refund_id=refund.id, amount=refund.amount)


def is_undecided(context: Context, pause: dict) -> bool:
    refund = context.db.get(Refund, pause["refund_id"], populate_existing=True)
    return refund.status is RefundStatus.PENDING_APPROVAL


def answer_to(pause: dict, request: ChatRequest) -> dict | None:
    """What to resume the paused graph with, or None for a stale button."""
    if request.confirmation:
        same_action = pause.get("action_id") == request.confirmation.action_id
        if pause["type"] != "confirmation" or not same_action:
            return None
        return {"approved": request.confirmation.approved}
    if pause["type"] == "confirmation":
        decision = read_confirmation(request.message)
        if decision is not None:
            return {"approved": decision}
    return {"decided": True, "text": request.message}


def token(text: str) -> ServerSentEvent:
    return ServerSentEvent(event="token", data={"text": text})


def agent_events(
    services: Services,
    config: RunnableConfig,
    context: Context,
    graph_input,
    history: list,
) -> Iterator[ServerSentEvent]:
    citations = CitationStream(retrieved_sources(history))
    for chunk, metadata in services.graph.stream(
        graph_input, config=config, context=context, stream_mode="messages"
    ):
        if isinstance(chunk, ToolMessage):
            citations.allowed |= retrieved_sources([chunk])
        if metadata.get("langgraph_node") != "agent":
            continue
        # A streamed chunk has tool_call_chunks, a whole message has tool_calls.
        calls = getattr(chunk, "tool_call_chunks", None) or chunk.tool_calls
        for call in calls:
            if call.get("name"):
                yield ServerSentEvent(event="tool", data={"name": call["name"]})
        if text := citations.feed(chunk.text):
            yield token(text)
    if text := citations.finish():
        yield token(text)


def chat_events(
    request: ChatRequest, customer_id: int, conversation_id: str, services: Services
) -> Iterator[ServerSentEvent]:
    config = graph_config(customer_id, conversation_id)
    streamed = False
    with services.sessions() as db:
        context = services.context(db, customer_id, conversation_id)
        before = services.graph.get_state(config)
        pause = pause_of(before)

        if pause is None and request.message:
            graph_input = {"messages": [HumanMessage(request.message)]}
        elif pause and (answer := answer_to(pause, request)):
            graph_input = Command(resume=answer)
            if pause["type"] == "staff_approval" and is_undecided(context, pause):
                graph_input = None
        else:
            yield ServerSentEvent(event="error", data={"message": STALE_CONFIRMATION})
            return

        if graph_input is not None:
            history = before.values.get("messages", [])
            run_config = traced(config, customer_id, conversation_id)
            events = agent_events(services, run_config, context, graph_input, history)
            for event in events:
                streamed = streamed or event.event == "token"
                yield event

        state = services.graph.get_state(config)
        pause, status = pause_of(state), status_of(state)
        last = state.values["messages"][-1]
        reply = last.text if isinstance(last, AIMessage) else ""
        if status == "awaiting_approval":
            reply = waiting_notice(context, pause)
            streamed = False
    if reply and not streamed:
        # The router's refusal, the give-up reply and the waiting notice do not
        # come from a stream.
        yield token(reply)
    if status == "awaiting_confirmation":
        yield ServerSentEvent(event="confirmation", data=confirmation_card(pause))
    yield ServerSentEvent(
        event="done",
        data={"conversation_id": conversation_id, "reply": reply, "status": status},
    )


@router.post("/chat", response_class=EventSourceResponse)
def chat(
    request: ChatRequest, customer_id: CustomerId, services: ServicesDep
) -> Iterator[ServerSentEvent]:
    conversation_id = request.conversation_id or uuid4().hex
    try:
        yield from chat_events(request, customer_id, conversation_id, services)
    except Exception:
        logger.exception("chat failed for conversation %s", conversation_id)
        yield ServerSentEvent(event="error", data={"message": "something went wrong"})


@router.get("/chat/{conversation_id}")
def conversation(
    conversation_id: ConversationId, customer_id: CustomerId, services: ServicesDep
) -> ConversationView:
    """The conversation so far. The UI uses it to pick up a staff decision."""
    state = services.graph.get_state(graph_config(customer_id, conversation_id))
    pause, status = pause_of(state), status_of(state)
    turns = [
        Turn(role="user" if isinstance(m, HumanMessage) else "assistant", text=m.text)
        for m in state.values.get("messages", [])
        if isinstance(m, HumanMessage | AIMessage) and m.text
    ]
    notice = None
    if status == "awaiting_approval":
        with services.sessions() as db:
            context = services.context(db, customer_id, conversation_id)
            notice = waiting_notice(context, pause)
    return ConversationView(
        conversation_id=conversation_id,
        status=status,
        messages=turns,
        confirmation=confirmation_card(pause)
        if status == "awaiting_confirmation"
        else None,
        notice=notice,
    )

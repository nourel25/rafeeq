"""What the agent did behind each reply, for the demo's side panel.

It is read from the saved conversation, so showing it changes nothing in how the
agent runs. A real customer would not see it, so it is only for the demo.
"""

import json

from fastapi import APIRouter, HTTPException
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel
from sqlalchemy.orm import Session

from rafeeq.agent.citations import retrieved_sources
from rafeeq.api.chat import ConversationId, graph_config, pause_of
from rafeeq.api.login import CustomerId, ServicesDep
from rafeeq.api.step_lines import Step, Turn, turn_lines
from rafeeq.config import demo_mode
from rafeeq.db.models import Refund
from rafeeq.tools.actions import describe_refund

router = APIRouter()


class TurnSteps(BaseModel):
    message: str
    lines: list[str]


def read_turns(messages: list, pause: dict, db: Session) -> list[Turn]:
    """One entry per customer message. `pause` is what the graph waits for, if it does."""
    results = {
        m.tool_call_id: json.loads(m.text)
        for m in messages
        if isinstance(m, ToolMessage)
    }
    sources = retrieved_sources(messages)
    turns: list[Turn] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            turns.append(Turn(message.text))
        elif isinstance(message, AIMessage):
            turn = turns[-1]
            turn.model = message.response_metadata.get("model_name") or turn.model
            turn.cited += sorted(s for s in sources if s in message.text)
            turn.removed_citations += len(
                message.additional_kwargs.get("removed_citations", [])
            )
            for call in message.tool_calls:
                step = Step(call["name"], call["args"], results.get(call["id"]))
                if step.result is None and pause:
                    _add_pause(step, pause, db)
                    pause = {}  # Only the first open call waits.
                _add_staff(step, db)
                turn.steps.append(step)
    return turns


def _add_pause(step: Step, pause: dict, db: Session) -> None:
    if pause["type"] == "confirmation":
        step.waits_for, step.result = "customer", pause
    else:
        refund = db.get(Refund, pause["refund_id"])
        step.waits_for, step.result = "staff", describe_refund(refund)


def _add_staff(step: Step, db: Session) -> None:
    result = step.result or {}
    if "refund_id" in result and "amount_sar" in result:
        step.decided_by = db.get(Refund, result["refund_id"]).decided_by


@router.get("/chat/{conversation_id}/steps")
def conversation_steps(
    conversation_id: ConversationId, customer_id: CustomerId, services: ServicesDep
) -> list[TurnSteps]:
    if not demo_mode():
        raise HTTPException(404)
    state = services.graph.get_state(graph_config(customer_id, conversation_id))
    with services.sessions() as db:
        turns = read_turns(state.values.get("messages", []), pause_of(state) or {}, db)
    return [TurnSteps(message=turn.message, lines=turn_lines(turn)) for turn in turns]

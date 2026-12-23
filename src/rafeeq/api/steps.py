"""What the agent did behind each reply, for the demo's side panel.

It is read from the saved conversation, so showing it changes nothing in how the
agent runs. The panel shows raw tool results, so it is only for the demo.
"""

import json

from fastapi import APIRouter, HTTPException
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from pydantic import BaseModel

from rafeeq.agent.citations import retrieved_sources
from rafeeq.api.chat import ConversationId, graph_config, pause_of
from rafeeq.api.login import CustomerId, ServicesDep
from rafeeq.config import demo_mode
from rafeeq.db.models import Refund
from rafeeq.tools.actions import describe_refund

router = APIRouter()


class Step(BaseModel):
    tool: str
    args: dict
    # For a call that waits for the customer or for staff, what they have to decide.
    result: dict | None = None
    waits_for: str | None = None
    decided_by: str | None = None  # The staff member, for a refund above the limit.


class TurnSteps(BaseModel):
    message: str
    steps: list[Step] = []
    model: str | None = None  # Empty when the reply did not come from the agent's LLM.
    cited: list[str] = []
    removed_citations: list[str] = []


def steps_by_turn(messages: list, waits_for: str | None, waiting: dict) -> list:
    """One entry per customer message. `waiting` belongs to the first open call."""
    results = {
        m.tool_call_id: json.loads(m.text)
        for m in messages
        if isinstance(m, ToolMessage)
    }
    sources = retrieved_sources(messages)
    turns: list[TurnSteps] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            turns.append(TurnSteps(message=message.text))
        elif isinstance(message, AIMessage):
            turn = turns[-1]
            turn.model = message.response_metadata.get("model_name") or turn.model
            turn.cited += sorted(s for s in sources if s in message.text)
            turn.removed_citations += message.additional_kwargs.get(
                "removed_citations", []
            )
            for call in message.tool_calls:
                step = Step(tool=call["name"], args=call["args"])
                step.result = results.get(call["id"])
                if step.result is None and waits_for:
                    step.result, step.waits_for = waiting, waits_for
                    waits_for = None
                turn.steps.append(step)
    return turns


@router.get("/chat/{conversation_id}/steps")
def conversation_steps(
    conversation_id: ConversationId, customer_id: CustomerId, services: ServicesDep
) -> list[TurnSteps]:
    if not demo_mode():
        raise HTTPException(404)
    state = services.graph.get_state(graph_config(customer_id, conversation_id))
    pause = pause_of(state) or {}
    waits_for, waiting = None, {}
    with services.sessions() as db:
        if pause.get("type") == "confirmation":
            waits_for, waiting = "customer", pause
        elif pause:
            refund = db.get(Refund, pause["refund_id"])
            waits_for, waiting = "staff", describe_refund(refund)
        turns = steps_by_turn(state.values.get("messages", []), waits_for, waiting)
        for step in (step for turn in turns for step in turn.steps):
            result = step.result or {}
            if "refund_id" in result and "amount_sar" in result:
                step.decided_by = db.get(Refund, result["refund_id"]).decided_by
    return turns

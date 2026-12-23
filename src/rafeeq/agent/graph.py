r"""The agent graph.

    route -> agent -> tools ---------------------> agent -> ... -> reply
                  \-> confirm -> tools -> staff_approval -/

A router first checks that the message is for the store. Then the LLM asks for
tools, they run one at a time, and the LLM answers. A message that tries to change
the agent's rules gets a fixed reply. Two nodes pause the graph
with an interrupt: `confirm` waits for the customer before a return, refund or
ticket, and `staff_approval` waits for a staff member on a large refund.

A node starts again from its first line when it resumes. So each pause has a node
of its own that writes nothing before it, and each tool call is its own step.
"""

import json
import logging

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt

from rafeeq.agent.citations import clean_citations, retrieved_sources
from rafeeq.agent.context import Context
from rafeeq.agent.guardrails import TAKEOVER_REPLY, is_takeover_attempt
from rafeeq.agent.prompts import ROUTER_PROMPT, SYSTEM_PROMPT
from rafeeq.agent.router import OUT_OF_SCOPE_REPLY, recent_conversation
from rafeeq.agent.tools import NEEDS_CONFIRMATION, propose_action, run_tool
from rafeeq.db.models import Refund, RefundStatus
from rafeeq.tools.actions import describe_refund

logger = logging.getLogger(__name__)

# A return plus its refund takes four: policy, eligibility, return, refund.
MAX_TOOL_ROUNDS = 6
GIVE_UP_REPLY = (
    "عذرًا، لم أتمكن من الوصول إلى إجابة الآن. "
    "هل يمكنك توضيح سؤالك، أو أحوّلك إلى موظف خدمة العملاء؟"
)


class State(MessagesState):
    confirmed_call: str | None  # The one tool call the customer said yes to.
    pending_refund: int | None  # The refund staff have to decide on.


def tool_rounds_this_turn(messages: list) -> int:
    rounds = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, AIMessage) and message.tool_calls:
            rounds += 1
    return rounds


def open_calls(messages: list) -> list[dict]:
    """The tool calls of the last LLM message that have no result yet."""
    answered = set()
    for message in reversed(messages):
        if isinstance(message, ToolMessage):
            answered.add(message.tool_call_id)
        elif isinstance(message, AIMessage):
            return [c for c in message.tool_calls if c["id"] not in answered]
        else:
            break
    return []


def tool_message(call: dict, result: dict) -> ToolMessage:
    return ToolMessage(
        content=json.dumps(result, ensure_ascii=False),
        tool_call_id=call["id"],
        name=call["name"],
    )


def build_graph(
    model: Runnable,
    router: Runnable,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """`model` is a chat model with the tools bound. `router` returns a `Route`.

    With a checkpointer, the graph keeps each conversation's messages between
    calls, keyed by the `thread_id` in the config. Interrupts need one.
    """

    def route(state: State) -> dict:
        if is_takeover_attempt(state["messages"][-1].text):
            return {}  # The agent node answers it.
        prompt = [SystemMessage(ROUTER_PROMPT), *recent_conversation(state["messages"])]
        decision = router.invoke(prompt)
        if decision.takeover:
            logger.warning("the router stopped a takeover attempt")
            return {"messages": [AIMessage(content=TAKEOVER_REPLY)]}
        if decision.in_scope:
            return {}
        return {"messages": [AIMessage(content=decision.reply or OUT_OF_SCOPE_REPLY)]}

    def after_route(state: State) -> str:
        return END if isinstance(state["messages"][-1], AIMessage) else "agent"

    def agent(state: State, runtime: Runtime[Context]) -> dict:
        if tool_rounds_this_turn(state["messages"]) >= MAX_TOOL_ROUNDS:
            return {"messages": [AIMessage(content=GIVE_UP_REPLY)]}
        # Checked here and not only in `route`, because text typed while the graph
        # waits for a yes or for staff comes straight to this node.
        last = state["messages"][-1]
        if isinstance(last, HumanMessage) and is_takeover_attempt(last.text):
            logger.warning("stopped a takeover attempt")
            return {"messages": [AIMessage(content=TAKEOVER_REPLY)]}
        system = SystemMessage(SYSTEM_PROMPT.format(today=runtime.context.today))
        reply = model.invoke([system, *state["messages"]])
        if not reply.tool_calls and not reply.text.strip():
            reply = AIMessage(content=GIVE_UP_REPLY)
        text, removed = clean_citations(
            reply.text, retrieved_sources(state["messages"])
        )
        if removed:
            logger.warning("removed made-up citations: %s", removed)
            # Kept on the message, so the eval can count them.
            extra = {**reply.additional_kwargs, "removed_citations": removed}
            reply = reply.model_copy(
                update={"content": text, "additional_kwargs": extra}
            )
        return {"messages": [reply]}

    def confirm(state: State, runtime: Runtime[Context]) -> dict:
        """Ask the customer. Resumes with {"approved": bool} or {"text": str}."""
        calls = open_calls(state["messages"])
        call = calls[0]
        try:
            proposal = propose_action(call, runtime.context)
        except Exception:
            # As in `tools`: the call needs an answer, or every later turn breaks.
            logger.exception("could not check %s", call["name"])
            runtime.context.db.rollback()
            proposal = {"error": "temporarily_unavailable"}
        if "error" in proposal:
            return {"messages": [tool_message(call, proposal)]}

        answer = interrupt(
            {"type": "confirmation", "action_id": call["id"], **proposal}
        )
        if answer.get("approved") is True:
            return {"confirmed_call": call["id"]}
        # Anything but a yes also drops the calls that were waiting behind it.
        text = answer.get("text")
        # Spelled out, because with a bare status the LLM once told the customer
        # that the refund had been created.
        outcome = {
            "status": "not_confirmed" if text else "declined_by_customer",
            "created": False,
            "note": "Nothing was created or requested. Do not say that it was.",
        }
        messages = [tool_message(c, outcome) for c in calls]
        if text:
            messages.append(HumanMessage(text))
        return {"messages": messages}

    def tools(state: State, runtime: Runtime[Context]) -> dict:
        call = open_calls(state["messages"])[0]
        confirmed = state.get("confirmed_call") == call["id"]
        try:
            result = run_tool(call, runtime.context, confirmed=confirmed)
        except Exception:
            # An unanswered tool call would break every later turn, so the LLM
            # gets an error to explain. Writes are safe to repeat.
            logger.exception("tool %s failed", call["name"])
            runtime.context.db.rollback()
            result = {"error": "temporarily_unavailable"}
        if "error" not in result and (
            result.get("status") == RefundStatus.PENDING_APPROVAL
        ):
            return {"confirmed_call": None, "pending_refund": result["refund_id"]}
        return {"confirmed_call": None, "messages": [tool_message(call, result)]}

    def staff_approval(state: State, runtime: Runtime[Context]) -> dict:
        """Wait for staff. The decision is read from the database, so resuming
        the graph is never enough to approve a refund.

        Resumes with {"decided": True}, plus "text" if the customer wrote
        something. An empty dict would not resume: LangGraph reads it as a map of
        interrupt ids.
        """
        call = open_calls(state["messages"])[0]
        answer = interrupt(
            {"type": "staff_approval", "refund_id": state["pending_refund"]}
        )
        refund = runtime.context.db.get(
            Refund, state["pending_refund"], populate_existing=True
        )
        if refund.status is RefundStatus.PENDING_APPROVAL:
            return {}
        messages = [tool_message(call, describe_refund(refund))]
        if text := answer.get("text"):
            messages += [
                tool_message(c, {"status": "not_run"})
                for c in open_calls([*state["messages"], *messages])
            ]
            messages.append(HumanMessage(text))
        return {"pending_refund": None, "messages": messages}

    def next_step(state: State) -> str:
        if state.get("pending_refund"):
            return "staff_approval"
        calls = open_calls(state["messages"])
        if calls:
            waiting = calls[0]["name"] in NEEDS_CONFIRMATION
            confirmed = state.get("confirmed_call") == calls[0]["id"]
            return "confirm" if waiting and not confirmed else "tools"
        last = state["messages"][-1]
        return END if isinstance(last, AIMessage) else "agent"

    steps = ["agent", "confirm", "tools", "staff_approval"]
    graph = StateGraph(State, context_schema=Context)
    graph.add_node("route", route)
    graph.add_node("agent", agent)
    graph.add_node("confirm", confirm)
    graph.add_node("tools", tools)
    graph.add_node("staff_approval", staff_approval)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", after_route, ["agent", END])
    for step in steps:
        graph.add_conditional_edges(step, next_step, [*steps, END])
    return graph.compile(checkpointer=checkpointer)

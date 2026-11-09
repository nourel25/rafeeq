"""The agent graph.

A router first checks that the message is for the store. Then the LLM asks for
tools, the tools run, and the LLM answers.
"""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from rafeeq.agent.context import Context
from rafeeq.agent.prompts import ROUTER_PROMPT, SYSTEM_PROMPT
from rafeeq.agent.router import OUT_OF_SCOPE_REPLY, recent_conversation
from rafeeq.agent.tools import run_tool

MAX_TOOL_ROUNDS = 4
GIVE_UP_REPLY = (
    "عذرًا، لم أتمكن من الوصول إلى إجابة الآن. "
    "هل يمكنك توضيح سؤالك، أو أحوّلك إلى موظف خدمة العملاء؟"
)


def tool_rounds_this_turn(messages: list) -> int:
    rounds = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        if isinstance(message, AIMessage) and message.tool_calls:
            rounds += 1
    return rounds


def build_graph(
    model: Runnable,
    router: Runnable,
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """`model` is a chat model with the tools bound. `router` returns a `Route`.

    With a checkpointer, the graph keeps each conversation's messages between
    calls, keyed by the `thread_id` in the config.
    """

    def route(state: MessagesState) -> dict:
        prompt = [SystemMessage(ROUTER_PROMPT), *recent_conversation(state["messages"])]
        decision = router.invoke(prompt)
        if decision.in_scope:
            return {}
        return {"messages": [AIMessage(content=decision.reply or OUT_OF_SCOPE_REPLY)]}

    def after_route(state: MessagesState) -> str:
        return END if isinstance(state["messages"][-1], AIMessage) else "agent"

    def agent(state: MessagesState, runtime: Runtime[Context]) -> dict:
        if tool_rounds_this_turn(state["messages"]) >= MAX_TOOL_ROUNDS:
            return {"messages": [AIMessage(content=GIVE_UP_REPLY)]}
        system = SystemMessage(SYSTEM_PROMPT.format(today=runtime.context.today))
        return {"messages": [model.invoke([system, *state["messages"]])]}

    def tools(state: MessagesState, runtime: Runtime[Context]) -> dict:
        calls = state["messages"][-1].tool_calls
        return {
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        run_tool(call["name"], call["args"], runtime.context),
                        ensure_ascii=False,
                    ),
                    tool_call_id=call["id"],
                    name=call["name"],
                )
                for call in calls
            ]
        }

    def after_agent(state: MessagesState) -> str:
        return "tools" if state["messages"][-1].tool_calls else END

    graph = StateGraph(MessagesState, context_schema=Context)
    graph.add_node("route", route)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_edge(START, "route")
    graph.add_conditional_edges("route", after_route, ["agent", END])
    graph.add_conditional_edges("agent", after_agent, ["tools", END])
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)

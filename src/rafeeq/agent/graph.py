"""The agent graph: the LLM asks for tools, the tools run, and the LLM answers."""

import json

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime

from rafeeq.agent.context import Context
from rafeeq.agent.prompts import SYSTEM_PROMPT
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


def build_graph(model: Runnable) -> CompiledStateGraph:
    """`model` is a chat model that already has the tools bound."""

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
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", after_agent, ["tools", END])
    graph.add_edge("tools", "agent")
    return graph.compile()

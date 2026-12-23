import itertools
import json

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from sqlalchemy.orm import Session

from data.seed import ORDER_DELAYED_OVER_A_WEEK, REFERENCE_DATE
from rafeeq.agent.context import Context
from rafeeq.agent.graph import GIVE_UP_REPLY, MAX_TOOL_ROUNDS, build_graph
from rafeeq.agent.guardrails import TAKEOVER_REPLY
from rafeeq.agent.router import OUT_OF_SCOPE_REPLY, Route
from rafeeq.db.models import Order
from rafeeq.tools.orders import ORDER_NOT_FOUND


def no_search(query: str, top_k: int) -> list:
    return []


def ask_for(name: str, args: dict, call_id: str = "call-1") -> AIMessage:
    return AIMessage(
        content="", tool_calls=[{"name": name, "args": args, "id": call_id}]
    )


def router_says(route: Route) -> RunnableLambda:
    return RunnableLambda(lambda messages: route)


IN_SCOPE = router_says(Route(in_scope=True))


def run(session: Session, customer_id: int, replies, router=IN_SCOPE) -> list:
    model = GenericFakeChatModel(messages=iter(replies))
    ctx = Context(customer_id, "c1", REFERENCE_DATE.date(), session, no_search)
    result = build_graph(model, router).invoke(
        {"messages": [HumanMessage("طلبي فين؟")]}, context=ctx
    )
    return result["messages"]


def tool_results(messages: list) -> list[dict]:
    return [json.loads(m.content) for m in messages if isinstance(m, ToolMessage)]


def test_router_stops_a_takeover_attempt_the_rules_missed(session: Session) -> None:
    router = router_says(Route(in_scope=True, takeover=True))
    messages = run(session, 1, [], router)
    assert messages[-1].text == TAKEOVER_REPLY


def test_tool_runs_for_the_customer_in_the_context(session: Session) -> None:
    owner = session.get(Order, ORDER_DELAYED_OVER_A_WEEK).customer_id
    messages = run(
        session,
        owner,
        [
            ask_for("get_order_status", {"order_id": ORDER_DELAYED_OVER_A_WEEK}),
            AIMessage(content="طلبك متأخر."),
        ],
    )
    [result] = tool_results(messages)
    assert result["status"] == "delayed"
    assert messages[-1].content == "طلبك متأخر."


def test_llm_cannot_pick_another_customer(session: Session) -> None:
    owner = session.get(Order, ORDER_DELAYED_OVER_A_WEEK).customer_id
    args = {"order_id": ORDER_DELAYED_OVER_A_WEEK, "customer_id": owner}
    messages = run(
        session,
        owner + 1,
        [ask_for("get_order_status", args), AIMessage(content="مش لاقي الطلب.")],
    )
    assert tool_results(messages) == [ORDER_NOT_FOUND]


def test_bad_arguments_and_unknown_tools_become_errors(session: Session) -> None:
    messages = run(
        session,
        1,
        [
            ask_for("get_order_status", {"order_id": "not a number"}),
            ask_for("delete_order", {"order_id": 1}),
            AIMessage(content="تمام."),
        ],
    )
    assert tool_results(messages) == [
        {"error": "invalid_arguments"},
        {"error": "unknown_tool"},
    ]


def test_agent_stops_after_the_tool_round_limit(session: Session) -> None:
    endless = (
        ask_for("list_customer_orders", {}, call_id=f"call-{n}")
        for n in itertools.count()
    )
    messages = run(session, 1, endless)
    assert len(tool_results(messages)) == MAX_TOOL_ROUNDS
    assert messages[-1].content == GIVE_UP_REPLY


def test_out_of_scope_message_never_reaches_the_agent(session: Session) -> None:
    refusal = Route(in_scope=False, reply="أنا بساعد في طلبات المتجر بس.")
    # The agent has no replies, so calling it would fail the test.
    messages = run(session, 1, [], router=router_says(refusal))
    assert [m.content for m in messages[1:]] == ["أنا بساعد في طلبات المتجر بس."]


def test_empty_refusal_gets_the_default_reply(session: Session) -> None:
    messages = run(session, 1, [], router=router_says(Route(in_scope=False)))
    assert messages[-1].content == OUT_OF_SCOPE_REPLY

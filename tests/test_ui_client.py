from rafeeq.agent.tools import NEEDS_CONFIRMATION
from ui.api_client import parse_sse
from ui.labels import ACTIONS, confirmation_lines
from ui.steps import step_line, turn_lines


def test_parse_sse_pairs_each_event_with_its_data() -> None:
    lines = [
        "event: tool",
        'data: {"name": "get_order_status"}',
        "",
        "event: token",
        'data: {"text": "طلبك"}',
        "",
        'data: {"plain": true}',
    ]
    assert list(parse_sse(lines)) == [
        ("tool", {"name": "get_order_status"}),
        ("token", {"text": "طلبك"}),
        ("message", {"plain": True}),
    ]


def test_confirmation_shows_the_amount_and_the_staff_review() -> None:
    action = {
        "action": "request_refund",
        "order_id": 4,
        "item_id": None,
        "products": ["كاميرا برو"],
        "reason": "damaged",
        "amount_sar": "1470.00",
        "needs_staff_approval": True,
    }
    text = "\n".join(confirmation_lines(action))
    for shown in ("طلب استرداد", "4", "كاميرا برو", "1470.00", "منتج تالف", "موظف"):
        assert shown in text


def test_every_action_has_a_label() -> None:
    assert set(ACTIONS) == NEEDS_CONFIRMATION


def step(tool: str, args: dict, result: dict | None) -> dict:
    waiting = {"waits_for": None, "decided_by": None}
    return {"tool": tool, "args": args, "result": result, **waiting}


def test_steps_name_the_rule_that_stopped_the_agent() -> None:
    args = {"order_id": 7}
    line = step_line(step("get_order_status", args, {"error": "order_not_found"}))
    assert "7" in line
    assert "مش موجود عند العميل" in line
    late = {
        "product": "قميص",
        "eligible": False,
        "reason": "return_window_passed",
    }
    result = {"order_id": 3, "items": [late]}
    assert "فات ميعاد" in step_line(step("check_return_eligibility", args, result))


def test_an_unconfirmed_action_never_looks_done() -> None:
    declined = {"status": "declined_by_customer", "created": False}
    line = step_line(step("request_refund", {"order_id": 4}, declined))
    assert "مفيش حاجة اتعملت" in line
    assert "ما اتنفّذش" in step_line(step("request_refund", {"order_id": 4}, None))


def test_a_large_refund_names_the_staff_member_who_approved_it() -> None:
    result = {"refund_id": 1, "amount_sar": "1470.00", "status": "approved"}
    refund = step("request_refund", {"order_id": 4}, result)
    assert "mona وافق" in step_line({**refund, "decided_by": "mona"})
    assert "موظف" not in step_line(refund)


def test_turn_shows_sources_and_removed_citations() -> None:
    results = {"results": [{"source": "FAQ-002", "text": "..."}]}
    turn = {
        "steps": [step("search_policies", {"query": "الشحن"}, results)],
        "cited": ["FAQ-002"],
        "removed_citations": ["made-up"],
        "model": "openai/gpt-oss-120b",
    }
    text = "\n".join(turn_lines(turn))
    for shown in ("الشحن", "FAQ-002", "شال مصادر", "gpt-oss-120b"):
        assert shown in text

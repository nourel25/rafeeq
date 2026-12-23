from rafeeq.agent.tools import NEEDS_CONFIRMATION
from ui.api_client import parse_sse
from ui.labels import ACTIONS, confirmation_lines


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

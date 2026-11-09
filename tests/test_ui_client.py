from ui.api_client import parse_sse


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

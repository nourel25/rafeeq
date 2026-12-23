import pytest
from langchain_core.messages import AIMessage, ToolMessage

from rafeeq.agent.citations import CitationStream, clean_citations, retrieved_sources

ALLOWED = {"returns-electronics", "FAQ-002"}


def test_sources_come_only_from_search_results() -> None:
    messages = [
        AIMessage("[refund-policy]"),
        ToolMessage(
            '{"results": [{"source": "FAQ-002", "text": "x"}]}',
            tool_call_id="1",
            name="search_policies",
        ),
        ToolMessage('{"error": "x"}', tool_call_id="2", name="search_policies"),
        ToolMessage('{"order_id": 1}', tool_call_id="3", name="get_order_status"),
    ]
    assert retrieved_sources(messages) == {"FAQ-002"}


@pytest.mark.parametrize(
    ("text", "cleaned", "removed"),
    [
        ("14 يوم [returns-electronics]", "14 يوم [returns-electronics]", []),
        ("14 يوم 【FAQ-002】.", "14 يوم [FAQ-002].", []),
        ("تم.\n\nالمصدر: [refund-policy]", "تم.", ["refund-policy"]),
        ("x [FAQ-002, get_order_status]", "x [FAQ-002]", ["get_order_status"]),
        ("14 يوم [**FAQ-002**]", "14 يوم [FAQ-002]", []),
        ("لا [**warranty-x**].", "لا.", ["warranty-x"]),
        ("المقاس [كبير جدًا]", "المقاس [كبير جدًا]", []),
        ("من غير مصادر", "من غير مصادر", []),
        ("x [invoices, made-up]", "x", ["invoices", "made-up"]),
        ("التتبع [RFQ00000007]", "التتبع [RFQ00000007]", []),
    ],
)
def test_unknown_citations_are_removed(
    text: str, cleaned: str, removed: list[str]
) -> None:
    assert clean_citations(text, ALLOWED) == (cleaned, removed)


@pytest.mark.parametrize("size", [1, 3, 50])
def test_a_streamed_reply_is_cleaned_too(size: int) -> None:
    text = "المدة 14 يوم [refund-policy] من الاستلام [FAQ-002]. تمام"
    stream = CitationStream(ALLOWED)
    pieces = [text[i : i + size] for i in range(0, len(text), size)]
    shown = "".join(stream.feed(piece) for piece in pieces) + stream.finish()
    assert shown == "المدة 14 يوم من الاستلام [FAQ-002]. تمام"


def test_a_bracket_that_never_closes_is_not_lost() -> None:
    stream = CitationStream(ALLOWED)
    assert stream.feed("اختار [") + stream.finish() == "اختار ["

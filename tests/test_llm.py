import pytest
from langchain_core.tools import tool

from rafeeq.llm import GEMINI_MODEL, GROQ_MODEL, chat_model


@tool
def get_order_status(order_id: int) -> dict:
    """Get the status of one of the customer's orders."""
    return {}


@pytest.fixture(autouse=True)
def fake_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")


def test_gemini_first_then_groq() -> None:
    model = chat_model()
    assert model.runnable.model.removeprefix("models/") == GEMINI_MODEL
    assert [fallback.model_name for fallback in model.fallbacks] == [GROQ_MODEL]


def test_both_models_get_the_tools() -> None:
    model = chat_model([get_order_status])
    for bound in (model.runnable, *model.fallbacks):
        names = [t["function"]["name"] for t in bound.kwargs["tools"]]
        assert names == ["get_order_status"]

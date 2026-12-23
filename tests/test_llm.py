import pytest
from langchain_core.tools import tool
from pydantic import BaseModel

from rafeeq.llm import (
    AGENT_FALLBACK_MODEL,
    AGENT_MODEL,
    ROUTER_FALLBACK_MODEL,
    ROUTER_MODEL,
    chat_model,
    router_model,
)


@tool
def get_order_status(order_id: int) -> dict:
    """Get the status of one of the customer's orders."""
    return {}


class Decision(BaseModel):
    in_scope: bool


@pytest.fixture(autouse=True)
def fake_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")


def test_agent_uses_groq_then_gemini() -> None:
    model = chat_model()
    assert model.runnable.model_name == AGENT_MODEL
    assert [f.model.removeprefix("models/") for f in model.fallbacks] == [
        AGENT_FALLBACK_MODEL
    ]


def test_both_agent_models_get_the_tools() -> None:
    model = chat_model([get_order_status])
    for bound in (model.runnable, *model.fallbacks):
        names = [t["function"]["name"] for t in bound.kwargs["tools"]]
        assert names == ["get_order_status"]


def test_router_uses_groq_then_gemini_lite() -> None:
    router = router_model(Decision)
    assert router.runnable.first.bound.model_name == ROUTER_MODEL
    assert [f.first.bound.model.removeprefix("models/") for f in router.fallbacks] == [
        ROUTER_FALLBACK_MODEL
    ]


def test_gemini_never_gets_a_deadline_it_rejects() -> None:
    [agent] = chat_model().fallbacks
    [router] = router_model(Decision).fallbacks
    for gemini in (agent, router.first.bound):
        assert gemini.timeout >= 10

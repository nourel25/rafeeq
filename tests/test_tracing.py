import pytest

from rafeeq.api import tracing

ORIGINAL = tracing._handler
CONFIG = {"configurable": {"thread_id": "7:c1"}}


@pytest.fixture(autouse=True)
def fresh_handler():
    ORIGINAL.cache_clear()
    yield
    ORIGINAL.cache_clear()


def test_off_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    assert tracing.traced(CONFIG, 7, "c1") is CONFIG


def test_a_trace_knows_its_customer_and_conversation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tracing, "_handler", object)
    config = tracing.traced(CONFIG, 7, "c1")
    assert config["configurable"] == CONFIG["configurable"]
    assert config["metadata"] == {
        "langfuse_session_id": "c1",
        "langfuse_user_id": "7",
    }

"""Traces in Langfuse, one per turn: every node, LLM call, token count and tool call.

Off unless the Langfuse keys are set. Card numbers are masked before the graph
runs, so they are not in the traces either. The customer is only an id here, but
the messages are stored as they are, so Langfuse has to be self-hosted.
"""

import os
from functools import cache

from langchain_core.runnables import RunnableConfig


@cache
def _handler():
    """One handler for the whole process. It remembers paused conversations, so the
    turn after a yes or a staff decision goes on in the same trace."""
    if not (
        os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")
    ):
        return None
    from langfuse.langchain import CallbackHandler

    return CallbackHandler()


def traced(
    config: RunnableConfig, customer_id: int, conversation_id: str
) -> RunnableConfig:
    """The same config, with tracing when it is on."""
    handler = _handler()
    if handler is None:
        return config
    return {
        **config,
        "callbacks": [handler],
        "run_name": "chat-turn",
        "metadata": {
            "langfuse_session_id": conversation_id,
            "langfuse_user_id": str(customer_id),
        },
    }

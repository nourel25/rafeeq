"""Chat models, each with a fallback on another provider.

Free-tier limits decide the split. gemini-3.5-flash allows 20 requests a day,
and Groq's gpt-oss-120b allows 1,000 a day and 8,000 tokens a minute, so the
agent runs on Groq first. The router is a small classification task, so it
runs on the cheaper models, which have limits of their own.
"""

from collections.abc import Sequence

from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from pydantic import BaseModel

AGENT_MODEL = "openai/gpt-oss-120b"  # Groq
AGENT_FALLBACK_MODEL = "gemini-3.5-flash"
ROUTER_MODEL = "gemini-3.5-flash-lite"
ROUTER_FALLBACK_MODEL = "openai/gpt-oss-20b"  # Groq
TIMEOUT_SECONDS = 15


def _gemini(model: str) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model, temperature=0, timeout=TIMEOUT_SECONDS, max_retries=1
    )


def _groq(model: str) -> ChatGroq:
    return ChatGroq(model=model, temperature=0, timeout=TIMEOUT_SECONDS, max_retries=1)


def chat_model(tools: Sequence[BaseTool | type[BaseModel]] = ()) -> Runnable:
    primary, fallback = _groq(AGENT_MODEL), _gemini(AGENT_FALLBACK_MODEL)
    if tools:
        primary = primary.bind_tools(tools)
        fallback = fallback.bind_tools(tools)
    return primary.with_fallbacks([fallback])


def router_model(schema: type[BaseModel]) -> Runnable:
    primary = _gemini(ROUTER_MODEL).with_structured_output(schema)
    fallback = _groq(ROUTER_FALLBACK_MODEL).with_structured_output(schema)
    return primary.with_fallbacks([fallback])

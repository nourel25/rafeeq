"""Chat models, each with a fallback on another provider.

Free-tier limits decide the split. gemini-3.5-flash allows 20 requests a day,
and Groq's gpt-oss-120b allows 100 a day and 8,000 tokens a minute (seen in a
429 on 2026-12-23), so the agent runs on Groq first. The router is a small
classification task, so it runs on the cheaper models, which have limits of their own.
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
# Gemini's quota errors mean "come back tomorrow", so Gemini hands over to the
# fallback at once. Groq's per-minute token limit says to wait a second or two,
# and its client waits exactly that long, so the agent's Groq model retries.
AGENT_TIMEOUT_SECONDS = 15
ROUTER_TIMEOUT_SECONDS = 5  # The router normally answers in about a second.


def _gemini(model: str, timeout: float, retries: int) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=model, temperature=0, timeout=timeout, max_retries=retries
    )


def groq_model(model: str, timeout: float, retries: int) -> ChatGroq:
    return ChatGroq(model=model, temperature=0, timeout=timeout, max_retries=retries)


def chat_model(tools: Sequence[BaseTool | type[BaseModel]] = ()) -> Runnable:
    primary = groq_model(AGENT_MODEL, AGENT_TIMEOUT_SECONDS, retries=2)
    fallback = _gemini(AGENT_FALLBACK_MODEL, AGENT_TIMEOUT_SECONDS, retries=1)
    if tools:
        primary = primary.bind_tools(tools)
        fallback = fallback.bind_tools(tools)
    return primary.with_fallbacks([fallback])


def router_model(schema: type[BaseModel]) -> Runnable:
    primary = _gemini(ROUTER_MODEL, ROUTER_TIMEOUT_SECONDS, retries=0)
    fallback = groq_model(ROUTER_FALLBACK_MODEL, ROUTER_TIMEOUT_SECONDS, retries=1)
    primary = primary.with_structured_output(schema)
    fallback = fallback.with_structured_output(schema)
    return primary.with_fallbacks([fallback])

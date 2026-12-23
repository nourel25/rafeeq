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
ROUTER_MODEL = "openai/gpt-oss-20b"  # Groq
ROUTER_FALLBACK_MODEL = "gemini-3.5-flash-lite"
# Groq's per-minute token limit says to wait a second or two, and its client waits
# exactly that long, so the Groq models retry.
AGENT_TIMEOUT_SECONDS = 15
ROUTER_TIMEOUT_SECONDS = 5  # The router normally answers in about a second.
GEMINI_SHORTEST_TIMEOUT_SECONDS = 10  # It rejects every request with a shorter one.
# On 2026-12-23 it took 10 to 15 seconds for one reply, and some requests got a 503.
AGENT_FALLBACK_TIMEOUT_SECONDS = 30


def _gemini(model: str, timeout: float, attempts: int) -> ChatGoogleGenerativeAI:
    # Its max_retries counts the first request too, unlike Groq's.
    return ChatGoogleGenerativeAI(
        model=model, temperature=0, timeout=timeout, max_retries=attempts
    )


def groq_model(model: str, timeout: float, retries: int) -> ChatGroq:
    return ChatGroq(model=model, temperature=0, timeout=timeout, max_retries=retries)


def chat_model(tools: Sequence[BaseTool | type[BaseModel]] = ()) -> Runnable:
    primary = groq_model(AGENT_MODEL, AGENT_TIMEOUT_SECONDS, retries=2)
    fallback = _gemini(AGENT_FALLBACK_MODEL, AGENT_FALLBACK_TIMEOUT_SECONDS, attempts=2)
    if tools:
        primary = primary.bind_tools(tools)
        fallback = fallback.bind_tools(tools)
    return primary.with_fallbacks([fallback])


def router_model(schema: type[BaseModel]) -> Runnable:
    primary = groq_model(ROUTER_MODEL, ROUTER_TIMEOUT_SECONDS, retries=1)
    fallback = _gemini(
        ROUTER_FALLBACK_MODEL, GEMINI_SHORTEST_TIMEOUT_SECONDS, attempts=2
    )
    primary = primary.with_structured_output(schema)
    fallback = fallback.with_structured_output(schema)
    return primary.with_fallbacks([fallback])

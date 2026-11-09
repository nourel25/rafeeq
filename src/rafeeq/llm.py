"""Chat model for the agent: Gemini first, and Groq if Gemini fails."""

from collections.abc import Sequence

from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq

GEMINI_MODEL = "gemini-3.5-flash"
GROQ_MODEL = "openai/gpt-oss-120b"
TIMEOUT_SECONDS = 15


def chat_model(tools: Sequence[BaseTool] = ()) -> Runnable:
    primary = ChatGoogleGenerativeAI(
        model=GEMINI_MODEL, temperature=0, timeout=TIMEOUT_SECONDS, max_retries=1
    )
    fallback = ChatGroq(
        model=GROQ_MODEL, temperature=0, timeout=TIMEOUT_SECONDS, max_retries=1
    )
    if tools:
        primary = primary.bind_tools(tools)
        fallback = fallback.bind_tools(tools)
    return primary.with_fallbacks([fallback])

"""Decide whether a message is for the store before the agent sees it."""

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from pydantic import BaseModel, Field

OUT_OF_SCOPE_REPLY = (
    "عذرًا، أنا أساعد فقط في كل ما يخص متجر رفيق وطلباتك. كيف أقدر أساعدك في طلباتك؟"
)


class Route(BaseModel):
    """Decide whether the customer's last message is something the store's
    customer service handles."""

    in_scope: bool = Field(
        description="True for anything about the store or the customer's orders: "
        "order status, delivery, returns, refunds, warranty, payment, invoices, "
        "privacy, the customer's account, and greetings, thanks or small talk with "
        "the assistant. False for everything else."
    )
    reply: str = Field(
        default="",
        description="Only when in_scope is false: one or two polite sentences in "
        "the customer's language and dialect, saying you can only help with Rafeeq "
        "Store and asking how you can help with their orders. Empty otherwise.",
    )


def recent_conversation(messages: list[BaseMessage], limit: int = 6) -> list:
    """The customer's messages and the assistant's text replies, without tool traffic."""
    talk = [
        m
        for m in messages
        if isinstance(m, HumanMessage)
        or (isinstance(m, AIMessage) and not m.tool_calls)
    ]
    return talk[-limit:]

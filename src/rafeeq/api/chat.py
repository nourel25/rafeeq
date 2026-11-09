"""POST /chat: run the agent and stream its reply as Server-Sent Events."""

import logging
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field

from rafeeq.agent.context import Context
from rafeeq.api.services import Services, get_services

logger = logging.getLogger(__name__)
router = APIRouter()


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = None


@router.post("/chat", response_class=EventSourceResponse)
async def chat(
    request: ChatRequest,
    # Stands in for a logged-in session until there is real authentication.
    x_customer_id: Annotated[int, Header()],
    services: Annotated[Services, Depends(get_services)],
) -> AsyncIterator[ServerSentEvent]:
    conversation_id = request.conversation_id or uuid4().hex
    # The customer id is part of the thread id, so nobody can continue someone
    # else's conversation by sending its id.
    config = {"configurable": {"thread_id": f"{x_customer_id}:{conversation_id}"}}
    streamed = False
    try:
        with services.sessions() as db:
            context = Context(x_customer_id, services.today, db, services.retrieve)
            async for chunk, metadata in services.graph.astream(
                {"messages": [HumanMessage(request.message)]},
                config=config,
                context=context,
                stream_mode="messages",
            ):
                if metadata.get("langgraph_node") != "agent":
                    continue
                # A streamed chunk has tool_call_chunks, a whole message has tool_calls.
                calls = getattr(chunk, "tool_call_chunks", None) or chunk.tool_calls
                for call in calls:
                    if call.get("name"):
                        yield ServerSentEvent(event="tool", data={"name": call["name"]})
                if chunk.text:
                    streamed = True
                    yield ServerSentEvent(event="token", data={"text": chunk.text})
        state = await services.graph.aget_state(config)
    except Exception:
        logger.exception("chat failed for conversation %s", conversation_id)
        yield ServerSentEvent(event="error", data={"message": "something went wrong"})
        return

    reply = state.values["messages"][-1].text
    if not streamed:
        # The router's refusal and the give-up reply do not come from a stream.
        yield ServerSentEvent(event="token", data={"text": reply})
    yield ServerSentEvent(
        event="done", data={"conversation_id": conversation_id, "reply": reply}
    )

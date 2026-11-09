"""Everything /chat needs, built once on the first request."""

from dataclasses import dataclass
from datetime import date
from functools import cache, partial

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from rafeeq.agent.graph import build_graph
from rafeeq.agent.router import Route
from rafeeq.agent.tools import TOOL_SPECS
from rafeeq.config import database_url, qdrant_url, store_today
from rafeeq.llm import chat_model, router_model
from rafeeq.tools.policies import Retriever


@dataclass(frozen=True)
class Services:
    graph: CompiledStateGraph
    sessions: sessionmaker[Session]
    retrieve: Retriever
    today: date


@cache
def get_services() -> Services:
    # Imported here so the API starts without torch (in Docker and in CI), and
    # only /chat needs the models.
    from qdrant_client import QdrantClient

    from rafeeq.rag.retrieve import retrieve

    graph = build_graph(
        chat_model(TOOL_SPECS),
        router_model(Route),
        # Keeps conversations in memory until the server restarts. M3 moves
        # them to Postgres.
        checkpointer=InMemorySaver(),
    )
    return Services(
        graph=graph,
        sessions=sessionmaker(create_engine(database_url())),
        retrieve=partial(retrieve, QdrantClient(url=qdrant_url())),
        today=store_today(),
    )

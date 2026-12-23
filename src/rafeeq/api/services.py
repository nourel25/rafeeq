"""Everything /chat needs, built once on the first request."""

from dataclasses import dataclass
from datetime import date
from functools import cache, partial

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from rafeeq.agent.context import Context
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

    def context(self, db: Session, customer_id: int, conversation_id: str) -> Context:
        return Context(customer_id, conversation_id, self.today, db, self.retrieve)


def postgres_checkpointer(url: str) -> PostgresSaver:
    """Conversations live in Postgres, so a paused one survives a restart.

    This is the sync saver on purpose: async psycopg does not run on the default
    Windows event loop. /chat runs in a worker thread instead.
    """
    pool = ConnectionPool(
        url.replace("postgresql+psycopg://", "postgresql://"),
        max_size=5,
        # What PostgresSaver expects from its connections.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        open=True,
    )
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()  # Creates its own tables once. They are not in Alembic.
    return checkpointer


@cache
def get_services() -> Services:
    # Imported here so the API starts without torch (in Docker and in CI), and
    # only /chat needs the models.
    from qdrant_client import QdrantClient

    from rafeeq.rag.retrieve import retrieve

    graph = build_graph(
        chat_model(TOOL_SPECS),
        router_model(Route),
        checkpointer=postgres_checkpointer(database_url()),
    )
    return Services(
        graph=graph,
        sessions=sessionmaker(create_engine(database_url())),
        retrieve=partial(retrieve, QdrantClient(url=qdrant_url())),
        today=store_today(),
    )

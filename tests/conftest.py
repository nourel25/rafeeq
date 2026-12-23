from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from data.seed import build_store
from rafeeq.db.models import Base


@pytest.fixture(scope="module")
def engine() -> Engine:
    """The seed store in an in-memory SQLite database, so tests need no Docker.

    StaticPool keeps one connection, because each new connection to "sqlite://"
    would open a new, empty database. The graph runs nodes in worker threads,
    hence check_same_thread=False.
    """
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        customers, products, orders = build_store()
        session.add_all(customers + products + orders)
        session.commit()
    return engine


@pytest.fixture(autouse=True)
def auth_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_SECRET", "only-for-the-tests-and-32-characters-long")


@pytest.fixture(scope="module")
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        yield session

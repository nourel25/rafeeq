from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data.seed import build_store
from rafeeq.db.models import Base


@pytest.fixture(scope="module")
def session() -> Iterator[Session]:
    """The seed store in an in-memory SQLite database, so tests need no Docker."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        customers, products, orders = build_store()
        session.add_all(customers + products + orders)
        session.commit()
        yield session

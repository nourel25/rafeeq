"""What the graph knows about the current conversation, outside the messages."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from rafeeq.tools.policies import Retriever


@dataclass(frozen=True)
class Context:
    customer_id: int
    today: date
    db: Session
    retrieve: Retriever

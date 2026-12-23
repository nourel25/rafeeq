"""What the graph knows about the current conversation, outside the messages."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from rafeeq.tools.actions import Caller
from rafeeq.tools.policies import Retriever


@dataclass(frozen=True)
class Context:
    customer_id: int
    conversation_id: str
    today: date
    db: Session
    retrieve: Retriever

    @property
    def caller(self) -> Caller:
        return Caller(self.customer_id, self.conversation_id, self.today)


def thread_id(customer_id: int, conversation_id: str) -> str:
    """The checkpoint key. It contains the customer id, so nobody can continue
    someone else's conversation by sending its id."""
    return f"{customer_id}:{conversation_id}"

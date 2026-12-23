"""Settings read from the environment."""

import os
from datetime import date
from decimal import Decimal

# The seed store is built around this day (REFERENCE_DATE in data/seed.py), so
# the agent treats it as today unless RAFEEQ_TODAY says otherwise. With the real
# date, the seeded orders would drift out of their return windows.
SEED_TODAY = "2026-11-01"

# A refund above this needs a staff member. The policy documents state the same
# number, and tests/test_policy_numbers.py fails when they differ.
REFUND_APPROVAL_LIMIT = Decimal("500.00")


def store_today() -> date:
    return date.fromisoformat(os.environ.get("RAFEEQ_TODAY", SEED_TODAY))


def database_url() -> str:
    return os.environ["DATABASE_URL"]


def qdrant_url() -> str:
    return os.environ.get("QDRANT_URL", "http://127.0.0.1:6333")


def reranking() -> bool:
    """Off in Docker, because the reranker is too slow without a GPU."""
    return os.environ.get("RERANK", "1") != "0"


def auth_secret() -> str:
    """Signs the login tokens. Without a real one, nobody can log in."""
    secret = os.environ.get("AUTH_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("set AUTH_SECRET to at least 32 random characters")
    return secret


def demo_mode() -> bool:
    """Whether to show the login code, because no SMS provider is connected, and what
    the agent did behind each reply."""
    return os.environ.get("DEMO_MODE") == "1"

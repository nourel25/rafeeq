import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from rafeeq.api.approvals import router as approvals_router
from rafeeq.api.chat import router as chat_router
from rafeeq.api.login import router as login_router
from rafeeq.api.services import get_services
from rafeeq.api.steps import router as steps_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Load the models and run one search before taking requests, so the first
    # customer does not wait about 30 seconds. The API still starts without the
    # models (in Docker and in CI); then only /chat fails.
    try:
        services = await asyncio.to_thread(get_services)
        await asyncio.to_thread(services.retrieve, "warm up", top_k=1)
    except Exception:
        logger.warning("Agent warm-up failed; /chat will not work", exc_info=True)
    yield


app = FastAPI(title="Rafeeq", lifespan=lifespan)
app.include_router(login_router)
app.include_router(chat_router)
app.include_router(steps_router)
app.include_router(approvals_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/version")
def version() -> dict[str, str]:
    return {"version": "0.1.0"}

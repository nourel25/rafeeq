import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from rafeeq.api.approvals import router as approvals_router
from rafeeq.api.chat import router as chat_router
from rafeeq.api.login import router as login_router
from rafeeq.api.orders import router as orders_router
from rafeeq.api.services import get_services
from rafeeq.api.steps import router as steps_router

logger = logging.getLogger(__name__)

STORE_FILES = Path(__file__).parent.parent / "store"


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


class StorePage(StaticFiles):
    """The store's files, allowed to run and to talk to this server only."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers.update(
            {
                "Content-Security-Policy": "default-src 'none'; script-src 'self'; "
                "style-src 'self'; img-src 'self' data:; connect-src 'self'; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-cache",
            }
        )
        return response


app = FastAPI(title="Rafeeq", lifespan=lifespan)
app.include_router(login_router)
app.include_router(chat_router)
app.include_router(steps_router)
app.include_router(orders_router)
app.include_router(approvals_router)

app.mount("/store", StorePage(directory=STORE_FILES, html=True))


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse("/store/")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/version")
def version() -> dict[str, str]:
    return {"version": "0.1.0"}

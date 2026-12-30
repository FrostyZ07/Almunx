from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app import worker
from app.config import get_settings
from app.db import create_pool
from app.llm.gateway import Gateway, create_client
from app.routes import chat, dashboard, feedback, resume
from app.session import set_session_cookie


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    url = settings.database_url.get_secret_value()
    app.state.pool = None
    if url:
        app.state.pool = create_pool(url)
        app.state.pool.open()
        client = create_client(settings.gemini_api_key.get_secret_value() or "not-set")
        app.state.gateway = Gateway(client, app.state.pool, settings.daily_model_calls)
        worker.start(app)
    yield
    if app.state.pool:
        worker.stop()
        app.state.pool.close()


app = FastAPI(title="Alumnx AI Assistant", lifespan=lifespan)
for module in (chat, resume, feedback, dashboard):
    app.include_router(module.router)


@app.middleware("http")
async def finish_response(request: Request, call_next):
    response = await call_next(request)
    set_session_cookie(request, response)
    # Vercel can cache forwarded replies, which could show one user's chat to another.
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/healthz")
@app.get("/api/healthz")
def healthz() -> dict[str, str]:
    """For the uptime monitor. Must not touch the database, or Neon would never sleep."""
    return {"status": "ok"}

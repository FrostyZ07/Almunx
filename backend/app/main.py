from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app.config import get_settings
from app.db import create_pool


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.pool = None
    url = get_settings().database_url.get_secret_value()
    if url:
        app.state.pool = create_pool(url)
        app.state.pool.open()
    yield
    if app.state.pool:
        app.state.pool.close()


app = FastAPI(title="Alumnx AI Assistant", lifespan=lifespan)


@app.middleware("http")
async def never_cache(request: Request, call_next):
    """Vercel can cache forwarded replies, which could show one user's chat to another."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@app.get("/healthz")
@app.get("/api/healthz")
def healthz() -> dict[str, str]:
    """For the uptime monitor. Must not touch the database, or Neon would never sleep."""
    return {"status": "ok"}

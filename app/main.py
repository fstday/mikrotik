"""Точка входа FastAPI: JSON API + отдача Vue-SPA."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.api import router as api_router
from app.auth.users import ensure_bootstrap_admin
from app.config import get_settings
from app.db import get_sessionmaker
from app.scheduler import create_scheduler

STATIC_DIR = Path(__file__).parent / "static"


def create_app(*, enable_startup: bool = False) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with get_sessionmaker()() as session:
            await ensure_bootstrap_admin(session, settings)
        scheduler = create_scheduler(settings)
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)

    app = FastAPI(
        title="Olma Mikrotik Monitor",
        lifespan=lifespan if enable_startup else None,
    )
    # same_site=lax — браузер не отправит сессию с кросс-сайтового POST;
    # добор до полноценной защиты — обязательный заголовок X-Requested-With
    # на мутирующих ручках (см. app/api/deps.py::csrf_guard).
    app.add_middleware(
        SessionMiddleware, secret_key=settings.session_secret, same_site="lax"
    )

    app.include_router(api_router)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        async def spa_index() -> FileResponse:
            return FileResponse(str(STATIC_DIR / "index.html"))

    return app


app = create_app(enable_startup=True)

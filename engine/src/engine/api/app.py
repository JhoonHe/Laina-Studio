"""Aplicación FastAPI del motor local de Laina Studio.

``create_app`` construye la aplicación con:

- ``lifespan`` que ejecuta las migraciones Alembic al arrancar y
  ``checkpoint_wal(engine)`` + ``engine.dispose()`` al cerrar;
- manejadores uniformes de error (``ErrorResponse``);
- ``CORSMiddleware`` restringido a orígenes locales explícitos;
- los routers de sistema (``/health``, ``/shutdown``), catálogo (``/catalog``),
  proyectos (``/projects``), medios (``/projects/{id}/media``), escenas
  (``/projects/{id}/scenes``), trabajos (``/jobs``) y WebSocket
  (``/ws/events``);
- inyección opcional de ``Settings``, ``EventBus``, motor SQLAlchemy, worker y
  hook de cierre de Uvicorn para pruebas.

Todas las rutas se sirven en ``127.0.0.1`` con puerto dinámico desde
``engine.api.server``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from engine.api.dependencies import ProviderFactory
from engine.api.errors import register_exception_handlers
from engine.api.events import EventBus
from engine.api.routes.catalog import router as catalog_router
from engine.api.routes.events import router as events_router
from engine.api.routes.jobs import router as jobs_router
from engine.api.routes.media import router as media_router
from engine.api.routes.projects import router as projects_router
from engine.api.routes.scenes import router as scenes_router
from engine.api.routes.system import router as system_router
from engine.config import Settings, get_settings
from engine.db.repositories import JobRepository, ProjectRepository
from engine.db.session import (
    checkpoint_wal,
    create_db_engine,
    create_session_factory,
    get_db_url,
    run_migrations,
)
from engine.workers.job_worker import JobWorker

# Orígenes locales explícitos del WebView de Tauri y del servidor de desarrollo
# de Vite. Nunca se permite el comodín "*".
CORS_ALLOW_ORIGINS: tuple[str, ...] = (
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
)
CORS_ALLOW_METHODS: tuple[str, ...] = (
    "GET",
    "POST",
    "PATCH",
    "DELETE",
    "OPTIONS",
)
CORS_ALLOW_HEADERS: tuple[str, ...] = (
    "Authorization",
    "Content-Type",
    "Range",
)
CORS_EXPOSE_HEADERS: tuple[str, ...] = (
    "Content-Length",
    "Content-Range",
    "Accept-Ranges",
)


def create_app(
    *,
    settings: Settings | None = None,
    event_bus: EventBus | None = None,
    db_engine: Engine | None = None,
    job_worker: Any | None = None,
    shutdown_hook: Callable[[], Any] | None = None,
    catalog_path: str | Path | None = None,
) -> FastAPI:
    """Crea y configura la aplicación FastAPI del motor."""
    resolved_settings = settings if settings is not None else get_settings()
    resolved_bus = event_bus if event_bus is not None else EventBus()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cfg: Settings = app.state.settings
        data_dir = Path(cfg.laina_data_dir)
        data_dir.mkdir(parents=True, exist_ok=True)

        engine: Engine | None = app.state.db_engine
        if engine is None:
            db_url = get_db_url(data_dir)
            await run_in_threadpool(run_migrations, db_url)
            engine = create_db_engine(db_url)
            app.state.db_engine = engine
        app.state.engine = engine

        session_factory = create_session_factory(engine)
        app.state.session_factory = session_factory
        app.state.project_repo = ProjectRepository(session_factory)
        app.state.job_repo = JobRepository(session_factory)

        worker = app.state.job_worker
        owns_worker = worker is None
        if owns_worker:
            factory = ProviderFactory(
                settings=cfg,
                catalog_path=app.state.catalog_path,
            )
            worker = JobWorker(
                job_repo=app.state.job_repo,
                project_repo=app.state.project_repo,
                bus=resolved_bus,
                provider_factory=factory,
                settings=cfg,
            )
            app.state.job_worker = worker
        if owns_worker:
            await worker.start()
        try:
            yield
        finally:
            if owns_worker:
                with suppress(Exception):
                    await worker.stop()
            with suppress(Exception):
                checkpoint_wal(engine)
            with suppress(Exception):
                engine.dispose()

    app = FastAPI(
        title="Laina Studio Local Engine API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(CORS_ALLOW_ORIGINS),
        allow_methods=list(CORS_ALLOW_METHODS),
        allow_headers=list(CORS_ALLOW_HEADERS),
        expose_headers=list(CORS_EXPOSE_HEADERS),
        allow_credentials=False,
    )

    app.state.settings = resolved_settings
    app.state.event_bus = resolved_bus
    app.state.db_engine = db_engine
    app.state.engine = db_engine
    app.state.job_worker = job_worker
    app.state.shutdown_hook = shutdown_hook
    app.state.catalog_path = Path(catalog_path) if catalog_path is not None else None
    if resolved_settings.laina_session_token is not None:
        app.state.session_token = resolved_settings.laina_session_token

    register_exception_handlers(app)
    app.include_router(system_router)
    app.include_router(catalog_router)
    app.include_router(projects_router)
    app.include_router(media_router)
    app.include_router(scenes_router)
    app.include_router(jobs_router)
    app.include_router(events_router)
    return app


__all__ = ["create_app"]

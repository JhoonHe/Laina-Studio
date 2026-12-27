"""Endpoints de sistema: ``GET /health`` y ``POST /shutdown``."""

from __future__ import annotations

import inspect
from typing import Any

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from engine.api.auth import require_session_token
from engine.api.events import EventBus
from engine.api.health import collect_health
from engine.api.routes.events import get_event_bus
from engine.api.schemas import HealthResponse, SCHEMA_VERSION, ShutdownResponse
from engine.config import get_settings
from engine.core.models.event import EventType
from engine.db.session import checkpoint_wal

router = APIRouter(tags=["System"])


def _resolve_engine(state: Any) -> Any | None:
    return getattr(state, "db_engine", None) or getattr(state, "engine", None)


@router.get("/health", response_model=HealthResponse)
async def get_health(request: Request) -> HealthResponse:
    """Estado del motor y dependencias locales (accesible con o sin token)."""
    state = request.app.state
    settings = getattr(state, "settings", None) or get_settings()
    engine = _resolve_engine(state)
    worker = getattr(state, "job_worker", None)
    busy = bool(getattr(worker, "gpu_busy", False)) if worker is not None else False
    return await run_in_threadpool(collect_health, settings, busy=busy, engine=engine)


@router.post("/shutdown", status_code=202, response_model=ShutdownResponse)
async def post_shutdown(
    request: Request,
    _token: str = Depends(require_session_token),
) -> ShutdownResponse:
    """Solicita el apagado ordenado del motor."""
    app = request.app
    state = app.state

    bus: EventBus = get_event_bus(app)
    bus.emit(
        EventType.engine_shutting_down,
        "El motor se está apagando de forma ordenada.",
    )

    worker = getattr(state, "job_worker", None)
    if worker is not None:
        stop = getattr(worker, "stop", None)
        if callable(stop):
            result = stop()
            if inspect.isawaitable(result):
                await result

    engine = _resolve_engine(state)
    if engine is not None:
        checkpoint_wal(engine)

    hook = getattr(state, "shutdown_hook", None) or getattr(
        state, "shutdown_callback", None
    )
    if callable(hook):
        result = hook()
        if inspect.isawaitable(result):
            await result

    return ShutdownResponse(
        schema_version=SCHEMA_VERSION,
        accepted=True,
        message="Apagado ordenado iniciado.",
    )


__all__ = ["router"]

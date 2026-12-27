"""Canal WebSocket ``GET /ws/events`` de progreso en tiempo real.

- Autenticación por ``?token=`` o ``Authorization: Bearer``; cualquier token
  ausente o inválido se rechaza con HTTP ``401`` antes de aceptar el upgrade y
  sin emitir ningún evento.
- Cada conexión se suscribe al ``EventBus`` de la aplicación con filtro
  opcional ``?job_id=``.
- Emite ``engine.heartbeat`` periódicamente con intervalo configurable.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from engine.api.auth import unauthorized_response, verify_ws_token
from engine.api.events import DEFAULT_HEARTBEAT_INTERVAL_SEC, EventBus
from engine.core.models.event import EventType

router = APIRouter(tags=["Events"])

HEARTBEAT_ENV_VARS = (
    "LAINA_WS_HEARTBEAT_SEC",
    "LAINA_WS_HEARTBEAT_INTERVAL_SEC",
)


def get_event_bus(app: Any) -> EventBus:
    """Obtiene el ``EventBus`` de ``app.state`` (lo crea si no fue inyectado)."""
    state = app.state
    bus = getattr(state, "event_bus", None)
    if bus is None:
        bus = getattr(state, "bus", None)
    if bus is None:
        bus = EventBus()
        state.event_bus = bus
    return bus


def _positive_float(value: object) -> float | None:
    try:
        parsed = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if parsed <= 0 or parsed != parsed:  # descarta <= 0 y NaN
        return None
    return parsed


def resolve_heartbeat_interval(bus: EventBus, app: Any | None = None) -> float:
    """Resuelve el intervalo del heartbeat desde estado, bus o entorno."""
    if app is not None:
        state = getattr(app, "state", None)
        if state is not None:
            for attr in ("heartbeat_interval_sec", "ws_heartbeat_interval_sec"):
                if hasattr(state, attr):
                    parsed = _positive_float(getattr(state, attr))
                    if parsed is not None:
                        return parsed
            settings = getattr(state, "settings", None)
            if settings is not None:
                for attr in ("ws_heartbeat_interval_sec", "heartbeat_interval_sec"):
                    if hasattr(settings, attr):
                        parsed = _positive_float(getattr(settings, attr))
                        if parsed is not None:
                            return parsed
    configured = _positive_float(getattr(bus, "configured_heartbeat_interval_sec", None))
    if configured is not None:
        return configured
    for env_name in HEARTBEAT_ENV_VARS:
        parsed = _positive_float(os.environ.get(env_name))
        if parsed is not None:
            return parsed
    return _positive_float(getattr(bus, "heartbeat_interval_sec", None)) or DEFAULT_HEARTBEAT_INTERVAL_SEC


async def _deny_unauthorized(websocket: WebSocket) -> None:
    """Rechaza el handshake con HTTP 401 antes de aceptar la conexión."""
    response = unauthorized_response()
    try:
        await websocket.send_denial_response(response)
    except RuntimeError:
        # Servidores ASGI sin extensión de denial response: cierre de política
        # sin aceptar ni emitir eventos.
        await websocket.close(code=1008)


@router.websocket("/ws/events")
async def events_websocket(
    websocket: WebSocket,
    token: str | None = Query(default=None),
    job_id: str | None = Query(default=None),
) -> None:
    authorization = websocket.headers.get("authorization")
    if not verify_ws_token(token, authorization, app=websocket.app):
        await _deny_unauthorized(websocket)
        return

    bus = get_event_bus(websocket.app)
    heartbeat_interval = resolve_heartbeat_interval(bus, websocket.app)
    filter_job_id = job_id or None

    async with bus.subscribe(job_id=filter_job_id) as queue:
        await websocket.accept()

        async def _sender() -> None:
            while True:
                event = await queue.get()
                await websocket.send_text(event.model_dump_json())

        async def _heartbeat() -> None:
            while True:
                await asyncio.sleep(heartbeat_interval)
                bus.emit(EventType.engine_heartbeat, "Motor activo.")

        async def _receiver() -> None:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return

        tasks = [
            asyncio.create_task(_sender(), name="ws-events-sender"),
            asyncio.create_task(_heartbeat(), name="ws-events-heartbeat"),
            asyncio.create_task(_receiver(), name="ws-events-receiver"),
        ]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for result in results:
                if isinstance(result, WebSocketDisconnect):
                    continue
            if websocket.application_state == WebSocketState.CONNECTED:
                with contextlib.suppress(Exception):
                    await websocket.close()


__all__ = [
    "events_websocket",
    "get_event_bus",
    "resolve_heartbeat_interval",
    "router",
]

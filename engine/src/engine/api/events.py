"""Bus de eventos tipado para el progreso en tiempo real del motor.

Responsabilidades:

- Validar estrictamente cada evento contra ``engine.core.models.event.Event``
  (``contracts/event.schema.json``).
- Asignar una secuencia ``seq`` global monótona creciente bajo lock.
- Entregar cada evento a los suscriptores mediante colas ``asyncio.Queue``
  acotadas por cliente; si un cliente es lento se descarta el evento más
  antiguo de su cola sin bloquear nunca al worker ni al resto de clientes.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from engine.core.models.event import Event, EventPayload, EventPhase, EventType

DEFAULT_MAX_QUEUE_SIZE = 256
DEFAULT_HEARTBEAT_INTERVAL_SEC = 15.0
EVENT_SCHEMA_VERSION = "1.0.0"


@dataclass(eq=False)
class _Subscriber:
    queue: asyncio.Queue[Event]
    loop: asyncio.AbstractEventLoop
    job_id: str | None = None
    active: bool = True
    dropped: int = field(default=0)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _new_event_id() -> str:
    return f"evt-{uuid.uuid4().hex}"


class EventBus:
    """Fan-out de eventos con secuencia global y suscriptores desacoplados."""

    def __init__(
        self,
        *,
        max_queue_size: int = DEFAULT_MAX_QUEUE_SIZE,
        heartbeat_interval_sec: float | None = None,
        heartbeat_interval: float | None = None,
    ) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size debe ser >= 1")
        resolved_interval = (
            heartbeat_interval_sec
            if heartbeat_interval_sec is not None
            else heartbeat_interval
        )
        if resolved_interval is not None and resolved_interval <= 0:
            raise ValueError("heartbeat_interval_sec debe ser > 0")
        self.max_queue_size = max_queue_size
        self._configured_heartbeat_interval_sec = (
            float(resolved_interval) if resolved_interval is not None else None
        )
        self._lock = threading.Lock()
        self._next_seq = 0
        self._last_seq = 0
        self._subscribers: list[_Subscriber] = []

    @property
    def configured_heartbeat_interval_sec(self) -> float | None:
        """Intervalo explícito del constructor, o ``None`` si usa el default."""
        return self._configured_heartbeat_interval_sec

    @property
    def heartbeat_interval_sec(self) -> float:
        if self._configured_heartbeat_interval_sec is not None:
            return self._configured_heartbeat_interval_sec
        return DEFAULT_HEARTBEAT_INTERVAL_SEC

    @property
    def last_seq(self) -> int:
        """Último ``seq`` asignado (0 si aún no se emitió ningún evento)."""
        with self._lock:
            return self._last_seq

    # Alias por comodidad de inspección en pruebas/diagnóstico.
    @property
    def seq(self) -> int:
        return self.last_seq

    def emit(
        self,
        type_: EventType | str,
        message: str,
        *,
        job_id: str | None = None,
        project_id: str | None = None,
        phase: EventPhase | str | None = None,
        progress: float | None = None,
        scene_id: str | None = None,
        payload: EventPayload | dict[str, Any] | None = None,
    ) -> Event:
        """Construye, valida y publica un evento con el siguiente ``seq`` global."""
        with self._lock:
            seq = self._next_seq
            event = Event(
                schema_version=EVENT_SCHEMA_VERSION,
                event_id=_new_event_id(),
                seq=seq,
                timestamp=_now_utc(),
                type=type_,
                message=message,
                job_id=job_id,
                project_id=project_id,
                phase=phase,
                progress=progress,
                scene_id=scene_id,
                payload=payload,
            )
            # Solo se avanza la secuencia si el evento superó la validación.
            self._next_seq = seq + 1
            self._last_seq = seq
            self._publish_locked(event)
        return event

    def publish_from_pipeline(
        self,
        event: Event,
        *,
        job_id: str,
        project_id: str,
    ) -> Event:
        """Reemite un evento del ``Pipeline`` con ``seq`` global y contexto.

        El ``seq`` local que genera el pipeline se sobrescribe para mantener un
        orden total entre todos los trabajos de la sesión. El evento resultante
        se valida de nuevo estrictamente contra ``Event``.
        """
        with self._lock:
            validated = Event.model_validate(
                event.model_dump() if isinstance(event, Event) else event
            )
            seq = self._next_seq
            published = Event.model_validate(
                {
                    **validated.model_dump(),
                    "seq": seq,
                    "job_id": job_id,
                    "project_id": project_id,
                }
            )
            self._next_seq = seq + 1
            self._last_seq = seq
            self._publish_locked(published)
        return published

    async def heartbeat_loop(self, interval_sec: float | None = None) -> None:
        """Emite ``engine.heartbeat`` periódicamente hasta ser cancelado."""
        interval = self.heartbeat_interval_sec if interval_sec is None else float(interval_sec)
        if interval <= 0:
            raise ValueError("interval_sec debe ser > 0")
        while True:
            await asyncio.sleep(interval)
            self.emit(EventType.engine_heartbeat, "Motor activo.")

    @asynccontextmanager
    async def subscribe(
        self,
        job_id: str | None = None,
        *,
        maxsize: int | None = None,
    ) -> AsyncIterator[asyncio.Queue[Event]]:
        """Registra un suscriptor con cola acotada y lo elimina al salir."""
        loop = asyncio.get_running_loop()
        resolved_maxsize = self.max_queue_size if maxsize is None else maxsize
        if resolved_maxsize < 1:
            raise ValueError("maxsize debe ser >= 1")
        subscriber = _Subscriber(
            queue=asyncio.Queue(maxsize=resolved_maxsize),
            loop=loop,
            job_id=job_id,
        )
        with self._lock:
            self._subscribers.append(subscriber)
        try:
            yield subscriber.queue
        finally:
            with self._lock:
                subscriber.active = False
                try:
                    self._subscribers.remove(subscriber)
                except ValueError:
                    pass

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)

    # -- entrega interna (siempre llamada con ``self._lock`` tomado) --------

    def _publish_locked(self, event: Event) -> None:
        if not self._subscribers:
            return
        try:
            running_loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        for subscriber in list(self._subscribers):
            if subscriber.job_id is not None and event.job_id != subscriber.job_id:
                continue
            if running_loop is subscriber.loop:
                self._enqueue(subscriber, event)
            elif not subscriber.loop.is_closed():
                subscriber.loop.call_soon_threadsafe(self._enqueue, subscriber, event)

    @staticmethod
    def _enqueue(subscriber: _Subscriber, event: Event) -> None:
        if not subscriber.active:
            return
        try:
            subscriber.queue.put_nowait(event)
            return
        except asyncio.QueueFull:
            pass
        # Cliente lento: se descarta el evento más antiguo y se conserva el más
        # reciente. Nunca se espera al consumidor ni se bloquea al emisor.
        try:
            subscriber.queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        subscriber.dropped += 1
        try:
            subscriber.queue.put_nowait(event)
        except asyncio.QueueFull:
            subscriber.dropped += 1


__all__ = [
    "DEFAULT_HEARTBEAT_INTERVAL_SEC",
    "DEFAULT_MAX_QUEUE_SIZE",
    "EVENT_SCHEMA_VERSION",
    "EventBus",
]

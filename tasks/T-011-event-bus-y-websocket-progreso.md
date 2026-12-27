---
id: T-011
titulo: Bus de eventos tipado y canal WebSocket /ws/events
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar la verificación de token de sesión en tiempo constante (`hmac.compare_digest`) en `engine/src/engine/api/auth.py` (sin loguear nunca `LAINA_SESSION_TOKEN`), el bus de eventos tipado `EventBus` en `engine/src/engine/api/events.py` (secuencia `seq` monótona global bajo lock, validación estricta con `engine.core.models.event.Event`, colas `asyncio.Queue` acotadas por suscriptor para no bloquear al worker ante clientes lentos, `publish_from_pipeline`, `emit` y `subscribe(job_id=...)`) y el router WebSocket `GET /ws/events` en `engine/src/engine/api/routes/events.py` con autenticación por `?token=` o `Authorization: Bearer`, rechazo `401` antes de emitir eventos si el token es inválido, filtrado opcional `?job_id=` y heartbeat periódico `engine.heartbeat` configurable.

## Archivos que puede tocar
- `engine/src/engine/api/auth.py`
- `engine/src/engine/api/events.py`
- `engine/src/engine/api/routes/__init__.py`
- `engine/src/engine/api/routes/events.py`
- `engine/tests/test_ws_events.py`

## Contrato que debe respetar
- `contracts/event.schema.json` (`schema_version: "1.0.0"`, `event_id`, `seq`, `timestamp` UTC, `type`, `message`, `additionalProperties: false`).
- `contracts/openapi.yaml` (`/ws/events`, esquemas `SessionBearerAuth` y `SessionQueryToken`, parámetro `job_id`, respuesta `401`).
- `docs/phase-2-architecture.md` §5.
- Nunca registrar ni exponer el valor de `LAINA_SESSION_TOKEN` en logs, errores o mensajes WebSocket.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_ws_events.py -v
```
Confirmar que conexiones con token ausente o inválido son rechazadas (`401`), conexiones válidas con `?token=` o `Authorization: Bearer` reciben eventos conformes a `Event` con `seq` estrictamente creciente, `?job_id=` filtra correctamente, se emite `engine.heartbeat` y un cliente lento no bloquea al emisor.

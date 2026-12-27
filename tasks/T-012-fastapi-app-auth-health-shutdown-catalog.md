---
id: T-012
titulo: Núcleo FastAPI, autenticación, /health, /shutdown, /catalog y puerto dinámico
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar el núcleo FastAPI (`create_app` con `lifespan` que ejecuta migraciones Alembic al arrancar y `checkpoint_wal()` + `engine.dispose()` al cerrar), los DTOs HTTP en `engine/src/engine/api/schemas.py` componiendo los modelos Pydantic generados en `engine/core/models/`, los manejadores uniformes de error (`ErrorResponse`), el módulo `api/health.py` (sondeo GPU vía `nvidia-smi` externo sin inicializar CUDA en el proceso principal + comprobación de `sqlite`, `kokoro_model`, `whisper_model`, `node`, `remotion_browser` y `ffmpeg`), los endpoints `GET /health` (`200`), `POST /shutdown` (`202`, emite `engine.shutting_down`, detiene worker si está presente, hace `checkpoint_wal()` y dispara el cierre inyectable de Uvicorn) y `GET /catalog` (`200`, adaptando los diccionarios de `catalog.json` a listas con `id`), el montaje de `/ws/events`, y el entrypoint `python -m engine.api.server` en `127.0.0.1` con puerto dinámico (`LAINA_ENGINE_PORT`, soportando `0`, emitiendo JSON `{"event":"engine.listening","host":"127.0.0.1","port":<p>}` por stdout y exigiendo `LAINA_SESSION_TOKEN` salvo `--generate-token`).

## Archivos que puede tocar
- `engine/src/engine/api/__init__.py`
- `engine/src/engine/api/schemas.py`
- `engine/src/engine/api/errors.py`
- `engine/src/engine/api/health.py`
- `engine/src/engine/api/routes/system.py`
- `engine/src/engine/api/routes/catalog.py`
- `engine/src/engine/api/app.py`
- `engine/src/engine/api/server.py`
- `engine/tests/test_api_system.py`

## Contrato que debe respetar
- `contracts/openapi.yaml` (`/health`, `/shutdown`, `/catalog`, `HealthResponse`, `ShutdownResponse`, `CatalogResponse`, `ErrorResponse`, `SessionBearerAuth`).
- `contracts/event.schema.json` (`engine.shutting_down`).
- `docs/phase-2-architecture.md` §4.
- `GET /health` accesible con o sin token y sin reservar VRAM en el proceso principal; resto de endpoints protegidos con `Authorization: Bearer`.
- Bind exclusivo en `127.0.0.1` (nunca `0.0.0.0`).

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_api_system.py -v
```
Confirmar que `/health` responde `200` (`ok` o `degraded`) con y sin token y nunca falla por ausencia de GPU, `/catalog` devuelve listas válidas con `id`, `/shutdown` exige token (`401` sin él), emite `engine.shutting_down` y responde `202`, y `server.py` enlaza un puerto dinámico (`0`) en `127.0.0.1` anunciándolo en JSON.

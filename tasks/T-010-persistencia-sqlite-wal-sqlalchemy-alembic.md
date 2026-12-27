---
id: T-010
titulo: Capa de persistencia SQLite (WAL), SQLAlchemy 2 y Alembic
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Añadir las dependencias de Fase 2 en `engine/pyproject.toml` (`fastapi>=0.115,<1`, `uvicorn>=0.32,<1`, `websockets>=13,<16`, `sqlalchemy>=2.0,<3`, `alembic>=1.14,<2`; y `httpx>=0.27,<1` en `[dependency-groups] dev`), relajar `LAINA_ENGINE_PORT` en `engine/src/engine/config.py` para aceptar `0` (puerto efímero del SO) e implementar la capa de datos síncrona en `engine/src/engine/db/` con SQLite en modo **WAL** (`journal_mode=WAL`, `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=5000`), helper `checkpoint_wal()`, modelos ORM (`projects` y `jobs` incluyendo `config_json` y `payload_json`), índices (`idx_jobs_status_created`, `idx_jobs_project_status`), migraciones Alembic programáticas (`run_migrations(db_url)` sin depender del CWD) y repositorios atómicos (`ProjectRepository`, `JobRepository` con `enqueue`, `has_active_job`, `claim_next_pending` bajo `BEGIN IMMEDIATE`, `recover_interrupted_jobs`, `requeue_on_shutdown`, `update_checkpoint`, `mark_done`, `mark_failed`, `mark_cancelled` y `retry_job`).

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/src/engine/config.py`
- `engine/alembic.ini`
- `engine/src/engine/db/__init__.py`
- `engine/src/engine/db/session.py`
- `engine/src/engine/db/models.py`
- `engine/src/engine/db/repositories.py`
- `engine/src/engine/db/migrations/**`
- `engine/tests/test_db_queue.py`

## Contrato que debe respetar
- `contracts/job.schema.json` (estados `pending|running|done|failed|cancelled`, fases, `attempt`, `max_oom_retries`, `oom_retried`, `oom_fallback_profile`, `artifacts`, `error`; `scene_ids` mapeado vía `SceneId.root`; `payload_json` es interno y nunca se expone en el contrato público `Job`).
- `contracts/openapi.yaml` (esquema `Project` y parámetros globales de proyecto persistidos en `config_json`).
- `contracts/storyboard.schema.json` (`storyboard_json`).
- `docs/phase-2-architecture.md` §3.
- Cero rutas fijas: base de datos en `<LAINA_DATA_DIR>/laina.sqlite3` (con soporte `sqlite:///:memory:` para pruebas), `journal_mode=wal` verificado y cierre con `engine.dispose()` para liberar handles en Windows.

## Comando de verificación
```powershell
cd engine
uv sync
uv run pytest tests/test_db_queue.py -v
```
Confirmar que las migraciones Alembic aplican desde cero, `PRAGMA journal_mode` devuelve `wal`, las operaciones de cola (`claim_next_pending`, `recover_interrupted_jobs`, `retry_job`) son atómicas y los modelos ORM convierten sin pérdida hacia/desde los modelos Pydantic generados en `engine/core/models/`.

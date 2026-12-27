---
id: T-014
titulo: Endpoints REST de la cola persistente de trabajos (/jobs)
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar el router REST de gestión de la cola de trabajos en `engine/src/engine/api/routes/jobs.py` (`GET /jobs` con filtros opcionales `?project_id=` y `?status=`, `POST /jobs` `202`, `GET /jobs/{job_id}` `200`, `POST /jobs/{job_id}/cancel` `200` y `POST /jobs/{job_id}/retry` `202`) y registrarlo en `api/app.py`. Validar existencia de proyecto, prerrequisitos de storyboard/escenas según `JobType`, conflicto `409` si el proyecto ya tiene un trabajo activo o ante transiciones inválidas (`cancel` sobre `done|failed|cancelled`, `retry` sobre `pending|running|done`), señalar cancelación al worker cuando el trabajo está `running`, emitir `job.created` / `job.cancelled` en `EventBus` y despertar al worker al encolar o reintentar.

## Archivos que puede tocar
- `engine/src/engine/api/routes/jobs.py`
- `engine/src/engine/api/app.py`
- `engine/tests/test_api_jobs.py`

## Contrato que debe respetar
- `contracts/openapi.yaml` (tag `Jobs`: `CreateJobRequest`, `JobListResponse`, `ErrorResponse`).
- `contracts/job.schema.json` (máquina de estados `pending|running|done|failed|cancelled`, `JobType`, `attempt`, limpieza de `error`/`oom_retried`/`oom_fallback_profile` en `retry`).
- `contracts/event.schema.json` (`job.created`, `job.cancelled`).
- `docs/phase-2-architecture.md` §4 y §6.3.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_api_jobs.py -v
```
Confirmar listado filtrado por `project_id`/`status`, encolado `202` con `409` ante duplicado activo, validación de prerrequisitos por `JobType`, cancelación de trabajos `pending`/`running` (`409` en terminales) y reintento `202` desde `failed`/`cancelled` incrementando `attempt` y limpiando errores previos.

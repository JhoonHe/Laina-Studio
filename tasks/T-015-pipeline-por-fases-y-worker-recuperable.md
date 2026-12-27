---
id: T-015
titulo: Extensión incremental de Pipeline y worker persistente con recuperación
estado: pendiente
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Extender `engine/src/engine/core/pipeline.py` (manteniendo compatibilidad total con `Pipeline.run(...)`, `cli.py` y sin importar `engine/providers/`) añadiendo `JobCancelledError` en `core/errors.py`, parámetros opcionales `job_id`, `project_id`, `cancel_check` y `on_checkpoint`, escritura atómica de `storyboard.json` (`.tmp` + `os.replace`), detección de `last_fallback_profile` en `transcriber` y `renderer`, y el método `run_phases(phases, *, topic, storyboard, scene_ids, output_path, force_scene_steps)` para ejecutar subconjuntos de fases y regeneración parcial por escena. Implementar `JobWorker` en `engine/src/engine/workers/job_worker.py` (concurrencia estricta `1`, despertar por `asyncio.Event` + polling de respaldo, `recover_interrupted_jobs()` al arrancar, distinción entre `cancel` y `shutdown` con `requeue_on_shutdown()`, bandera `gpu_busy` solo en `transcribe`/`render` y publicación en `EventBus`) junto con la fábrica de proveedores `engine/src/engine/api/dependencies.py` (composition root de la API, con soporte `LAINA_USE_MOCK_SCRIPT` e inyección para pruebas) e integrarlo en el `lifespan` de `api/app.py`.

## Archivos que puede tocar
- `engine/src/engine/core/errors.py`
- `engine/src/engine/core/pipeline.py`
- `engine/src/engine/workers/job_worker.py`
- `engine/src/engine/api/dependencies.py`
- `engine/src/engine/api/app.py`
- `engine/tests/test_pipeline.py`
- `engine/tests/test_job_worker.py`

## Contrato que debe respetar
- Reglas de arquitectura 1, 3 y 5 (`engine/core/` no importa `engine/providers/`; máximo 1 tarea pesada de GPU a la vez; repetibilidad incremental por escena).
- `contracts/job.schema.json` y `contracts/event.schema.json`.
- `docs/phase-2-architecture.md` §6 (incluida la tabla de transiciones `Job` ↔ `Project` y el mapeo `JobType` → fases).

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_pipeline.py tests/test_job_worker.py -v
```
Confirmar que `test_pipeline.py` sigue pasando sin regresiones, que `run_phases` soporta regeneración parcial y cancelación cooperativa, y que `JobWorker` recupera trabajos `running` huérfanos tras reinicio reutilizando checkpoints, mantiene `max_workers=1`, actualiza `gpu_busy`, distingue `cancel` de `shutdown`, propaga fallos OOM con `FallbackProfile` y emite eventos válidos en `EventBus`.

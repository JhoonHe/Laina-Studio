---
id: T-009
titulo: Orquestador de pipeline por fases y CLI de prueba 3x
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar `engine/core/pipeline.py` para ejecutar estrictamente en secuencia las fases **guion → voz (CPU) → transcripción (subproceso CUDA) → render (Remotion/NVENC)** con caché incremental por escena y sin solapar nunca dos tareas de GPU. Exponer el comando CLI `python -m engine.cli render` que genere un MP4 completo `1080x1920` a `30 fps` a partir de un tema o storyboard JSON existente, y ejecutar la prueba de aceptación de Fase 1: 30 s de video completo, 3 veces seguidas sin OOM.

## Archivos que puede tocar
- `engine/src/engine/core/pipeline.py`
- `engine/src/engine/cli.py`
- `engine/tests/test_pipeline.py`
- `docs/phase-1-report.md`

## Contrato que debe respetar
- `contracts/storyboard.schema.json`
- `contracts/job.schema.json` (fases, estados, `max_oom_retries: 1`).
- `engine/core/pipeline.py` solo depende de los protocolos de `engine/core/interfaces.py` (inyección desde `cli.py`).
- Cero rutas fijas: salida y workspace en `LAINA_DATA_DIR`.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_pipeline.py -v
uv run python -m engine.cli render --storyboard ..\render\fixtures\demo-30s.json --repeat 3
```
Confirmar que se generan 3 archivos MP4 válidos (`1080x1920`, `30 fps`, ~30 s, con audio y subtítulos dinámicos) consecutivos sin errores OOM, y registrar tiempos y consumo pico de VRAM en `docs/phase-1-report.md`.

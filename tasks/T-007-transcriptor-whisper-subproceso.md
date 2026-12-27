---
id: T-007
titulo: Transcriptor faster-whisper en subproceso CUDA aislado
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar `engine/workers/whisper_worker.py` como subproceso efímero (sale al terminar para liberar el 100 % de la VRAM en Windows) y `FasterWhisperTranscriber` en `engine/providers/`. Configurar `large-v3-turbo` con `compute_type="int8_float16"`, `device="cuda"` y `word_timestamps=True`, cargando explícitamente los directorios DLL de `nvidia-cublas-cu12` y `nvidia-cudnn-cu12` en Windows antes de importar `faster_whisper`. Implementar la política de reintento único ante OOM usando un perfil más ligero (`medium`/`small` `int8` o `cpu` `int8`).

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/src/engine/workers/whisper_worker.py`
- `engine/src/engine/providers/transcriber_whisper.py`
- `engine/tests/test_transcriber_whisper.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`$defs.CaptionWord`: `word`, `startSec`, `endSec`, `confidence`).
- `contracts/job.schema.json` (`$defs.FallbackProfile`, `max_oom_retries: 1`).
- Protocolo `Transcriber` en `engine/core/interfaces.py`.
- Rutas de modelos gobernadas por `LAINA_MODELS_DIR` / `HF_HOME` (disco `D:` en este equipo).

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_transcriber_whisper.py -v
```
Confirmar que la invocación del worker ocurre en un subproceso separado, maneja el fallback de perfil ligero ante OOM simulado y devuelve timestamps palabra por palabra válidos.

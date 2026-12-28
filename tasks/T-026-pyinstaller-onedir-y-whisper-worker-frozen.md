---
id: T-026
titulo: Empaquetado PyInstaller onedir del motor y dispatch --whisper-worker
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Preparar el motor Python para compilarse como binario Windows en modo PyInstaller `onedir` (`laina-engine.exe` + `_internal/`) preservando el subproceso CUDA efímero de Whisper (ADR-004):

1. **Entrypoint unificado y dispatch `--whisper-worker`:**
   - Añadir dispatch en `engine/src/engine/api/server.py` (o entrypoint dedicado `engine/src/engine/entrypoint.py` invocado por PyInstaller): si recibe `--whisper-worker <request.json> <response.json>`, delegar directamente a `engine.workers.whisper_worker.main(...)` sin arrancar FastAPI/Uvicorn; en caso contrario, ejecutar `engine.api.server.main()`.
2. **Subproceso Whisper compatible con `sys.frozen`:**
   - En `engine/src/engine/providers/transcriber_whisper.py`: cuando `getattr(sys, "frozen", False)` sea `True`, invocar `[sys.executable, "--whisper-worker", str(request_path), str(response_path)]` con `CREATE_NO_WINDOW` en Windows; en desarrollo mantener `[sys.executable, "-m", "engine.workers.whisper_worker", ...]`.
   - En `engine/src/engine/workers/whisper_worker.py`: extender `register_cuda_dll_directories()` para registrar también `<sys._MEIPASS>/nvidia/cublas/bin`, `<sys._MEIPASS>/nvidia/cudnn/bin` y `<sys._MEIPASS>` en modo frozen.
3. **Configuración PyInstaller `onedir`:**
   - Añadir `pyinstaller` al grupo `dev` en `engine/pyproject.toml`.
   - Crear `engine/laina-engine.spec` en modo `onedir` (`name="laina-engine"`, `console=True` para stdout JSON handshake) recolectando:
     - Migraciones Alembic `src/engine/db/migrations` → `engine/db/migrations`.
     - Datos/binarios de `espeakng_loader` (`espeak-ng.dll` + `espeak-ng-data`), `kokoro_onnx`, `phonemizer`, `faster_whisper`, `ctranslate2`, `onnxruntime`, `nvidia.cublas` y `nvidia.cudnn`.
     - Hidden imports requeridos por Uvicorn, SQLAlchemy/SQLite, Alembic y `engine.workers.whisper_worker`.
4. **Pruebas unitarias:** verificar el comando generado por `FasterWhisperTranscriber` en modo normal vs `sys.frozen=True`, el dispatch `--whisper-worker` y `register_cuda_dll_directories()` con `sys._MEIPASS` simulado.

## Dependencias
- `T-025`.

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/laina-engine.spec`
- `engine/src/engine/entrypoint.py`
- `engine/src/engine/api/server.py`
- `engine/src/engine/providers/transcriber_whisper.py`
- `engine/src/engine/workers/whisper_worker.py`
- `engine/tests/**`

## Contrato que debe respetar
- `AGENTS.md` (Regla 3: subproceso Whisper CUDA efímero y registro de DLLs `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` antes de importar `faster_whisper`).
- `docs/architecture.md` §6, §7 y ADR-004.

## Criterios de aceptación
- `uv run pyinstaller --noconfirm --clean laina-engine.spec` genera `engine/dist/laina-engine/laina-engine.exe` + `_internal/` con las migraciones Alembic y DLLs de eSpeak-NG/ONNX/CUDA incluidas.
- El binario compilado arranca en `127.0.0.1:0` anunciando `{"event":"engine.listening",...}` y responde `200 OK` en `GET /health`.
- El modo `laina-engine.exe --whisper-worker <req> <res>` con `LAINA_WHISPER_FAKE=1` escribe `<res>` y termina con código `0`.
- `uv run pytest -q` pasa en verde.

## Comando de verificación
```powershell
cd engine
uv sync --group dev
uv run pytest -q
uv run pyinstaller --noconfirm --clean laina-engine.spec
```

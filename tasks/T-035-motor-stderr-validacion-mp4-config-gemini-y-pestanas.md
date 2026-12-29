---
id: T-035
titulo: "Motor y estabilidad: stderr en dev, validación de MP4/subtítulos, selector Gemini/rutas y pestañas Diagnóstico/Configuración"
estado: en_revision
prioridad: alta
creada: 2026-12-28
---

## Objetivo
Fortalecer la observabilidad, la estabilidad de artefactos y la experiencia de configuración local del motor cubriendo los puntos #8, #9, #10 y #11 del backlog post-Fase 4:

1. **Visibilidad de `stderr` al fallar el arranque del motor en dev (#8):**
   - Reforzar `app-desktop/src-tauri/src/engine_manager.rs` para garantizar captura fiable de las últimas líneas de `stderr` (siempre redactadas, sin exponer tokens ni claves) ante fallos de spawn, salida temprana del proceso o timeout de `/health` en modo desarrollo (`uv` / `.venv`), propagándolas en `EngineConnection.last_error`.
   - En la UI (`App.tsx` / `DiagnosticsModal.tsx`), mostrar el error en un bloque `<pre>` desplazable y copiable, acompañado de un botón **Reintentar arranque del motor** conectado a `restart_engine`.

2. **Validación de `.mp4` y subtítulos pendientes (#9):**
   - Verificar en `engine/src/engine/api/routes/projects.py` y `engine/src/engine/workers/job_worker.py` que `output_video_path` apunte a un archivo `.mp4` existente y no vacío dentro del workspace (evitando exponer rutas rotas o archivos de `0` bytes).
   - Manejar errores de carga/reproducción en `OutputVideoPanel.tsx` con un mensaje accionable.
   - Alinear la validación y el aviso de subtítulos pendientes antes y después de `transcribe` y `render` para que `SceneListPanel.tsx` indique sin ambigüedad cuándo faltan subtítulos o si una escena quedó sin texto transcrito.

3. **Selector de modelos Gemini y rutas (#10):**
   - En `DiagnosticsModal.tsx`, `config_store.rs` y `commands.rs`, añadir un selector asistido para `LAINA_GEMINI_MODEL` (lista de sugerencias configurable en `presets/` o config + entrada manual libre, sin fijar nombres deprecados en código).
   - Añadir campo editable para `LAINA_GEMINI_TIMEOUT_SEC` (validado `> 0`) y propagarlo al motor.
   - Incorporar selector nativo de carpetas (diálogo de directorio desde Tauri/Rust) para `LAINA_DATA_DIR`, `LAINA_MODELS_DIR` y `HF_HOME` con validación básica de ruta antes de guardar y reiniciar el motor.

4. **Separación de pestañas Diagnóstico vs. Configuración (#11):**
   - Dividir `DiagnosticsModal.tsx` en dos pestañas accesibles (`role="tablist"`):
     - **Diagnóstico:** estado `/health`, GPU/VRAM, 6 dependencias, bloque `stderr` del motor y reinicio.
     - **Configuración:** rutas locales, selector de modelo y timeout Gemini, y gestión de `GEMINI_API_KEY` en Windows Credential Manager (sin exponer nunca el valor guardado).
   - Permitir abrir directamente cualquiera de las dos pestañas desde `TopBar.tsx`.

## Dependencias
- `T-019` (host Rust Tauri, Job Object y ciclo de vida del motor).
- `T-021` (shell principal y `DiagnosticsModal`).
- `T-032` (`LAINA_GEMINI_TIMEOUT_SEC` y manejo de timeout en Gemini).

## Archivos que puede tocar
- `app-desktop/src-tauri/src/engine_manager.rs`
- `app-desktop/src-tauri/src/config_store.rs`
- `app-desktop/src-tauri/src/commands.rs`
- `app-desktop/src-tauri/src/lib.rs`
- `app-desktop/src-tauri/Cargo.toml`
- `engine/src/engine/api/routes/projects.py`
- `engine/src/engine/workers/job_worker.py`
- `engine/tests/test_api_projects_scenes.py`
- `engine/tests/test_job_worker.py`
- `app-desktop/src/App.tsx`
- `app-desktop/src/App.test.tsx`
- `app-desktop/src/components/TopBar.tsx`
- `app-desktop/src/features/diagnostics/**`
- `app-desktop/src/features/preview/OutputVideoPanel.tsx`
- `app-desktop/src/features/editor/SceneListPanel.tsx`
- `presets/**`
- `docs/architecture.md`

## Contrato que debe respetar
- `contracts/openapi.yaml` (`GET /health`, `Project`, `ErrorResponse`).
- `AGENTS.md`: regla 2 (cero rutas o claves fijas; `GEMINI_API_KEY` solo en entorno o Windows Credential Manager), regla 6 (UI solo habla con la API local), regla 7 (actualizar `docs/architecture.md`) y convención de `LAINA_GEMINI_MODEL` configurable.

## Criterios de aceptación
- Si el motor falla al arrancar en dev (spawn, salida temprana o timeout), `last_error` incluye las últimas líneas redactadas de `stderr` y la UI las muestra en `<pre>` copiable con botón **Reintentar arranque del motor**.
- El motor nunca publica ni marca como listo un `output_video_path` inexistente o de 0 bytes; `OutputVideoPanel` informa claramente si el `.mp4` falla al cargar y `SceneListPanel` distingue con precisión escenas con subtítulos pendientes o vacíos.
- En la pestaña **Configuración** se puede elegir o escribir `LAINA_GEMINI_MODEL`, ajustar `LAINA_GEMINI_TIMEOUT_SEC`, seleccionar carpetas nativas para `LAINA_DATA_DIR`/`LAINA_MODELS_DIR`/`HF_HOME` y gestionar `GEMINI_API_KEY` sin exponer secretos.
- **Diagnóstico** y **Configuración** están separadas en pestañas (`role="tablist"`) y son accesibles desde `TopBar`.
- `cargo test`, `uv run pytest` y `npm run typecheck` + `npm test -- --run` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop\src-tauri
cargo test

cd ..\..\engine
uv run pytest tests/test_api_projects_scenes.py tests/test_job_worker.py -v

cd ..\app-desktop
npm run typecheck
npm test -- --run
```

---
id: T-027
titulo: Resolución de rutas de producción en engine_manager.rs y lib.rs
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Asegurar que el host Rust (Tauri v2) lance el motor empaquetado desde `resource_dir()` en modo producción, propague las rutas de recursos/binarios sin romper `desktop-settings.json` ni Windows Credential Manager y mantenga el cierre limpio sin procesos huérfanos:

1. **Integración de `resource_dir()` en `app-desktop/src-tauri/src/lib.rs`:**
   - En `.setup(move |app| { ... })`, resolver `app.path().resource_dir()`, normalizar el prefijo extendido de Windows `\\?\` si aparece y pasarlo a `EngineManager` antes de llamar `start_in_background()`.
2. **Resolución de producción en `app-desktop/src-tauri/src/engine_manager.rs`:**
   - Almacenar `resource_dir: Mutex<Option<PathBuf>>` en `EngineManager` con setter `set_resource_dir`.
   - Actualizar `resolve_launch(...)` con precedencia estricta:
     1. `LAINA_ENGINE_BIN` (override explícito).
     2. `<resource_dir>/engine/laina-engine.exe` (modo producción empaquetado, `args = []`, `cwd = <resource_dir>/engine`).
     3. `LAINA_ENGINE_DIR` o descubrimiento relativo del repo (`engine/pyproject.toml` → `.venv` → `uv run`).
   - En `start_locked()`, cuando exista `<resource_dir>` en modo empaquetado (sin sobrescribir variables ya fijadas en el entorno padre):
     - Inyectar `LAINA_RESOURCES_DIR=<resource_dir>` (para que el motor encuentre `render/`, `presets/`, `remotion_browser` y `ffmpeg`).
     - Inyectar `LAINA_NODE_BIN=<resource_dir>\node\node.exe` si el archivo existe.
   - Mantener intacta la precedencia de `config_store.rs` para `LAINA_DATA_DIR`, `LAINA_MODELS_DIR` (`D:\LainaModels`), `HF_HOME`, `LAINA_GEMINI_MODEL` y `GEMINI_API_KEY` (Credential Manager).
   - Confirmar que el proceso empaquetado y sus subprocesos (`--whisper-worker`, `node.exe`, `chrome-headless-shell`, `ffmpeg.exe`) quedan bajo el `WindowsJobObject` con `KILL_ON_JOB_CLOSE` y se apagan limpiamente vía `POST /shutdown` + fallback `kill()`.
3. **Pruebas Rust:** añadir pruebas unitarias en `engine_manager.rs` para precedencia con `resource_dir`, normalización de `\\?\` e inyección de `LAINA_RESOURCES_DIR` / `LAINA_NODE_BIN`, y verificar `tests/engine_lifecycle.rs`.

## Dependencias
- `T-025`, `T-026`.

## Archivos que puede tocar
- `app-desktop/src-tauri/src/lib.rs`
- `app-desktop/src-tauri/src/engine_manager.rs`
- `app-desktop/src-tauri/tests/engine_lifecycle.rs`

## Contrato que debe respetar
- `AGENTS.md` (Regla 2: cero rutas fijas; Regla 6: frontera UI/API; cierre limpio con `WindowsJobObject` y `KILL_ON_JOB_CLOSE`).
- No modificar la UI ni añadir nuevas pantallas de configuración.

## Criterios de aceptación
- `resolve_launch` selecciona `<resource_dir>/engine/laina-engine.exe` cuando existe y no hay `LAINA_ENGINE_BIN`, y mantiene el fallback de desarrollo cuando `resource_dir` no tiene el binario.
- `LAINA_RESOURCES_DIR` y `LAINA_NODE_BIN` se inyectan al motor en modo empaquetado sin pisar overrides del entorno ni alterar `LAINA_DATA_DIR`/`LAINA_MODELS_DIR` de `desktop-settings.json`.
- El cierre normal y el cierre abrupto siguen dejando 0 procesos huérfanos.
- `cargo test -- --nocapture` en `app-desktop/src-tauri` pasa en verde.

## Comando de verificación
```powershell
cd app-desktop\src-tauri
cargo test -- --nocapture
```

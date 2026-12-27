---
id: T-019
titulo: "Host Rust Tauri: Windows Job Object y ciclo de vida del motor"
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar en `app-desktop/src-tauri/` la supervisión completa del motor Python desde Rust y los comandos IPC estrictamente acotados al sistema operativo:

1. **`job_object.rs`:** wrapper RAII `WindowsJobObject` usando `windows-sys` (`CreateJobObjectW`, `SetInformationJobObject` con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `AssignProcessToJobObject` vía `AsRawHandle`, `Drop` con `CloseHandle`). Stub no-op en plataformas no Windows.
2. **`config_store.rs`:** persistencia de rutas no secretas (`LAINA_DATA_DIR`, `LAINA_MODELS_DIR`, `HF_HOME`, `LAINA_GEMINI_MODEL`) en `%LOCALAPPDATA%\LainaStudio\desktop-settings.json` (resuelto dinámicamente, cero rutas fijas) y gestión opcional de `GEMINI_API_KEY` en **Windows Credential Manager** mediante `keyring` (`service = "LainaStudio"`, `user = "gemini_api_key"`). Precedencia estricta: **variable de entorno explícita del proceso padre > `desktop-settings.json` / Credential Manager > defaults del motor**.
3. **`engine_manager.rs`:**
   - Resolución sin rutas fijas: `LAINA_ENGINE_BIN` (hook para Fase 4) → `LAINA_ENGINE_DIR` o descubrimiento relativo del repo (`engine/.venv/Scripts/python.exe -m engine.api.server` si existe `.venv`, fallback `uv run --directory <engine_dir> python -m engine.api.server`).
   - Arranque con `CREATE_NO_WINDOW`, `LAINA_ENGINE_PORT=0` (salvo override) y `LAINA_SESSION_TOKEN` criptográfico de 32 bytes (nunca logueado).
   - Asignación inmediata del hijo al `WindowsJobObject`.
   - Lectura de `stdout` hasta `{"event":"engine.listening","host":"127.0.0.1","port":<n>}` (timeout 20 s) y sondeo `GET http://127.0.0.1:<n>/health` hasta `200 OK` (usando `reqwest` sin TLS innecesario).
   - Apagado ordenado en `RunEvent::ExitRequested` / `RunEvent::Exit`: `POST /shutdown` con `Authorization: Bearer`, espera de salida hasta 6 s, fallback `child.kill()` y `Drop` del `WindowsJobObject`.
4. **`commands.rs`:** comandos IPC `get_engine_connection`, `restart_engine`, `reveal_project_output(project_id, relative_path)` (validando contención estricta dentro de `<LAINA_DATA_DIR>/projects/<project_id>/output/` y ejecutando `explorer.exe /select,<ruta>`), `get_desktop_config` (solo booleano `has_gemini_api_key`, nunca el valor secreto) y `save_desktop_config`.
5. Pruebas unitarias en `cargo test` que verifiquen terminación real de un subproceso al soltar `WindowsJobObject`, parseo de `engine.listening`, precedencia de configuración y contención de rutas en `reveal_project_output`.

## Dependencias
- `T-018` (ejecutable en paralelo con `T-020`).

## Archivos que puede tocar
- `app-desktop/src-tauri/Cargo.toml`
- `app-desktop/src-tauri/Cargo.lock`
- `app-desktop/src-tauri/src/lib.rs`
- `app-desktop/src-tauri/src/main.rs`
- `app-desktop/src-tauri/src/job_object.rs`
- `app-desktop/src-tauri/src/config_store.rs`
- `app-desktop/src-tauri/src/engine_manager.rs`
- `app-desktop/src-tauri/src/commands.rs`
- `app-desktop/src-tauri/capabilities/default.json`

## Contrato que debe respetar
- `AGENTS.md` (Regla 2: cero rutas o claves fijas; Regla 6: Rust no accede a SQLite ni ejecuta lógica de dominio; cierre limpio en Windows con `KILL_ON_JOB_CLOSE`).
- Handshake `engine.listening` de `engine/src/engine/api/server.py`, `GET /health` y `POST /shutdown` de `contracts/openapi.yaml`.
- `docs/phase-3-architecture.md` §4.

## Criterios de aceptación
- `LAINA_SESSION_TOKEN` y `GEMINI_API_KEY` nunca se escriben en logs, `desktop-settings.json` ni `get_desktop_config`.
- Las pruebas `cargo test` confirman que un proceso hijo asignado a `WindowsJobObject` muere inmediatamente al liberar el Job Object.
- Las pruebas confirman el parseo de `engine.listening`, la precedencia `env > archivo/keyring > default` y el rechazo de path traversal en `reveal_project_output`.
- `cargo test` compila y pasa sin fallos en Windows.

## Comando de verificación
```powershell
cd app-desktop\src-tauri
cargo test -- --nocapture
```

---
id: T-025
titulo: Resolución de rutas de recursos y binarios en engine (dev vs producción)
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Eliminar la dependencia de la estructura del repositorio (`Path(__file__).resolve().parents[4]` / `[5]`) y del `PATH` del sistema en el motor Python para que funcione igual en desarrollo y empaquetado:

1. **Centralizar resolución en `engine/src/engine/paths.py`:**
   - `resources_root() -> Path`: orden `LAINA_RESOURCES_DIR` → carpeta padre del ejecutable si `getattr(sys, "frozen", False)` contiene `render/` y `presets/` → búsqueda ascendente desde `__file__` de `render/src/remotion/catalog.json`.
   - `resolve_node_executable() -> str | None`: `LAINA_NODE_BIN` → `<resources_root>/node/node.exe` si existe → `shutil.which("node")`.
   - `resolve_remotion_browser_executable() -> Path | None`: `LAINA_REMOTION_BROWSER_BIN` → `<resources_root>/render/node_modules/.remotion/chrome-headless-shell` → `<resources_root>/.remotion/chrome-headless-shell` → `%LOCALAPPDATA%\remotion\chrome-headless-shell`.
2. **Adoptar `paths.py` en los módulos existentes (cero `parents[4]`/`parents[5]`):**
   - `engine/src/engine/api/health.py`: `repo_root()`, `check_node()` (usando `resolve_node_executable()`), `_remotion_browser_candidates()` y `_ffmpeg_candidates()` (priorizando `<resources_root>/render/node_modules/@remotion/compositor-*/ffmpeg.exe` antes de `PATH`).
   - `engine/src/engine/api/routes/catalog.py`, `engine/src/engine/providers/script_gemini.py`, `engine/src/engine/providers/script_mock.py` y `engine/src/engine/providers/tts_kokoro.py` (`presets/voices.json`).
   - `engine/src/engine/providers/renderer_remotion.py`: resolver `render/` con `resources_root()`, usar `resolve_node_executable()` como default, fijar `cwd` en `<resources_root>/render` al lanzar Node y enviar `browserExecutable` opcional en `request.json` si `resolve_remotion_browser_executable()` lo encuentra.
3. **Soporte opcional de `browserExecutable` en `render/src/cli/render-video.ts`:**
   - Aceptar `browserExecutable?: string | null` en `RenderRequest` y pasarlo a `selectComposition` y `renderMedia` cuando esté informado (manteniendo el comportamiento actual si es `null`/omitido).
4. **Pruebas unitarias:** cubrir `paths.py`, `health.py` y `renderer_remotion.py` con variables `LAINA_RESOURCES_DIR`, `LAINA_NODE_BIN` y `LAINA_REMOTION_BROWSER_BIN` sobre directorios temporales.

## Dependencias
- `T-024`.

## Archivos que puede tocar
- `engine/src/engine/paths.py`
- `engine/src/engine/api/health.py`
- `engine/src/engine/api/routes/catalog.py`
- `engine/src/engine/providers/renderer_remotion.py`
- `engine/src/engine/providers/script_gemini.py`
- `engine/src/engine/providers/script_mock.py`
- `engine/src/engine/providers/tts_kokoro.py`
- `engine/tests/**`
- `render/src/cli/render-video.ts`

## Contrato que debe respetar
- `AGENTS.md` (Regla 1: `engine/core/` no importa proveedores; Regla 2: cero rutas fijas).
- `contracts/openapi.yaml` (`GET /health` y `GET /catalog`).

## Criterios de aceptación
- No quedan referencias frágiles a `parents[4]` o `parents[5]` en `engine/src/engine/`.
- Con `LAINA_RESOURCES_DIR` apuntando a un árbol temporal fuera del repo, `GET /health` y `GET /catalog` resuelven `catalog.json`, `presets/voices.json`, `node.exe`, `remotion_browser` y `ffmpeg.exe` sin depender del `PATH`.
- `RemotionRenderer` lanza Node con `cwd` en `render/` y respeta `LAINA_NODE_BIN` / `browserExecutable`.
- `uv run pytest -q` en `engine/` y `npm run typecheck` en `render/` pasan en verde.

## Comando de verificación
```powershell
cd engine
uv run pytest -q
cd ..\render
npm run typecheck
```

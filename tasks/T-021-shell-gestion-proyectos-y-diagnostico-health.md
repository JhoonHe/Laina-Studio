---
id: T-021
titulo: Shell principal, gestión de proyectos y diagnóstico /health
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Construir el shell de navegación principal, la gestión completa de proyectos y el modal de diagnóstico del motor en `app-desktop/src/`:

1. **Componentes base (`components/`):** `TopBar.tsx` (navegación Proyectos / Estudio, título y estado del proyecto activo, estado REST/WS, píldora de GPU `busy`/libre con VRAM si está disponible, botón **Diagnóstico**), `StatusBadge.tsx`, `ErrorBanner.tsx` y `ConfirmDialog.tsx`.
2. **Gestión de proyectos (`features/projects/`):**
   - `ProjectsView.tsx`: listado de proyectos (`GET /projects`), acceso al estudio, edición de ajustes y eliminación con confirmación (`DELETE /projects/{id}` mostrando mensaje claro ante `409 CONFLICT` si hay trabajo activo).
   - `CreateProjectModal.tsx`: creación de proyecto (`POST /projects`) con `topic`, `title` opcional, `stylePack` leído desde `GET /catalog`, `targetDurationSec` (`30–60 s`), `fps` (`30`/`60`) y voz seleccionada desde `presets/voices.json` (`kokoro` + `em_santa` por defecto, aviso explícito en `edge_tts`: *"solo pruebas o uso personal"*).
   - `ProjectSettingsModal.tsx`: edición de metadatos y configuración global (`PATCH /projects/{id}`), advirtiendo explícitamente que cambiar la voz invalidará el audio de las escenas afectadas.
3. **Diagnóstico y configuración local (`features/diagnostics/DiagnosticsModal.tsx`):**
   - Muestra estado en vivo de `GET /health` (`ok`/`degraded`, `data_dir_ready`, GPU y las 6 dependencias: `sqlite`, `kokoro_model`, `whisper_model`, `node`, `remotion_browser`, `ffmpeg` con su `detail` y `path`).
   - Cuando se ejecuta dentro de Tauri, muestra sección de configuración local conectada a `get_desktop_config` y `save_desktop_config` (`LAINA_DATA_DIR`, `LAINA_MODELS_DIR`, `HF_HOME`, `LAINA_GEMINI_MODEL`, y actualización/borrado opcional de `GEMINI_API_KEY` en Windows Credential Manager sin exponer el valor actual) más botón **Guardar y reiniciar motor** (`restart_engine`).
4. Conectar todo en `App.tsx` y `index.css`, y ampliar `App.test.tsx` con pruebas de creación/edición/eliminación (incluido `409`), advertencia de `edge_tts` y renderizado del diagnóstico `/health`.

## Dependencias
- `T-019`, `T-020`.

## Archivos que puede tocar
- `app-desktop/src/App.tsx`
- `app-desktop/src/index.css`
- `app-desktop/src/components/**`
- `app-desktop/src/features/projects/**`
- `app-desktop/src/features/diagnostics/**`
- `app-desktop/src/App.test.tsx`

## Contrato que debe respetar
- `contracts/openapi.yaml` (`GET /health`, `GET /catalog`, CRUD `/projects`, `ErrorResponse`).
- `presets/voices.json` (`kokoro` `em_santa` por defecto; `edge_tts` marcado como opcional de pruebas).
- `AGENTS.md` (nunca mostrar ni persistir `GEMINI_API_KEY` en texto plano en frontend; cero rutas fijas).
- `docs/phase-3-architecture.md` §5.6.

## Criterios de aceptación
- El usuario puede crear, abrir, configurar y eliminar proyectos desde la UI; `409 CONFLICT` se informa con mensaje legible.
- El selector de estilos refleja `GET /catalog` y el de voces refleja `presets/voices.json` con aviso visible para `edge_tts`.
- `DiagnosticsModal` refleja fielmente las 6 dependencias de `/health`, el estado GPU y permite gestionar rutas/clave + reiniciar motor en Tauri.
- `npm run typecheck` y `npm test -- --run` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run
```

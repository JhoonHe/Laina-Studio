---
id: T-024
titulo: Pruebas E2E de Fase 3, cierre sin huérfanos e informe
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Validar de extremo a extremo el criterio de aceptación de la **Fase 3** (`SPEC_Laina.md` §10: *"El flujo completo funciona desde la app"*) y cerrar la documentación de la fase:

1. **Prueba E2E Frontend ↔ Motor FastAPI real (`app-desktop/src/e2e/phase3Flow.test.tsx`):**
   - Levanta el servidor FastAPI real en `127.0.0.1:0` con `LAINA_DATA_DIR` temporal, `LAINA_SESSION_TOKEN` aislado y proveedores deterministas/mock (sin GPU ni red).
   - Recorre el flujo completo desde la interfaz: crear proyecto → generar guion → editar escena (con validación contra `catalog.json`) → verificar vista previa `Remotion Player` → regenerar una escena → completar render → recibir eventos reales por `/ws/events` → comprobar streaming HTTP `Range`/`206` de `output/video.mp4` y visualización en la pestaña **MP4 Final**.
2. **Prueba de ciclo de vida Rust ↔ Motor real (`app-desktop/src-tauri/tests/engine_lifecycle.rs`):**
   - Arranca el motor real bajo `WindowsJobObject`, valida el handshake `engine.listening` y `GET /health`.
   - Comprueba el apagado ordenado con `POST /shutdown` verificando persistencia WAL.
   - Comprueba el cierre abrupto soltando el `WindowsJobObject` y verificando **0 procesos huérfanos** del motor.
3. **Verificación integral y documentación:**
   - Ejecutar todas las suites de `engine/`, `render/`, `app-desktop/` y `app-desktop/src-tauri/`.
   - Redactar `docs/phase-3-report.md` con los resultados reales, arquitectura entregada y hallazgos.
   - Actualizar la tabla de fases de `project.md` y la referencia a Fase 3 en `docs/architecture.md`.

## Dependencias
- `T-023`.

## Archivos que puede tocar
- `app-desktop/src/e2e/phase3Flow.test.tsx`
- `app-desktop/src-tauri/tests/engine_lifecycle.rs`
- `docs/phase-3-report.md`
- `docs/architecture.md`
- `project.md`

## Contrato que debe respetar
- Criterio de aceptación de Fase 3 (`SPEC_Laina.md` §10).
- `contracts/openapi.yaml`, `contracts/storyboard.schema.json`, `contracts/job.schema.json`, `contracts/event.schema.json`.
- `AGENTS.md` (Regla 3, Regla 6, Regla 7 y cierre limpio `KILL_ON_JOB_CLOSE`).

## Criterios de aceptación
- El flujo completo desde la app hasta el MP4 final funciona contra el servidor FastAPI real con eventos WebSocket reales.
- El host Rust arranca el motor, realiza handshake `/health`, apaga limpiamente por `POST /shutdown` y no deja procesos huérfanos tras cierre abrupto.
- Cero regresiones en `engine/` (`192+` tests), `render/` (`typecheck`), `app-desktop/` (`typecheck`, `test`, `build`) y `app-desktop/src-tauri/` (`cargo test`).
- `docs/phase-3-report.md` documenta comandos ejecutados y salidas reales.

## Comando de verificación
```powershell
cd engine
uv run pytest -q
cd ..\render
npm run typecheck
cd ..\app-desktop
npm run typecheck
npm test -- --run
npm run build
cd src-tauri
cargo test -- --nocapture
```

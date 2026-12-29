---
id: T-039
titulo: "Fase Pro: timeline visual multipista, split/trim y escenas parciales/transiciones"
estado: pendiente
prioridad: media
creada: 2026-12-28
---

## Objetivo
Incorporar capacidades avanzadas de edición temporal en el estudio mediante un timeline multipista sincronizado con Remotion (#15, #16 y #17 del backlog post-Fase 4):

1. **Timeline visual multipista (#15):**
   - Crear `app-desktop/src/features/timeline/MultiTrackTimeline.tsx` con pistas independientes de **Escenas/Visuales**, **Voz/Audio** y **Subtítulos**.
   - Incluir zoom horizontal y cabezal (playhead) sincronizado bidireccionalmente con `playerRef` y `frameTimeline.ts`.

2. **Split y trim (#16):**
   - Permitir recortar (trim) la duración desde los bordes de los clips de escena respetando los límites del esquema (`1.0–30.0 s` por escena).
   - Implementar la operación **split** en la posición actual del cabezal, dividiendo una escena en dos con `order` recalculado e identificadores estables, persistida atómicamente vía API REST.

3. **Escenas parciales y transiciones (#17):**
   - Extender `contracts/storyboard.schema.json` y `render/src/remotion/catalog.json` con transiciones parametrizadas entre escenas (`none`, `cut`, `fade`, `slide-up`, `wipe` + `durationFrames`).
   - Implementar las transiciones en `render/src/remotion/templates/StoryboardVideo.tsx` estrictamente con `useCurrentFrame()` + `interpolate()` (`AGENTS.md` regla 4), manteniendo sincronía exacta con `frameTimeline.ts` y el mux de audio en `engine/src/engine/providers/renderer_remotion.py`.
   - Soportar vista previa y render de un rango parcial de escenas sin rehacer el video entero (`AGENTS.md` regla 5).
   - Regenerar tipos con `.\scripts\codegen.ps1` y actualizar `docs/architecture.md`.

## Dependencias
- `T-023` (vista previa Remotion Player y `frameTimeline`).
- `T-033` (panel inferior compacto y vista previa expandible).
- `T-038` (editor visual con `transform` y `animation`).

## Archivos que puede tocar
- `contracts/storyboard.schema.json`
- `contracts/openapi.yaml`
- `render/src/remotion/catalog.json`
- `render/src/remotion/templates/StoryboardVideo.tsx`
- `render/src/remotion/templates/types.ts`
- `render/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/src/engine/core/catalog_validator.py`
- `engine/src/engine/core/models/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/src/engine/api/routes/scenes.py`
- `engine/src/engine/providers/renderer_remotion.py`
- `engine/tests/test_api_projects_scenes.py`
- `engine/tests/test_renderer_remotion.py`
- `app-desktop/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/features/preview/**`
- `app-desktop/src/features/editor/**`
- `app-desktop/src/features/timeline/**`
- `docs/architecture.md`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` y `contracts/openapi.yaml`.
- `scripts/codegen.ps1` (nunca editar tipos generados a mano).
- `AGENTS.md`: regla 3 (VRAM secuencial en render NVENC), regla 4 (transiciones solo con `useCurrentFrame()`/`interpolate()`, cero transiciones CSS), regla 5 (repetibilidad por escena) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- `MultiTrackTimeline` muestra las tres pistas (Escenas, Audio, Subtítulos), permite zoom y mantiene el cabezal sincronizado bidireccionalmente con el Player.
- Las operaciones de trim y split actualizan el storyboard de forma atómica en SQLite + `storyboard.json` con `order` consistente y validación contra esquema y catálogo.
- Las transiciones parametrizadas funcionan en `StoryboardVideo.tsx` sin animaciones CSS y conservan alineación exacta entre `frameTimeline.ts`, el Player y el mux de audio en `renderer_remotion.py`.
- Se puede previsualizar/renderizar un rango parcial de escenas.
- `.\scripts\codegen.ps1`, pruebas de motor, `render` typecheck y `app-desktop` typecheck/tests pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_api_projects_scenes.py tests/test_renderer_remotion.py -v

cd ..\render
npm run typecheck

cd ..\app-desktop
npm run typecheck
npm test -- --run
```

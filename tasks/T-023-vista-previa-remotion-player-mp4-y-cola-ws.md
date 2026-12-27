---
id: T-023
titulo: Vista previa Remotion Player, MP4 final y panel de cola WS
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Integrar la vista previa en vivo compartiendo el código visual real de `render/src/remotion/`, la reproducción del MP4 final y el panel en tiempo real de la cola de trabajos:

1. **`features/preview/PreviewComposition.tsx`:**
   - Importa `StoryboardVideo` directamente desde `../../../render/src/remotion/templates/StoryboardVideo` (cero duplicación visual).
   - Calcula la duración de cada escena con la misma fórmula exacta `Math.max(1, Math.round(scene.durationSec * fps))`; la duración total del `<Player>` es la suma exacta de esos fotogramas redondeados.
   - Si `enableAudio` es `true`, monta un `<Sequence from={sceneFrom} durationInFrames={sceneDuration}><Audio src={buildMediaUrl(project.id, scene.audio.path)} /></Sequence>` para cada escena con audio persistido.
2. **`features/preview/PreviewPanel.tsx` y `OutputVideoPanel.tsx`:**
   - Envuelve `@remotion/player` (`1080×1920`, controles nativos, contenedor aislado sin `transition-*` ni animaciones CSS heredables sobre `StoryboardVideo`).
   - Modos **Video completo** (con salto automático `playerRef.current?.seekTo(sceneStartFrame)` al seleccionar una escena en `SceneListPanel`) y **Solo escena actual** (bucle opcional).
   - Aplica `draftScene` en tiempo real sobre el storyboard renderizado y muestra insignia **"Borrador sin guardar"** cuando hay cambios locales.
   - Toggle de audio y pestaña **MP4 Final** (disponible cuando `project.output_video_path` existe) con `<video controls src={buildMediaUrl(project.id, project.output_video_path) + '&v=' + encodeURIComponent(project.updated_at)} />` y botón **Abrir en Explorador** conectado a `reveal_project_output`.
3. **`features/jobs/JobQueuePanel.tsx` y `EventLogDrawer.tsx`:**
   - Muestra trabajo activo con barra `0–100%`, fase actual, `frame / total_frames`, `scene_id`, banner de `job.oom_retry` con `oom_fallback_profile`, botones **Cancelar** (`POST /jobs/{id}/cancel`) y **Reintentar** (`POST /jobs/{id}/retry`), historial de trabajos y log colapsable de eventos `/ws/events`.
4. Integrar ambos paneles en `ProjectStudioView.tsx` y añadir pruebas en `features/preview/` y `features/jobs/`.

## Dependencias
- `T-022`.

## Archivos que puede tocar
- `app-desktop/src/App.tsx`
- `app-desktop/src/features/editor/ProjectStudioView.tsx`
- `app-desktop/src/features/preview/**`
- `app-desktop/src/features/jobs/**`

## Contrato que debe respetar
- `AGENTS.md` (Regla 4: reutilizar `render/src/remotion/` sin animaciones/transiciones CSS sobre la composición; fuentes locales sin red).
- `contracts/job.schema.json`, `contracts/event.schema.json` y `GET /projects/{project_id}/media`.
- `docs/phase-3-architecture.md` §5.6 y §6.

## Criterios de aceptación
- `PreviewComposition` importa `StoryboardVideo` real desde `render/src/remotion/` y mantiene sincronía exacta de frames y audio por escena.
- El borrador local de `SceneEditorPanel` se refleja inmediatamente en la vista previa con insignia **"Borrador sin guardar"**.
- La pestaña **MP4 Final** reproduce el archivo servido con soporte `Range` y expone **Abrir en Explorador** en Tauri.
- `JobQueuePanel` muestra progreso en vivo, banner de `job.oom_retry`, y permite cancelar/reintentar trabajos correctamente.
- `npm run typecheck`, `npm test -- --run` y `npm run build` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run
npm run build
```

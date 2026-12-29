---
id: T-033
titulo: "UI/UX del estudio: progreso en botones por fase, logs en modal y vista previa expandible"
estado: en_revision
prioridad: alta
creada: 2026-12-28
---

## Objetivo
Mejorar la ergonomía y legibilidad del espacio de trabajo del estudio abordando los puntos #1, #2 y #3 del backlog post-Fase 4:

1. **Botones de acción por fase con `%` de progreso (#1):**
   - En `SceneListPanel.tsx` / `ProjectStudioView.tsx`, reflejar en vivo el progreso (`0–100%`) y el estado activo directamente sobre los botones de fase (`script`, `tts`, `transcribe`, `render`, `full_pipeline`) a partir de `state.jobs` y `state.jobProgressById`.
   - Mostrar una barra o relleno visual discreto dentro del botón activo (sin animaciones CSS que afecten al árbol de Remotion), indicando claramente qué fase está en curso, cuál está pendiente o si existe un error reciente.

2. **Logs de eventos en modal compactando la cola inferior (#2):**
   - Migrar `EventLogDrawer.tsx` a un modal centrado basado en `components/Modal.tsx`, añadiendo filtro por tipo de evento (p. ej. todos, trabajos, errores, heartbeat) y opción para inspeccionar/copiar el payload JSON completo de cada evento.
   - Compactar `JobQueuePanel.tsx` en un panel inferior resumido de baja altura que muestre el trabajo activo con su progreso, botones **Cancelar** / **Reintentar**, botón **Ver log de eventos** con contador total e historial de trabajos colapsable por defecto.

3. **Vista previa Remotion/MP4 en modal expandible (#3):**
   - Añadir un botón **Expandir** en `PreviewPanel.tsx` disponible tanto para la pestaña **Vista previa** (`@remotion/player`) como para **MP4 Final** (`OutputVideoPanel.tsx`).
   - El modal expandido debe mantener sincronizados el modo (`full` / `single`), el `draftScene`, el fotograma actual y el estado de audio, preservando el contenedor aislado sin `transition-*` ni animaciones CSS heredables sobre `StoryboardVideo` (`AGENTS.md` regla 4).

## Dependencias
- `T-023` (vista previa Remotion Player, MP4 final y panel de cola WS).
- `T-032` (corrección de estado `running` en `studioReducer.applyEvent`).

## Archivos que puede tocar
- `app-desktop/src/components/Modal.tsx`
- `app-desktop/src/features/editor/ProjectStudioView.tsx`
- `app-desktop/src/features/editor/SceneListPanel.tsx`
- `app-desktop/src/features/editor/ProjectStudioView.test.tsx`
- `app-desktop/src/features/jobs/JobQueuePanel.tsx`
- `app-desktop/src/features/jobs/JobQueuePanel.test.tsx`
- `app-desktop/src/features/jobs/EventLogDrawer.tsx`
- `app-desktop/src/features/jobs/EventLogDrawer.test.tsx`
- `app-desktop/src/features/preview/PreviewPanel.tsx`
- `app-desktop/src/features/preview/PreviewPanel.test.tsx`
- `app-desktop/src/features/preview/OutputVideoPanel.tsx`
- `app-desktop/src/features/preview/OutputVideoPanel.test.tsx`

## Contrato que debe respetar
- `contracts/job.schema.json` (estados `pending|running|done|failed|cancelled`, `progress`, `phase`, `oom_retried`, `error`).
- `contracts/event.schema.json` (tipos de evento, `seq`, `timestamp`, `payload`).
- `AGENTS.md`: regla 4 (cero transiciones ni animaciones CSS heredables sobre `StoryboardVideo`) y regla 6 (la UI solo habla con la API local).

## Criterios de aceptación
- Los botones por fase en `SceneListPanel` muestran el `%` de progreso (`0–100%`) y el estado activo en tiempo real desde `state.jobs` y `state.jobProgressById`.
- `EventLogDrawer` se renderiza como modal centrado reutilizando `Modal.tsx`, permite filtrar eventos y copiar/inspeccionar su JSON; `JobQueuePanel` ocupa menos altura vertical con el historial colapsado por defecto.
- Desde `PreviewPanel` se puede expandir tanto el Remotion Player como el reproductor MP4 en un modal amplio manteniendo modo, `draftScene`, frame actual y audio sin filtrar animaciones CSS hacia `StoryboardVideo`.
- `npm run typecheck`, las pruebas de `editor`/`jobs`/`preview` y `npm run build` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run src/features/editor src/features/jobs src/features/preview
npm run build
```

---
id: T-020
titulo: Cliente REST, WebSocket en tiempo real y store de estado
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar en `app-desktop/src/` la capa de comunicación exclusiva con la API local y el store reactivo de la interfaz, tipados estrictamente con `app-desktop/src/types/*.generated.ts`:

1. **`api/bridge.ts`:** detecta si se ejecuta dentro de Tauri (`'__TAURI_INTERNALS__' in window`) para obtener `{ base_url, ws_url, token, port, status, last_error }` vía `invoke('get_engine_connection')`; fuera de Tauri lee `import.meta.env.VITE_LAINA_ENGINE_URL` y `import.meta.env.VITE_LAINA_SESSION_TOKEN` (sin secretos ni puertos fijos), devolviendo un estado de error claro si faltan.
2. **`api/errors.ts` y `api/client.ts`:** cliente REST completo para todas las operaciones de `contracts/openapi.yaml` con cabecera `Authorization: Bearer <token>`, traducción de `ErrorResponse` a `ApiClientError(status, code, message, details)`, y helper `buildMediaUrl(projectId, relativePath)` con `?path=<enc>&token=<enc>`.
3. **`api/wsClient.ts`:** cliente WebSocket para `/ws/events?token=<enc>` con reconexión exponencial (`1 s → 2 s → 4 s → máx. 10 s`), seguimiento de `lastSeq` (descartando duplicados), manejo de `engine.heartbeat` y `engine.shutting_down`, y callback `onReconnect`.
4. **`state/studioReducer.ts` y `state/StudioContext.tsx`:** estado centralizado para `connection`, `health`, `catalog`, `projects`, `activeProject`, `jobs`, `events` (buffer acotado), `wsStatus` y `selectedSceneId`. Al recibir `job.scene_completed` o `job.completed`, o tras una reconexión WS, refresca automáticamente `GET /projects/{activeProjectId}`, `GET /jobs` y `GET /health`. Ante `job.oom_retry`, preserva el `fallback_profile` para mostrarlo en la UI.
5. Pruebas unitarias completas en `client.test.ts`, `wsClient.test.ts` y `studioReducer.test.ts`.

## Dependencias
- `T-018` (ejecutable en paralelo con `T-019`).

## Archivos que puede tocar
- `app-desktop/src/api/bridge.ts`
- `app-desktop/src/api/errors.ts`
- `app-desktop/src/api/client.ts`
- `app-desktop/src/api/wsClient.ts`
- `app-desktop/src/api/index.ts`
- `app-desktop/src/state/studioReducer.ts`
- `app-desktop/src/state/StudioContext.tsx`
- `app-desktop/src/api/client.test.ts`
- `app-desktop/src/api/wsClient.test.ts`
- `app-desktop/src/state/studioReducer.test.ts`

## Contrato que debe respetar
- `app-desktop/src/types/api.generated.ts`, `storyboard.generated.ts`, `job.generated.ts`, `event.generated.ts` (solo importados, nunca editados).
- `AGENTS.md` (Regla 6: la interfaz habla únicamente con la API local vía REST y WebSocket).
- `docs/phase-3-architecture.md` §5.4–§5.5.

## Criterios de aceptación
- Ningún endpoint ni secreto está fijado en código; todo proviene de `bridge.ts`.
- `client.ts` cubre las 14 operaciones HTTP de `contracts/openapi.yaml` (incluido `GET /projects/{id}/media` vía `buildMediaUrl`).
- `wsClient.ts` reconecta con backoff exponencial, detiene reintentos agresivos ante `engine.shutting_down` y notifica `onReconnect`.
- `studioReducer` maneja todos los `EventType` de `event.schema.json` y dispara refrescos ante `job.scene_completed` y `job.completed`.
- `npm run typecheck` y las pruebas unitarias de `src/api` y `src/state` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run src/api src/state
```

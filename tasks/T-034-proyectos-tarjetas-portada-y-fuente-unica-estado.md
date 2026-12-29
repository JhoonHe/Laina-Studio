---
id: T-034
titulo: "Proyectos: tarjetas con imagen de portada y fuente única de estado"
estado: pendiente
prioridad: alta
creada: 2026-12-28
---

## Objetivo
Rediseñar el listado de proyectos y eliminar cualquier desincronización de estado entre la barra superior y las tarjetas (#4 y #5 del backlog post-Fase 4):

1. **Rediseño en tarjetas con imagen de portada (#4):**
   - Renovar `ProjectsView.tsx` con tarjetas visuales que incluyan un área de portada en la parte superior.
   - Cuando el proyecto no tenga portada personalizada, mostrar una portada automática derivada de su Style Pack activo y del resumen de la primera escena (sin hex fijos fuera de tokens ni llamadas externas).
   - Permitir subir y eliminar una imagen de portada local persistida dentro del workspace (`<LAINA_DATA_DIR>/projects/<id>/cover.*`) y servida a través de `GET /projects/{project_id}/media`.
   - Añadir el campo opcional `cover_image_path` al DTO `Project` (y los endpoints necesarios para subir/eliminar portada) en `contracts/openapi.yaml`, persistirlo en SQLite (migración o `config_json`) y regenerar los tipos con `.\scripts\codegen.ps1`.

2. **Fix de fuente única de estado entre barra superior y tarjeta (#5):**
   - Corregir la desincronización detectada en `app-desktop/src/state/StudioContext.tsx` (`refresh()` despacha `ACTIVE_PROJECT_SET` sin actualizar `state.projects`) y en `app-desktop/src/state/studioReducer.ts` (`ACTIVE_PROJECT_SET` no actualiza la entrada correspondiente en `state.projects`).
   - Unificar la fuente de verdad (por ejemplo `state.projects` + `activeProjectId`, o sincronización atómica tipo upsert dentro de `ACTIVE_PROJECT_SET` y refresco de proyectos en `StudioContext.refresh()`) de modo que `TopBar.tsx` y `ProjectsView.tsx` reflejen siempre el mismo estado (`status`, `title`, `updated_at`, `output_video_path`) al instante.

## Dependencias
- `T-021` (shell principal, gestión de proyectos y `TopBar`).
- `T-032` (corrección de estado `running` en `studioReducer` e importación manual de guion).

## Archivos que puede tocar
- `contracts/openapi.yaml`
- `docs/architecture.md`
- `engine/src/engine/api/schemas.py`
- `engine/src/engine/api/routes/projects.py`
- `engine/src/engine/db/models.py`
- `engine/src/engine/db/repositories.py`
- `engine/src/engine/db/migrations/versions/**`
- `engine/tests/test_api_projects_scenes.py`
- `render/src/types/api.generated.ts` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/types/api.generated.ts` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/api/client.test.ts`
- `app-desktop/src/state/studioReducer.ts`
- `app-desktop/src/state/studioReducer.test.ts`
- `app-desktop/src/state/StudioContext.tsx`
- `app-desktop/src/components/TopBar.tsx`
- `app-desktop/src/features/projects/**`
- `app-desktop/src/App.tsx`
- `app-desktop/src/App.test.tsx`

## Contrato que debe respetar
- `contracts/openapi.yaml` (DTO `Project`, `GET /projects/{project_id}/media`, `ErrorResponse`).
- `scripts/codegen.ps1` (prohibido editar `*.generated.ts` a mano; modificar `contracts/` y regenerar).
- `AGENTS.md`: regla 2 (cero rutas fijas; todo dentro de `LAINA_DATA_DIR`), regla 6 (UI solo habla con la API local) y regla 7 (actualizar `docs/architecture.md` ante cambios de contrato/diseño).

## Criterios de aceptación
- `ProjectsView` muestra tarjetas con portada visual (portada automática basada en Style Pack/primera escena o imagen personalizada local) y permite subir/eliminar la portada desde la UI con validación de tipo/tamaño y sin path traversal.
- `cover_image_path` está definido en `contracts/openapi.yaml`, regenerado vía `scripts/codegen.ps1` y probado en API (`engine/tests/test_api_projects_scenes.py`).
- `TopBar` y la tarjeta del proyecto activo en `ProjectsView` muestran exactamente el mismo estado tras refrescos, eventos WS, ediciones o cambios de trabajo (cubierto por pruebas en `studioReducer.test.ts` y `App.test.tsx`).
- `.\scripts\codegen.ps1`, las pruebas de backend y las pruebas/typecheck de frontend pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_api_projects_scenes.py -v

cd ..\app-desktop
npm run typecheck
npm test -- --run src/state src/api src/App.test.tsx
```

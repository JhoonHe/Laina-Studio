---
id: T-013
titulo: Endpoints REST de proyectos y edición validada de escenas
estado: pendiente
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar los routers REST de proyectos (`GET /projects`, `POST /projects` `201`, `GET /projects/{project_id}`, `PATCH /projects/{project_id}`, `DELETE /projects/{project_id}` `204`, `POST /projects/{project_id}/script:generate` `202`) y de escenas (`GET /projects/{project_id}/scenes`, `PATCH /projects/{project_id}/scenes/{scene_id}`, `POST /projects/{project_id}/scenes/{scene_id}/regenerate` `202`) y registrarlos en `api/app.py`. Gestionar el workspace `<LAINA_DATA_DIR>/projects/<project_id>/`, validar `stylePack` y composiciones de escena con `CatalogValidator` (`422` `CATALOG_VALIDATION_ERROR`), invalidar `audio`/`actualDurationSec`/`captions` únicamente en las escenas afectadas cuando cambia `narration` o `voice` (persistiendo BD y `storyboard.json` de forma atómica), proteger con `409` cuando exista un trabajo activo (`pending`/`running`) y emitir `job.created` al encolar.

## Archivos que puede tocar
- `engine/src/engine/api/routes/projects.py`
- `engine/src/engine/api/routes/scenes.py`
- `engine/src/engine/api/app.py`
- `engine/tests/test_api_projects_scenes.py`

## Contrato que debe respetar
- `contracts/openapi.yaml` (tags `Projects` y `Scenes`: `Project`, `ProjectListResponse`, `CreateProjectRequest`, `UpdateProjectRequest`, `GenerateScriptRequest`, `SceneListResponse`, `UpdateSceneRequest`, `RegenerateSceneRequest`, `ErrorResponse`).
- `contracts/storyboard.schema.json` y `render/src/remotion/catalog.json`.
- `contracts/job.schema.json` y `contracts/event.schema.json` (`job.created`).
- `docs/phase-2-architecture.md` §4.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_api_projects_scenes.py -v
```
Confirmar CRUD completo de proyectos, creación/eliminación del workspace, rechazo `422` ante assets/tokens inválidos o colores `#hex`, invalidación incremental por escena al editar `narration` o `voice`, conflictos `409` con trabajo activo y encolado `202` con persistencia de `payload_json` para `script:generate` y `scenes/{id}/regenerate`.

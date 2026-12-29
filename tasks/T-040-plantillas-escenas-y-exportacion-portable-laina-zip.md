---
id: T-040
titulo: "Extras: plantillas/presets de escenas y exportación portable .laina/.zip"
estado: pendiente
prioridad: baja
creada: 2026-12-28
---

## Objetivo
Añadir reutilización de composiciones y portabilidad completa de proyectos entre equipos (#18 y #19 del backlog post-Fase 4):

1. **Plantillas/presets de escenas (#18):**
   - Definir presets base de composición de escena en `presets/scene-presets.json` y soportar presets personalizados del usuario en `<LAINA_DATA_DIR>/presets/scenes/`.
   - Exponer endpoints `GET /presets/scenes`, `POST /presets/scenes` y `DELETE /presets/scenes/{preset_id}` en `contracts/openapi.yaml`, validando siempre la composición contra `catalog.json`.
   - Integrar en `ProjectStudioView` / `SceneEditorPanel` acciones para guardar la composición actual como preset y aplicar un preset a la escena seleccionada.

2. **Exportación e importación de proyecto portable `.laina` / `.zip` (#19):**
   - Añadir `POST /projects/{project_id}:export` y `POST /projects:import` en `contracts/openapi.yaml` y regenerar tipos con `.\scripts\codegen.ps1`.
   - El archivo `.laina` (ZIP) debe contener `manifest.json` (`schema_version`), metadatos del proyecto, `storyboard.json`, audios WAV, imagen de portada si existe y los Style Packs personalizados referenciados, **sin secretos ni rutas absolutas**.
   - Al importar, aplicar protección estricta contra zip-slip / path traversal, validar el esquema y el catálogo visual, y crear un proyecto listo para editar y renderizar.
   - Integrar botones de **Exportar `.laina`** e **Importar `.laina`** en `ProjectsView.tsx` y `ProjectStudioView.tsx`.
   - Actualizar `docs/architecture.md` con el formato `.laina` y los endpoints de presets.

## Dependencias
- `T-034` (tarjetas de proyectos y soporte de portada local).
- `T-036` (Style Packs importables por `style.json`).

## Archivos que puede tocar
- `contracts/openapi.yaml`
- `docs/architecture.md`
- `presets/scene-presets.json`
- `engine/src/engine/api/routes/projects.py`
- `engine/src/engine/api/routes/presets.py`
- `engine/src/engine/api/app.py`
- `engine/src/engine/api/schemas.py`
- `engine/tests/test_api_projects_scenes.py`
- `render/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/features/projects/**`
- `app-desktop/src/features/editor/**`

## Contrato que debe respetar
- `contracts/openapi.yaml` y `contracts/storyboard.schema.json`.
- `scripts/codegen.ps1` (nunca editar tipos generados a mano).
- `AGENTS.md`: regla 2 (cero rutas absolutas ni secretos en `.laina`; datos en `LAINA_DATA_DIR`), regla 4 (validar composiciones y storyboards contra `catalog.json`), regla 6 (UI solo habla con la API local) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- Se pueden listar, crear, aplicar y eliminar presets de escena validados contra `catalog.json`.
- Exportar un proyecto produce un `.laina` válido con `manifest.json` (`schema_version`), `storyboard.json`, audios, portada y Style Packs referenciados, sin rutas absolutas ni claves.
- Importar un `.laina` válido reconstruye el proyecto completo; los paquetes corruptos, fuera de esquema o con rutas zip-slip son rechazados con error claro.
- `.\scripts\codegen.ps1`, pruebas de API y typecheck/pruebas de `app-desktop` pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_api_projects_scenes.py -v

cd ..\app-desktop
npm run typecheck
npm test -- --run
```

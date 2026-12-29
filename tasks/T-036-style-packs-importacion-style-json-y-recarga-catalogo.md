---
id: T-036
titulo: "Style Packs: importación por style.json y botón Validar / Recargar catálogo"
estado: en_revision
prioridad: media
creada: 2026-12-28
---

## Objetivo
Permitir extender los Style Packs de Laina Studio mediante paquetes locales (`style.json`) y recargar/validar el catálogo visual en caliente sin reiniciar el motor (#7 del backlog post-Fase 4):

1. **Contrato de `style.json` y endpoints de catálogo:**
   - Definir la estructura formal de `style.json` (con `schema_version`, metadatos `id`/`label`/`description`, tokens de color obligatorios `background`, `surface`, `ink`, `primary`, `accent`, `highlight`, `muted`, tipografías locales opcionales y mapa de assets/variantes compatibles).
   - Flexibilizar `StylePackId` en `contracts/storyboard.schema.json` para validar dinámicamente contra el catálogo activo en lugar de un enum cerrado de dos valores (`editorial`, `neobrutalism`).
   - Añadir `POST /catalog/reload` y `POST /catalog/style-packs:import` en `contracts/openapi.yaml` y regenerar los tipos con `.\scripts\codegen.ps1`.

2. **Carga combinada y validación segura en el motor:**
   - En `engine/src/engine/api/routes/catalog.py` y `engine/src/engine/core/catalog_validator.py`, fusionar el catálogo base (`render/src/remotion/catalog.json`) con packs de usuario ubicados en `<LAINA_DATA_DIR>/style-packs/<id>/style.json`.
   - Validar estrictamente cada paquete (esquema, tokens obligatorios, sin path traversal ni URLs/recursos externos) y devolver un informe estructurado de errores/advertencias al ejecutar `POST /catalog/reload`.

3. **Resolución dinámica en Remotion:**
   - Actualizar `render/src/remotion/templates/style-registry.ts` para resolver tokens de Style Packs importados dinámicamente con fallback seguro y manteniendo la prohibición de colores hex fijos en componentes (`AGENTS.md` regla 4).

4. **Interfaz de usuario:**
   - Añadir en el área de diagnóstico/configuración un botón **Validar / Recargar catálogo** y flujo para importar un paquete (`style.json` o `.zip`), actualizando `state.catalog` en vivo sin reiniciar el motor y mostrando errores de validación legibles.
   - Documentar el formato `style.json` y el flujo de recarga en `docs/architecture.md`.

## Dependencias
- `T-004` (interfaces core y `CatalogValidator`).
- `T-012` (API FastAPI y `GET /catalog`).
- `T-035` (separación de pestañas Diagnóstico vs. Configuración).

## Archivos que puede tocar
- `contracts/storyboard.schema.json`
- `contracts/openapi.yaml`
- `docs/architecture.md`
- `engine/src/engine/core/catalog_validator.py`
- `engine/src/engine/api/routes/catalog.py`
- `engine/src/engine/api/schemas.py`
- `engine/src/engine/core/models/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/tests/test_catalog_validator.py`
- `engine/tests/test_api_system.py`
- `render/src/remotion/templates/style-registry.ts`
- `render/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/features/diagnostics/**`
- `app-desktop/src/features/editor/catalog.ts`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (validación estricta 2020-12, `schema_version`, sin hex en `ColorToken`).
- `contracts/openapi.yaml` y `scripts/codegen.ps1` (nunca editar tipos generados a mano).
- `render/src/remotion/catalog.json`.
- `AGENTS.md`: regla 2 (packs de usuario en `LAINA_DATA_DIR`), regla 4 (tokens por nombre, fuentes locales, validar todo guion contra catálogo) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- Se puede importar un Style Pack válido (`style.json` / `.zip`) en `<LAINA_DATA_DIR>/style-packs/<id>/`, y los paquetes con tokens faltantes, path traversal o referencias externas se rechazan con error claro.
- `POST /catalog/reload` relee y valida el catálogo en vivo devolviendo estado detallado y el catálogo combinado; el botón **Validar / Recargar catálogo** actualiza `state.catalog` en la UI sin reiniciar el motor.
- `style-registry.ts` resuelve tokens de packs importados con fallback seguro y sin hex fijos.
- `.\scripts\codegen.ps1`, pruebas de motor y `typecheck`/pruebas de `render` y `app-desktop` pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_catalog_validator.py tests/test_api_system.py -v

cd ..\render
npm run typecheck

cd ..\app-desktop
npm run typecheck
npm test -- --run
```

---
id: T-038
titulo: "Editor visual: catálogo visual con animaciones y drag & drop (x, y, escala) en storyboard"
estado: pendiente
prioridad: media
creada: 2026-12-28
---

## Objetivo
Evolucionar el editor de composición desde formularios de texto a manipulación visual directa sobre el lienzo vertical (#13 y #14 del backlog post-Fase 4):

1. **Catálogo visual de assets/personajes con animaciones (#13):**
   - Crear `VisualAssetCatalog.tsx` con tarjetas y miniaturas locales para personajes, props, tarjetas gráficas y presets de pose/expresión/animación definidos en `render/src/remotion/catalog.json`.
   - Estilizar las vistas previas usando exclusivamente tokens de color del Style Pack activo (sin hex fijos ni recursos externos).

2. **Drag & drop con coordenadas `(x, y)` y escala en el storyboard (#14):**
   - Extender `contracts/storyboard.schema.json` con propiedades opcionales `transform` (`x`, `y`, `scale`) y `animation` parametrizada para personaje, `PropPlacement` y `CardSpec` (compatibles hacia atrás).
   - Actualizar `render/src/remotion/catalog.json`, `engine/src/engine/core/catalog_validator.py` y regenerar los tipos con `.\scripts\codegen.ps1`.
   - Renderizar `transform` y `animation` en `render/src/remotion/templates/VerticalExplainerTemplate.tsx` (y assets afectados) usando exclusivamente `useCurrentFrame()` (`AGENTS.md` regla 4, sin transiciones ni animaciones CSS).
   - Habilitar arrastre y escalado directo sobre la vista previa (con guías de zona segura `9:16` para `1080×1920`), sincronizado en tiempo real con `draftScene` en `app-desktop/src/features/editor/` y `features/preview/` y persistido al guardar la escena.
   - Documentar el esquema extendido en `docs/architecture.md`.

## Dependencias
- `T-022` (editor de guion, escenas y composición contra catálogo).
- `T-023` (vista previa Remotion Player y `draftScene`).
- `T-033` (vista previa expandible y UX del estudio).
- `T-036` (Style Packs dinámicos y recarga de catálogo).

## Archivos que puede tocar
- `contracts/storyboard.schema.json`
- `render/src/remotion/catalog.json`
- `render/src/remotion/templates/**`
- `render/src/remotion/assets/**`
- `render/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/src/engine/core/catalog_validator.py`
- `engine/src/engine/core/models/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/tests/test_catalog_validator.py`
- `app-desktop/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/features/editor/**`
- `app-desktop/src/features/preview/**`
- `docs/architecture.md`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (validación estricta 2020-12, `additionalProperties: false`, `schema_version`).
- `render/src/remotion/catalog.json` y `scripts/codegen.ps1`.
- `AGENTS.md`: regla 4 (animaciones solo con `useCurrentFrame()`, cero transiciones/animaciones CSS, colores solo por token, validar contra catálogo) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- `VisualAssetCatalog` muestra miniaturas locales de personajes, props, tarjetas y animaciones registradas en `catalog.json` con los tokens del Style Pack activo y permite asignarlos a la escena en un clic.
- `transform` (`x`, `y`, `scale`) y `animation` están definidos en `storyboard.schema.json`, validados por `CatalogValidator` y regenerados con `scripts/codegen.ps1`.
- Arrastrar y escalar elementos en el editor actualiza `draftScene` en vivo, muestra guías de zona segura `9:16`, se refleja exactamente igual en Remotion (`VerticalExplainerTemplate`) y se persiste al guardar.
- `.\scripts\codegen.ps1`, pruebas de `CatalogValidator`, `render` typecheck y pruebas de `editor`/`preview` pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_catalog_validator.py -v

cd ..\render
npm run typecheck

cd ..\app-desktop
npm run typecheck
npm test -- --run src/features/editor src/features/preview
```

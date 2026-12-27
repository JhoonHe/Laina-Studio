---
id: T-022
titulo: Editor de guion, escenas y composición validada por catálogo
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar el espacio de trabajo de estudio (`ProjectStudioView`) y el editor completo de guion, escenas y composición visual en `app-desktop/src/features/editor/`:

1. **`ProjectStudioView.tsx`:** layout de tres paneles preparado para recibir `PreviewPanel` (derecha) y `JobQueuePanel` (inferior) en `T-023`, manteniendo el borrador local de escena (`draftScene`) en estado para previsualización en vivo sin guardar.
2. **`SceneListPanel.tsx`:**
   - Estado sin storyboard: botones **Generar guion** (`POST /projects/{id}/script:generate` con instrucciones opcionales, estilo y duración objetivo) y **Ejecutar flujo completo** (`POST /jobs` `full_pipeline`).
   - Estado con storyboard: lista de escenas ordenadas por `order` con badges de estado de voz (`audio`) y subtítulos (`captions`), duración planificada vs `actualDurationSec`, indicador de escena con cambios sin guardar, y barra de acciones por fase (`script`, `tts`, `transcribe`, `render` / `full_pipeline`) deshabilitadas mientras exista un trabajo activo (`pending` o `running`).
3. **`SceneEditorPanel.tsx` + `CompositionFields.tsx`:**
   - Edición de `narration` (con aviso de invalidación de voz y subtítulos al cambiar), `onScreenText` y `durationSec` (`1.0–30.0`). Si `actualDurationSec > durationSec`, muestra advertencia y botón de 1 clic **Ajustar duración al audio** (acotado a `[1.0, 30.0]`).
   - Composición visual **100 % restringida a `GET /catalog`** (cero inputs de color hexadecimal libre): `stylePack`, `template`, `character` (permitiendo `null` si la plantilla lo admite), `angle`, `expression`, `pose`, `characterVariant`, `characterColorToken` (nombre de token del Style Pack activo con muestra visual), lista de `props` derivada dinámicamente de `template.slots`, y `card` opcional (`id`, `variant`, `color`, `headline`, `body`, `badge`).
   - Guardado vía `PATCH /projects/{id}/scenes/{scene_id}`, mostrando claramente errores `422 CATALOG_VALIDATION_ERROR` si el backend rechaza la composición.
   - Acción **Regenerar escena** (`POST /projects/{id}/scenes/{scene_id}/regenerate`) con checkboxes de pasos (`tts`, `transcribe`, `render`).
4. **`CaptionsViewer.tsx`:** visor de solo lectura de subtítulos palabra por palabra (`word`, `startSec`, `endSec`, `confidence` si existe).
5. Pruebas en `app-desktop/src/features/editor/` cubriendo generación de guion, edición de escena, restricción estricta a `catalog.json`, ajuste de duración a `actualDurationSec`, manejo de `422 CATALOG_VALIDATION_ERROR` y regeneración parcial.

## Dependencias
- `T-021`.

## Archivos que puede tocar
- `app-desktop/src/App.tsx`
- `app-desktop/src/features/editor/**`
- `app-desktop/src/state/StudioContext.tsx`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (límites de longitud, rangos `durationSec`, `ColorToken` sin hex fijos).
- `contracts/openapi.yaml` (`POST /script:generate`, `GET /scenes`, `PATCH /scenes/{scene_id}`, `POST /scenes/{scene_id}/regenerate`, `POST /jobs`).
- `render/src/remotion/catalog.json` (servido por `GET /catalog`).
- `docs/phase-3-architecture.md` §5.6 y §6.

## Criterios de aceptación
- No existe ningún campo libre que permita introducir IDs de assets o valores hexadecimales fuera de `GET /catalog`.
- Los cambios locales actualizan `draftScene` en vivo (para la vista previa de `T-023`) y se persisten con `PATCH` sin afectar otras escenas.
- El usuario puede lanzar `script:generate`, `full_pipeline`, fases individuales y `scenes/{id}/regenerate` con bloqueo correcto ante trabajos activos.
- `npm run typecheck` y `npm test -- --run src/features/editor` pasan en verde.

## Comando de verificación
```powershell
cd app-desktop
npm run typecheck
npm test -- --run src/features/editor
```

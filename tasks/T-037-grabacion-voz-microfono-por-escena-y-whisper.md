---
id: T-037
titulo: "Grabación de voz con micrófono por escena (MediaRecorder) y transcripción Whisper"
estado: pendiente
prioridad: media
creada: 2026-12-28
---

## Objetivo
Permitir grabar la locución real con micrófono escena por escena desde el editor usando `MediaRecorder` y alinearla directamente con subtítulos mediante Whisper (#12 del backlog post-Fase 4):

1. **Contrato y API de subida de audio:**
   - Extender `SceneAudio` en `contracts/storyboard.schema.json` con el campo opcional `source` (`"tts" | "recorded"`, compatible hacia atrás con audios ya persistidos).
   - Añadir `POST /projects/{project_id}/scenes/{scene_id}/audio:upload` en `contracts/openapi.yaml` (respuesta `Scene` o `Project`, errores `400`, `401`, `404`, `409`, `413`, `422`) y regenerar tipos con `.\scripts\codegen.ps1`.

2. **Normalización y transcripción en el motor:**
   - Aceptar audio grabado (`webm`, `ogg`, `wav`) validando formato y tamaño máximo.
   - Transcodificar localmente con FFmpeg empaquetado a WAV PCM mono 24 kHz en `<workspace>/audio/<scene_id>_recorded.wav` (sin depender de PATH global ni rutas fijas).
   - Medir `durationSec`, calcular `contentHash`, actualizar la escena atómicamente con `persist_storyboard_update` (`source: "recorded"`), invalidar los `captions` previos y permitir encolar de inmediato la transcripción de esa escena (`transcribe` vía subproceso CUDA Whisper, respetando la Regla 3 de VRAM y sin solapar tareas de GPU).

3. **Grabador en la UI:**
   - Crear `SceneVoiceRecorder.tsx` e integrarlo en `SceneEditorPanel.tsx` usando la API estándar `MediaRecorder`: botones **Grabar**, **Detener**, **Reproducir toma**, **Regrabar** y **Guardar y transcribir**.
   - Incluir contador de duración, indicador de nivel de entrada y mensajes claros ante permisos denegados o ausencia de micrófono.
   - Actualizar `docs/architecture.md` con el nuevo endpoint y flujo de audio grabado.

## Dependencias
- `T-007` (transcriptor Whisper en subproceso CUDA).
- `T-013` (CRUD de proyectos y escenas).
- `T-015` (pipeline por fases y worker recuperable).
- `T-022` (editor de guion y escenas).
- `T-033` (mejoras de UI/UX del estudio).

## Archivos que puede tocar
- `contracts/storyboard.schema.json`
- `contracts/openapi.yaml`
- `docs/architecture.md`
- `engine/src/engine/api/routes/scenes.py`
- `engine/src/engine/api/schemas.py`
- `engine/src/engine/core/models/**` (solo regenerado vía `scripts/codegen.ps1`)
- `engine/tests/test_api_projects_scenes.py`
- `render/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/types/**` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/features/editor/SceneEditorPanel.tsx`
- `app-desktop/src/features/editor/SceneVoiceRecorder.tsx`
- `app-desktop/src/features/editor/SceneVoiceRecorder.test.tsx`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`SceneAudio`, `CaptionWord`, `schema_version`).
- `contracts/openapi.yaml` y `scripts/codegen.ps1` (nunca editar tipos generados a mano).
- `AGENTS.md`: regla 1 (`engine/core/` no importa proveedores concretos), regla 2 (rutas dinámicas en `LAINA_DATA_DIR`), regla 3 (transcripción Whisper en subproceso CUDA sin solapar GPU), regla 5 (persistencia repetible por escena), regla 6 (UI solo habla con la API local) y regla 7 (actualizar `docs/architecture.md`).

## Criterios de aceptación
- `POST /projects/{project_id}/scenes/{scene_id}/audio:upload` valida tipo/tamaño, convierte el audio a WAV PCM mono 24 kHz con FFmpeg empaquetado, actualiza `SceneAudio` (`source: "recorded"`), invalida `captions` previos y rechaza con `409` si existe un trabajo activo.
- `SceneVoiceRecorder` permite grabar, detener, preescuchar, regrabar y enviar a guardar/transcribir la voz de la escena seleccionada, manejando con claridad permisos denegados o falta de dispositivo.
- La transcripción se ejecuta mediante el trabajo `transcribe` existente respetando el límite de 1 tarea GPU a la vez.
- `.\scripts\codegen.ps1`, pruebas de API y pruebas/typecheck de `app-desktop` pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_api_projects_scenes.py -v

cd ..\app-desktop
npm run typecheck
npm test -- --run src/features/editor
```

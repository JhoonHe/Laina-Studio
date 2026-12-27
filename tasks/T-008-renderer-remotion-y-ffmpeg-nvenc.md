---
id: T-008
titulo: Renderer Remotion v4 con soporte FFmpeg NVENC
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar el CLI Node `render/src/cli/render-video.ts` usando `@remotion/bundler` y `@remotion/renderer` (`bundle`, `selectComposition`, `renderMedia`) con `chromeMode: 'headless-shell'`, `codec: 'h264'`, `hardwareAcceleration: 'if-possible'` y `videoBitrate` (nunca `crf` cuando NVENC está activo), emitiendo progreso JSON por línea en stdout. Implementar `RemotionRenderer` en Python para invocar dicho CLI, parsear progreso y ejecutar un único reintento en software (`hardwareAcceleration: 'disable'`, concurrencia `1`) ante fallo NVENC/OOM.

## Archivos que puede tocar
- `render/package.json`
- `render/src/cli/render-video.ts`
- `engine/src/engine/providers/renderer_remotion.py`
- `engine/tests/test_renderer_remotion.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (input props compatibles con la composición Remotion).
- `contracts/job.schema.json` (`FallbackProfile`: `render_hardware_acceleration`, `render_concurrency`).
- Protocolo `Renderer` en `engine/core/interfaces.py`.
- Sin `crf` combinado con `hardwareAcceleration`.

## Comando de verificación
```powershell
cd render
npm run typecheck
cd ..\engine
uv run pytest tests/test_renderer_remotion.py -v
```
Confirmar que el CLI compila en TypeScript y que `RemotionRenderer` parsea el progreso JSON y aplica el fallback a software tras un error simulado de GPU/NVENC.

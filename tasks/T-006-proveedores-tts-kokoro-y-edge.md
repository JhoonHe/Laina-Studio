---
id: T-006
titulo: Proveedores TTS Kokoro local y Edge TTS opcional
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar `KokoroTTSProvider` (`kokoro-onnx` en CPU, usando `LAINA_MODELS_DIR` y la voz seleccionada en `presets/voices.json`) y `EdgeTTSProvider` (opcional en línea, documentado como solo pruebas/uso personal). Generar un archivo WAV de 24 kHz por escena, medir la duración exacta (`actualDurationSec`) y reutilizar el WAV existente si el `contentHash` de la escena no cambió.

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/src/engine/providers/tts_kokoro.py`
- `engine/src/engine/providers/tts_edge.py`
- `engine/tests/test_tts_providers.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`$defs.VoiceConfig`, `$defs.SceneAudio`, `actualDurationSec`).
- Protocolo `TTSProvider` en `engine/core/interfaces.py`.
- Kokoro corre exclusivamente en CPU (sin reservar VRAM).
- Caché incremental basada en `core/hashing.py`.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_tts_providers.py -v
```
Confirmar que las pruebas verifican medición de duración WAV, acierto de caché al repetir la misma escena y fallo claro cuando faltan los archivos del modelo en `LAINA_MODELS_DIR`.

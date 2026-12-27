---
id: T-002
titulo: Prueba y selección de voz en español con Kokoro local
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Validar la síntesis de voz en español en CPU usando `kokoro-onnx` (y verificando disponibilidad de `espeak-ng` en Windows como herramienta externa) con modelos almacenados en la ruta configurable `LAINA_MODELS_DIR` (disco `D:` en este equipo). Generar muestras WAV de 24 kHz de las voces en español (`ef_dora`, `em_alex`, `em_santa`) con un guion de prueba de 30–40 s, medir tiempo de síntesis y registrar la voz elegida en `presets/voices.json` y el análisis de calidad y licencias en `docs/voice-evaluation.md` (incluyendo recomendación de fallback a Piper TTS si la calidad no resulta aceptable).

## Archivos que puede tocar
- `presets/voices.json`
- `docs/voice-evaluation.md`
- `engine/scripts/test_kokoro_es.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`$defs.VoiceConfig`: `provider`, `voiceId`, `speed`).
- Ejecución estrictamente en CPU (0 MB de VRAM consumidos).
- Sin rutas absolutas fijas en código: leer `LAINA_MODELS_DIR` desde variables de entorno.
- No almacenar archivos de modelo ni audios `.wav` pesados dentro del repositorio Git.

## Comando de verificación
```powershell
$env:LAINA_MODELS_DIR = "D:\LainaModels"
uv run --with kokoro-onnx --with soundfile python engine/scripts/test_kokoro_es.py --out-dir "$env:TEMP\laina-voice-test"
```
Confirmar que se generan archivos `.wav` válidos a 24 kHz para las voces probadas y que `presets/voices.json` y `docs/voice-evaluation.md` documentan la voz elegida.

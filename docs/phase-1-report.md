# Informe de Fase 1 — Orquestador de pipeline por fases y CLI de prueba 3x

- **Tarea:** `T-009` — Orquestador de pipeline por fases y CLI de prueba 3x
- **Fecha:** 2026-12-26
- **Estado:** implementación completa; prueba de aceptación 3x **pendiente de ejecución** en entorno con GPU y modelos locales.

---

## 1. Resumen

Se implementó el orquestador `engine/core/pipeline.py`, que ejecuta de forma
**estrictamente secuencial** las fases del pipeline (guion → voz → transcripción →
render) sin solapar nunca dos tareas pesadas de GPU, con **caché incremental por
escena** y emisión de **eventos** conformes a `contracts/event.schema.json`.

Se expuso el comando `python -m engine.cli render` (composition root) que genera un
MP4 `1080x1920` a `30 fps` a partir de un **tema** (`--topic`) o de un **storyboard
JSON existente** (`--storyboard`), con repeticiones consecutivas (`--repeat`).

---

## 2. Archivos implementados

| Archivo | Responsabilidad |
| --- | --- |
| `engine/src/engine/core/pipeline.py` | Orquestador `Pipeline` + `PipelineResult` + errores de dominio. |
| `engine/src/engine/cli.py` | CLI `python -m engine.cli render` (composition root; inyecta proveedores). |
| `engine/tests/test_pipeline.py` | 13 pruebas unitarias con proveedores falsos (sin GPU, sin red). |
| `docs/phase-1-report.md` | Este informe. |

---

## 3. Diseño del pipeline

### 3.1 Fases (secuencia estricta y VRAM)

| # | Fase | Proveedor (protocolo) | GPU |
| --- | --- | --- | --- |
| 1 | `script` | `ScriptProvider` (Gemini o Mock) | — (HTTPS) |
| 2 | `tts` | `TTSProvider` (Kokoro ONNX, **CPU**) | 0 MB |
| 3 | `transcribe` | `Transcriber` (faster-whisper en **subproceso efímero CUDA**) | se libera al terminar |
| 4 | `render` | `Renderer` (Remotion/NVENC) | NVENC |

Cada fase se espera a que termine la anterior (`asynccontextmanager` `_phase`). La
voz corre en CPU y no reserva VRAM; la transcripción termina su subproceso al
acabar; el render usa NVENC. Por lo tanto **nunca coexisten dos cargas de GPU**.

### 3.2 Caché incremental por escena

- La **voz** reutiliza el WAV por `contentHash` (`hash_audio` de
  `engine/core/hashing.py`) mediante el nombre determinista `<sceneId>-<hash16>.wav`
  del proveedor TTS.
- La **transcripción** omite escenas que ya tienen `captions` poblados.
- El storyboard completo (con audio y subtítulos) se persiste en
  `<workspace>/storyboard.json` tras cada fase, permitiendo reanudar o regenerar
  solo las escenas modificadas.

### 3.3 Política de OOM

El **reintento único** con perfil ligero (`max_oom_retries = 1`) lo ejecutan los
proveedores (`FasterWhisperTranscriber` → `medium`/`small` `int8`/`cpu`;
`RemotionRenderer` → `hardwareAcceleration: 'disable'`, concurrencia `1`). El
orquestador detecta el fallo final de VRAM (`code == "OOM_ERROR"`), registra
`oom_retried` y el `oom_fallback_profile` del renderer, emite `job.oom_retry` y
`job.failed`, y propaga la excepción.

### 3.4 Eventos emitidos

`job.started` → `job.phase_changed` → `job.progress` → `job.scene_completed` →
`job.completed` (o `job.oom_retry` + `job.failed`). Cada evento se valida contra el
modelo generado de `contracts/event.schema.json`.

---

## 4. Verificación automática (resultado real)

```
cd engine
uv run pytest tests/test_pipeline.py -v   →  13 passed
uv run pytest -q                          →  101 passed (0 fallos)
```

Las 13 pruebas nuevas cubren: secuencia estricta de fases, omisión de generación al
recibir `storyboard`, persistencia de `storyboard.json`, caché de subtítulos,
eventos conformes al contrato, validación de argumentos, propagación de OOM,
validación contra `catalog.json`, pico de VRAM y cableado del CLI.

Además, un **smoke test del CLI** real (`python -m engine.cli render --storyboard
<demo>.json`) confirmó el flujo de eventos y el manejo limpio de errores (fallo
`TTS_MODEL_MISSING` con `job.failed` y código de salida 1 al no haber modelos).

---

## 5. Prueba de aceptación de Fase 1 (3x sin OOM)

### Estado: **PENDIENTE** — requiere entorno con GPU y modelos locales

Esta prueba no pudo ejecutarse en el entorno de desarrollo actual porque no están
disponibles los modelos de Kokoro/Whisper ni el toolchain de render
(Node + Remotion + headless-shell + FFmpeg NVENC). No es un fallo del código: es un
requisito de infraestructura.

### Requisitos de entorno

- `LAINA_MODELS_DIR` apuntando al directorio con `kokoro-v1.0.onnx`,
  `voices-v1.0.bin` y el modelo `large-v3-turbo` de faster-whisper.
- `HF_HOME` (opcional) para la caché de Hugging Face.
- `LAINA_DATA_DIR` (workspace de salida; por defecto `%LOCALAPPDATA%\LainaStudio`).
- Node + `npx remotion browser ensure` (headless-shell) y FFmpeg con `h264_nvenc`.
- GPU NVIDIA (RTX 3060 Ti, 8 GB) para transcripción CUDA y NVENC.
- Un storyboard de ~30 s (escenas que sumen ≈30 s) en
  `render/fixtures/demo-30s.json`.

### Comando

```powershell
cd engine
uv run pytest tests/test_pipeline.py -v
uv run python -m engine.cli render --storyboard ..\render\fixtures\demo-30s.json --repeat 3 --sample-vram
```

### Resultados esperados y registro

| Run | MP4 generado | Resolución | fps | Duración | Pico VRAM (MB) | Tiempo total | OOM |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `…/runs/<id>/run-001/output/video.mp4` | 1080×1920 | 30 | ~30 s | — | — | no |
| 2 | `…/runs/<id>/run-002/output/video.mp4` | 1080×1920 | 30 | ~30 s | — | — | no |
| 3 | `…/runs/<id>/run-003/output/video.mp4` | 1080×1920 | 30 | ~30 s | — | — | no |

> La tabla anterior debe completarse tras ejecutar la prueba en el equipo con GPU.
> El CLI imprime un resumen JSON final con `timings` y `peak_vram_mb` por run.

---

## 6. Hallazgos y limitaciones

1. **Fixture ausente:** la verificación referencia `render/fixtures/demo-30s.json`,
   que no existe y está **fuera de los archivos permitidos** por `T-009`. La prueba
   de aceptación puede ejecutarse igualmente con `--topic "<tema>" --mock-script`,
   o creando el fixture como un storyboard de ~30 s conforme a
   `contracts/storyboard.schema.json`.
2. **Pista de audio del MP4:** el CLI de render actual (`render/src/cli/render-video.ts`)
   renderiza el **visual** y los **subtítulos dinámicos palabra por palabra**, pero
   **no multiplexa** los WAV por escena en una pista de audio del MP4. Los WAV se
   generan como artefactos en `<workspace>/audio/`. El muxing de audio es un
   seguimiento pendiente fuera del alcance de `T-009` (archivo no editable en esta
   tarea).
3. **Duración de la demo mock:** `MockScriptProvider` genera 4 escenas × 10 s = 40 s
   (dentro del rango 30–60 s, pero no "~30 s"). Para el criterio exacto de 30 s se
   recomienda un fixture específico.

---

## 7. Contratos respetados

- `contracts/storyboard.schema.json` — modelos Pydantic generados, validación de
  storyboard y de subtítulos (`CaptionWord`).
- `contracts/job.schema.json` — fases (`JobPhase`), estados, `max_oom_retries = 1`
  y `FallbackProfile`.
- `contracts/event.schema.json` — eventos `Event`/`EventPayload`/`EventPhase`.
- `engine/core/pipeline.py` depende **solo** de los protocolos de
  `engine/core/interfaces.py`; los proveedores concretos se inyectan desde `cli.py`.
- **Cero rutas fijas:** salida y workspace bajo `LAINA_DATA_DIR`; catálogo y CLI
  resueltos relativos al checkout.

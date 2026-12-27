# Evaluación de voz en español con Kokoro local (T-002)

- **Fecha:** 2026-12-26
- **Tarea:** `T-002-prueba-voz-kokoro.md`
- **Alcance:** validación de `kokoro-onnx` en CPU para español y selección de la voz por defecto del MVP.
- **Estado:** aprobada; voz seleccionada **`em_santa`** (`provider: "kokoro"`, `speed: 1.0`).

## 1. Entorno y método

| Elemento | Valor verificado |
| --- | --- |
| SO / Python | Windows 11 (10.0.26300), Python 3.14.8 gestionado con `uv` |
| Paquetes de la prueba | `kokoro-onnx 0.7.0`, `onnxruntime 1.32.0`, `soundfile 0.14.0` |
| Proveedor ONNX activo | `CPUExecutionProvider` únicamente (la sesión se crea forzando CPU) |
| VRAM consumida por la voz | 0 MB (la RTX 3060 Ti no se usa en esta fase) |
| Modelos | `kokoro-v1.0.onnx` (325 532 387 bytes) y `voices-v1.0.bin` (28 214 398 bytes) en `LAINA_MODELS_DIR` (en este equipo, disco `D:`), fuera del repositorio Git |
| Guion de prueba | 96 palabras / 616 caracteres, `lang="es"`, `speed=1.0` (~36 s de locución) |
| Script | `engine/scripts/test_kokoro_es.py` |

Comando ejecutado:

```powershell
$env:LAINA_MODELS_DIR = "D:\LainaModels"
uv run --with kokoro-onnx --with soundfile python engine/scripts/test_kokoro_es.py --out-dir "$env:TEMP\laina-voice-test"
```

El script lee exclusivamente `LAINA_MODELS_DIR` (o `--models-dir`), no contiene rutas absolutas fijas, guarda los WAV y `report.json` en `--out-dir` (temporal, fuera del repo) y valida que cada archivo sea WAV mono PCM de 24 000 Hz.

## 2. Disponibilidad de `espeak-ng` en Windows

- **Binario externo `espeak-ng`:** no está instalado ni en `PATH` ni en `ESPEAK_NG_PATH` en este equipo (`external_espeak_ng_cli_available = false`).
- **Backend usado:** `espeakng-loader 0.2.4`, dependencia directa de `kokoro-onnx 0.7.0`, que empaqueta `espeak-ng.dll` y `espeak-ng-data` (incluye los idiomas `roa/es` y `roa/es-419`). La prueba funciona sin instalación aparte.
- **Si se requiere `espeak-ng` externo:** instalarlo en Windows (MSI oficial) y apuntar `PHONEMIZER_ESPEAK_LIBRARY` a su DLL (o usar `EspeakConfig` en el proveedor futuro). El script detecta el CLI en `PATH`/`ESPEAK_NG_PATH` y registra qué backend queda activo.
- **Nota de acento:** con `lang="es"` la fonemización aplica distinción peninsular (`corazón` → `kˌoɾaθˈon`). El backend incluye `es-419` (seseo, `kˌoɾasˈon`), disponible con `--lang es-419`; no se evaluó la calidad percibida de `es-419` en esta tarea.

## 3. Resultados medidos

| Voz | Género | Duración WAV | Muestreo | Tiempo de síntesis | RTF | Pico | RMS | WER ASR de control |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `ef_dora` | femenina | 36.005 s | 24 000 Hz mono PCM16 | 11.75 s | 0.326 | 0.795 | 0.0645 | 3.1 % |
| `em_alex` | masculina | 36.026 s | 24 000 Hz mono PCM16 | 11.50 s | 0.319 | 0.677 | 0.0702 | 4.2 % |
| **`em_santa`** | masculina | 35.791 s | 24 000 Hz mono PCM16 | 11.26 s | 0.315 | 0.815 | 0.0721 | 4.2 % |

- Los tres WAV quedan dentro del rango objetivo de 30–40 s, sin clipping (`clipping_frac = 0`), con nivel medio similar (~−23 dBFS) y sin componente DC apreciable (`|DC| < 0.0004`).
- **RTF ~0.32** en CPU: sintetizar 36 s tarda ~11.5 s, es decir, ~3.1× más rápido que tiempo real; el coste es prácticamente idéntico entre voces.
- **Control de inteligibilidad (complementario, no forma parte del pipeline):** se transcribieron los tres WAV en CPU con `faster-whisper small` (`int8`, `language=es`) y se calculó el WER por palabras contra el guion. Los únicos errores en `ef_dora` fueron `necesitas → necesita` y `Pruébalo → Prueba lo`; en `em_alex` los mismos; en `em_santa` además `las → a las` y `necesitas → necesitan`. No se detectaron omisiones ni palabras ininteligibles.
- **Escucha humana (prueba auditiva):** completada el 2026-12-26; **`em_santa`** fue la voz que sonó más natural, por lo que se elige como voz local por defecto. Las métricas objetivas de las tres voces son muy cercanas, de modo que la decisión final se apoya en la percepción auditiva.

## 4. Voz elegida

**`em_santa`** (`provider: "kokoro"`, `voiceId: "em_santa"`, `speed: 1.0`) queda registrada en `presets/voices.json`:

- Fue la voz más natural en la prueba auditiva humana (criterio decisivo).
- Métricas objetivas sólidas: menor RTF (0.315), duración estable (35.8 s) dentro del rango 30–40 s, sin clipping y WER de control 4.2 %.
- `ef_dora` (femenina, WER 3.1 %) y `em_alex` (masculina, pico 0.677) quedan como alternativas cercanas en `candidates`, no seleccionadas por defecto.

### 4.1. Mezclas de voces (voice blending) para Kokoro en CPU

`presets/voices.json` incluye el bloque `voice_blending` con perfiles locales adicionales, documentados como **no predeterminados** (`default: false`, `kind: "perfil_local_adicional"`). Se construyen combinando los estilos de `voices-v1.0.bin` con media ponderada (`get_voice_style` + `numpy`, pesos que suman 1.0) y pasando el vector resultante como `voice` a `kokoro-onnx` en CPU:

| Perfil | Composición | Género | Estado |
| --- | --- | --- | --- |
| `em_santa_70_em_alex_30` | 70 % `em_santa` + 30 % `em_alex` | masculina | perfil local adicional |
| `em_santa_80_ef_dora_20` | 80 % `em_santa` + 20 % `ef_dora` | mixta | perfil local adicional |

Estos perfiles no sustituyen a `em_santa` como voz por defecto; requieren evaluación auditiva propia antes de usarse en producción.

### 4.2. Voces opcionales para `edge-tts` (reutilizables en T-006)

`presets/voices.json` registra en `alternatives.edge_tts.optional_voices` el catálogo de voces opcionales en español para `edge-tts`, que sigue restringido a **solo pruebas o uso personal** (`default: false`):

| País | Locale | Voces |
| --- | --- | --- |
| Colombia | `es-CO` | `es-CO-SalomeNeural` (femenina), `es-CO-GonzaloNeural` (masculina) |
| México | `es-MX` | `es-MX-DaliaNeural` (femenina), `es-MX-JorgeNeural` (masculina) |
| España | `es-ES` | `es-ES-ElviraNeural` (femenina), `es-ES-AlvaroNeural` (masculina) |
| Argentina | `es-AR` | `es-AR-ElenaNeural` (femenina), `es-AR-TomasNeural` (masculina) |

## 5. Licencias y riesgos

| Componente | Licencia | Nota |
| --- | --- | --- |
| Kokoro-82M (pesos `kokoro-v1.0.onnx` / `voices-v1.0.bin`) | Apache-2.0 | Uso comercial permitido; datos de entrenamiento permisivos (atribuciones CC BY en la ficha oficial). |
| `kokoro-onnx` | MIT | Wrapper ONNX; no incluye PyTorch. |
| `onnxruntime` | MIT | Ejecución CPU; no instalar `onnxruntime-gpu` para esta fase. |
| `espeakng-loader` | MIT (wrapper) | Empaqueta `espeak-ng.dll` y datos bajo **GPLv3**. |
| `espeak-ng` | **GPLv3** | Herramienta de fonemización (también si se usa el binario/DLL empaquetado). |
| `phonemizer` | **GPLv3+** | Dependencia Python transitiva de `kokoro-onnx`; es un riesgo de licencia si se distribuye un `.exe` propietario. |
| `soundfile` / `numpy` | BSD-3 / BSD-3 | Solo herramientas de prueba/escritura WAV. |

**Riesgo de empaquetado:** aunque los pesos y el modelo son Apache-2.0/MIT, la cadena de fonemización (`phonemizer` + `espeak-ng`) es GPLv3+. Para uso interno no hay obligación de distribución; si en Fase 4 se distribuye el `.exe`, hay que aislar/empaquetar `espeak-ng` como componente separado con aviso de licencia o revisar la estrategia legal. `edge-tts` (LGPL-3.0, endpoint no oficial) queda descartado por defecto y solo para pruebas personales.

## 6. Fallback recomendado: Piper TTS

Si la escucha humana no considera aceptable la calidad de Kokoro en español, o si la GPLv3 de `phonemizer`/`espeak-ng` bloquea la distribución comercial, se recomienda como fallback local en CPU:

- **Motor:** `piper-tts` (ONNX Runtime CPU, 0 MB de VRAM, sin PyTorch), declarado MIT en la arquitectura; auditar en Fase 4 que la versión elegida y su fonemizador no arrastren GPLv3.
- **Voces:** `es_MX-ald-medium` (masculina, acento mexicano) o `es_ES-davefx-medium` (masculina, España); alternativa femenina `es_AR-daniela-high` del catálogo oficial `rhasspy/piper-voices`.
- **Activación:** mantener la interfaz `TTSProvider` y el contrato `VoiceConfig` (`provider`, `voiceId`, `speed`) para poder cambiar de motor sin tocar `engine/core/`; validar muestras de 30–40 s con el mismo guion y criterios antes de activarlo.

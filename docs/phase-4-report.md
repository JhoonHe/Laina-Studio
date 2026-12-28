# Informe de Fase 4 — Empaquetado Windows, instalador NSIS y verificación E2E

- **Tarea:** `T-031` — Verificación en aislamiento/PATH limpio, E2E, cierre y desinstalación
- **Fecha:** 2026-12-27
- **Estado:** `en_revision` (verificación parcial; E2E bloqueado por latencia/cuelgue de la API externa de Gemini)
- **Criterio de aceptación (`project.md`):** *«Funciona en un Windows limpio con sus dependencias, sin procesos huérfanos; tamaño medido»*.

---

## 1. Resumen

La Fase 4 deja empaquetado y compilado el instalador NSIS `Laina Studio_0.1.0_x64-setup.exe` (tareas `T-025` – `T-030`, todas `hecha`). En `T-031` se verificó con el paquete instalado fuera del repositorio:

- instalación per-user en `%LOCALAPPDATA%\Laina Studio\` con todos los recursos requeridos (`laina-studio.exe`, `engine\`, `render\`, `presets\`, `node\`);
- arranque aislado con `PATH` reducido a rutas base de Windows, sin Python/`uv`/Node global y sin variables `LAINA_*` en la sesión;
- `GET /health` con **6/6 dependencias en verde** y GPU RTX 3060 Ti detectada desde el motor instalado;
- `POST /shutdown` ordenado con código de salida `0` y **0 procesos huérfanos**;
- tamaños medidos del instalador, del staging de recursos y de la instalación efectiva.

**Bloqueo externo:** el flujo E2E completo desde el `.exe` instalado no pudo terminar porque el job de guion (`9d8deaf83f7744a9bb389e7eba13174a`) quedó atascado en `running`/`queued`/`progress=0` esperando a la API de Gemini en los intentos 1–3 (≈11 min 39 s en el primero; ≥3 min observados en los siguientes), sin emitir error. La UI solo recibió `engine.heartbeat`. Se documenta el hallazgo y la falta de timeout en `GeminiScriptProvider`; no se reintentó más el job.

---

## 2. Artefactos y tamaños medidos

### 2.1 Instalador

| Concepto | Valor medido |
| --- | --- |
| Archivo | `Laina Studio_0.1.0_x64-setup.exe` (en `C:\Temp\` y en `app-desktop\src-tauri\target\release\bundle\nsis\`) |
| Tamaño | **1 550,78 MB** (`1 626 107 024` bytes) |
| SHA-256 | `9944391F0DFCBD7A31888985CA1266AF410F9AA10D88CB97EAF6A3B8E08476A6` |

### 2.2 Desglose de `app-desktop/src-tauri/resources/` (staging)

| Carpeta | Tamaño | Archivos |
| --- | ---: | ---: |
| `engine/` | 2 093,57 MB | 1 066 |
| `render/` | 543,85 MB | 15 215 |
| `node/` | 87,45 MB | 1 (`node.exe`, v24.15.0) |
| `presets/` | ~4,9 KB (0,00 MB) | 1 (`voices.json`) |
| **Total staging** | **2 724,88 MB** | — |

### 2.3 Instalación efectiva (`%LOCALAPPDATA%\Laina Studio\`)

| Elemento | Tamaño |
| --- | ---: |
| `engine/` | 2 093,57 MB |
| `render/` | 543,85 MB |
| `node/` | 87,45 MB |
| `presets/` | ~4,9 KB |
| `laina-studio.exe` | 9,83 MB |
| `uninstall.exe` | 0,25 MB |
| **Total instalado** | **2 734,95 MB** |

Registro de desinstalación presente: `DisplayName = Laina Studio`, `DisplayVersion = 0.1.0`, `InstallLocation = "C:\Users\Jhon\AppData\Local\Laina Studio"`, `UninstallString = "...\uninstall.exe"`.

---

## 3. Resultados del checklist de `T-031`

| # | Punto del checklist | Resultado | Evidencia |
| --- | --- | --- | --- |
| 1 | Instalación fuera del repositorio | **OK** | Instalador copiado a `C:\Temp\` e instalado en `%LOCALAPPDATA%\Laina Studio\`; todos los archivos/carpetas requeridos existen. |
| 2 | Arranque aislado (`PATH` limpio) | **OK** | Lanzamiento del `.exe` instalado desde `C:\Windows\System32` con `PATH` solo de sistema (`system32`, `Windows`, `Wbem`, `WindowsPowerShell`, `OpenSSH`), sin variables `LAINA_*`/`GEMINI_API_KEY`/`HF_HOME` en la sesión; el host arrancó el motor instalado. `desktop-settings.json` mantiene `LAINA_MODELS_DIR = D:\LainaModels` y `LAINA_GEMINI_MODEL = gemini-4-hydrogen`; la credencial `gemini_api_key.LainaStudio` sigue presente en Windows Credential Manager. |
| 3 | Diagnóstico `/health` 6/6 | **OK** | Sonda con el `engine\laina-engine.exe` instalado, `PATH` limpio, recursos de la instalación y `LAINA_MODELS_DIR = D:\LainaModels` (ver §4). |
| 4 | Flujo E2E real completo desde el `.exe` | **BLOQUEADO** | Proyecto `Pulpos: maestros del camuflaje` (`f35c9f46df844bca97be113eb62e1874`) creado desde la app instalada; job de guion `9d8deaf83f7744a9bb389e7eba13174a` atascado en Gemini en 3 intentos. No se alcanzaron voz, transcripción, render, reproducción ni «Abrir en Explorador» desde el `.exe` instalado. |
| 5 | Cierre limpio y sin huérfanos | **PARCIAL** | Cierre limpio verificado: `CloseMainWindow` sobre `laina-studio.exe` → `laina-studio` y `laina-engine` terminaron solos y `Get-Process laina-studio,laina-engine,node,chrome-headless-shell` devolvió **0 procesos**. `POST /shutdown` del motor instalado terminó con código `0` y 0 huérfanos. El cierre forzado con `Stop-Process -Force` no se repitió en esta sesión para no volver a disparar el job; sigue cubierto por las pruebas de Job Object de `T-019`/`T-024` y por la interrupción externa observada (0 procesos, job persistido como `running` hasta el siguiente `recover_interrupted_jobs()`). |
| 6 | Desinstalación limpia | **PENDIENTE** | No ejecutada para conservar la app instalada de cara al reintento del E2E cuando Gemini responda. `uninstall.exe` está presente y los datos/modelos a preservar existen (`desktop-settings.json`, `kokoro-v1.0.onnx`, `voices-v1.0.bin`, caché Whisper, SQLite/proyectos). |
| 7 | Cierre documental de Fase 4 | **OK** | Este informe, `project.md` actualizado y `T-031` en `en_revision` con resumen final. |

---

## 4. Verificación de `/health` del motor instalado

Se lanzó `C:\Users\Jhon\AppData\Local\Laina Studio\engine\laina-engine.exe` en un proceso aislado con `PATH` de sistema, `LAINA_RESOURCES_DIR` apuntando a la instalación, `LAINA_NODE_BIN` al `node.exe` empaquetado, `LAINA_MODELS_DIR=D:\LainaModels` y `LAINA_DATA_DIR` en un directorio temporal vacío (para no despertar el job atascado de `%LOCALAPPDATA%\LainaStudio`). Resultado real:

- `status: "ok"`, `data_dir_ready: true`, `engine_version: "0.1.0"`, `schema_version: "1.0.0"`.
- GPU: `NVIDIA GeForce RTX 3060 Ti`, `vram_total_mb: 8192`, `vram_free_mb: 6083`, `busy: false`.
- `dependencies`:
  - `sqlite`: `available: true` (SQLite 3.55.0; en la app real la base es `%LOCALAPPDATA%\LainaStudio\laina.sqlite3`, verificado en disco).
  - `kokoro_model`: `available: true` → `D:\LainaModels\kokoro-v1.0.onnx`.
  - `whisper_model`: `available: true` → `D:\LainaModels\models--mobiuslabsgmbh--faster-whisper-large-v3-turbo\snapshots\0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf\model.bin`.
  - `node`: `available: true` → `%LOCALAPPDATA%\Laina Studio\node\node.exe` (v24.15.0).
  - `remotion_browser`: `available: true` → `%LOCALAPPDATA%\Laina Studio\render\node_modules\.remotion\chrome-headless-shell\158.0.8127.2-remotion-v3\win64\chrome-headless-shell-win64\chrome-headless-shell.exe`.
  - `ffmpeg`: `available: true` → `%LOCALAPPDATA%\Laina Studio\render\node_modules\@remotion\compositor-win32-x64-msvc\ffmpeg.exe`.

`POST /shutdown` respondió `{"accepted": true}` y el proceso terminó con código `0`; `Get-Process` posterior: **0 huérfanos**.

---

## 5. Hallazgo: cuelgue de Gemini y falta de timeout en `GeminiScriptProvider`

### 5.1 Comportamiento observado

Proyecto creado desde la UI instalada: `Pulpos: maestros del camuflaje` (`f35c9f46df844bca97be113eb62e1874`, `2026-12-28T02:33:58Z` / 21:33:58 local). Al pulsar **Generar guion** se creó el job `9d8deaf83f7744a9bb389e7eba13174a` (`type=script`, `payload.targetDurationSec=45`) a las `02:34:19Z`:

| Intento | Inicio (`started_at`) | Comportamiento observado |
| --- | --- | --- |
| 1 | ≈`02:34:20Z` | Sin avanzar ni fallar durante ≈11 min 39 s; al reiniciar la app (~`02:45:58Z`) `recover_interrupted_jobs()` lo devuelve a `pending` y sube `attempt` a 2. |
| 2 | `02:46:00Z` | Reanudado como `running`, `phase=queued`, `progress=0`, `error=null`; conexión TCP establecida a `172.217.115.4:443` (Google) mantenida desde el inicio; UI en `En ejecución` / `Fase: queued`; solo `engine.heartbeat`; ≥3 min sin cambio. |
| 3 | `02:49:48Z` | Nuevo arranque aislado de la app instalada con `PATH` limpio; el job vuelve a quedar `running`/`queued`/`progress=0` sin error. La instancia se interrumpió externamente; proceso y motor desaparecieron (0 huérfanos) y el registro SQLite quedó en `running` hasta el próximo arranque, donde `recover_interrupted_jobs()` lo recuperará. |

Ningún intento escribió error en `jobs.error_json` ni pasó de `phase=queued`. No se siguió reintentando el job en bucle.

Referencia histórica en el mismo equipo (no es E2E de la app instalada, ya que es anterior a la instalación de las 21:32 local): el proyecto `Los gatos te cuidan cuando duermes` (`f5959b48973d41a5bffbe5440a107477`) tiene un job de guion completado el `2026-12-27T19:21:04Z→19:21:12Z` (≈7,4 s) tras un fallo previo `SCRIPT_API_ERROR` HTTP 503 de Gemini, TTS Kokoro completado en ≈10,9 s (5 WAV) y render completado en ≈43,2 s. Su MP4 resultante mide `36 781 769` bytes, dura `45,000 s`, `1080x1920`, `30 fps`, H.264 y AAC 24 kHz mono. No incluyó job `transcribe`/subtítulos y no sustituye la verificación E2E desde el `.exe`.

### 5.2 Causa raíz en código

`engine/src/engine/providers/script_gemini.py` (`GeminiScriptProvider.generate`, líneas 331–368):

- crea el cliente con `genai.Client(api_key=self._api_key)` sin `http_options` de timeout;
- llama a `await client.aio.models.generate_content(...)` directamente, sin `asyncio.wait_for` ni timeout configurable;
- solo captura `genai_errors.APIError` y `Exception`, pero una petición TCP que queda colgada sin respuesta nunca lanza excepción, por lo que el job permanece `running` indefinidamente y el worker secuencial queda bloqueado.

Esto convierte una latencia o caída parcial de Gemini en un bloqueo permanente de la cola y de la UI (solo heartbeats), sin error accionable para el usuario.

### 5.3 Recomendación (fuera del alcance de archivos de `T-031`)

Añadir en una tarea de seguimiento a `engine/src/engine/providers/script_gemini.py`:

1. timeout configurable por entorno (p. ej. `LAINA_GEMINI_TIMEOUT_SEC`, con valor por defecto razonable de 60–120 s) pasado a `types.HttpOptions(timeout=...)` y/o envuelto con `asyncio.wait_for`;
2. mapear `asyncio.TimeoutError`/errores de timeout a `ScriptGenerationError` con código específico (o `SCRIPT_API_ERROR`) y `retriable=true`, para que el job pase a `failed` con mensaje claro en lugar de quedarse `running`;
3. prueba unitaria con cliente falso que no responde y timeout corto.

---

## 6. Verificación ejecutada en esta sesión

```powershell
# Cierre limpio de la app instalada (sin huérfanos)
(Get-Process laina-studio).CloseMainWindow()
Get-Process laina-studio, laina-engine, node, chrome-headless-shell -ErrorAction SilentlyContinue
# → 0 procesos tras la salida ordenada

# Preservación de datos/modelos
Test-Path "$env:LOCALAPPDATA\LainaStudio\desktop-settings.json"      # True
Test-Path "D:\LainaModels\kokoro-v1.0.onnx"                          # True
Test-Path "D:\LainaModels\voices-v1.0.bin"                           # True
```

La sonda de `/health` del §4 se ejecutó contra el `laina-engine.exe` instalado en entorno aislado y se cerró con `POST /shutdown` (`exit 0`, 0 huérfanos).

---

## 7. Pendientes para llevar `T-031` a `hecha`

1. Corregir/actualizar `GeminiScriptProvider` con timeout y error explícito (tarea de seguimiento), o reintentar cuando la API de Gemini responda con latencia normal.
2. Ejecutar el E2E completo desde el `.exe` instalado: proyecto → guion → Kokoro CPU → Whisper CUDA (`--whisper-worker`, liberación de VRAM) → Remotion/NVENC + mux AAC → reproducción del MP4 → «Abrir en Explorador».
3. Repetir cierre forzado (`Stop-Process -Force`) y verificar 0 huérfanos en la app instalada.
4. Ejecutar `uninstall.exe` y confirmar que elimina `%LOCALAPPDATA%\Laina Studio\` preservando `%LOCALAPPDATA%\LainaStudio\` (proyectos/SQLite/settings) y `D:\LainaModels`.

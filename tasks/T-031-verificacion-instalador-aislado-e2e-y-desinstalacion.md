---
id: T-031
titulo: Verificación en aislamiento/PATH limpio, E2E, cierre y desinstalación
estado: en_revision
prioridad: alta
creada: 2026-12-27
---

## Objetivo
Validar el instalador `.exe` generado en `T-030` fuera del repositorio y con un entorno aislado (`PATH` limpio), cubriendo el criterio de aceptación oficial de la **Fase 4** y cerrando su documentación:

1. **Instalación fuera del repo:**
   - Copiar únicamente `Laina Studio_0.1.0_x64-setup.exe` a `C:\Temp\` (fuera del repositorio) y ejecutar la instalación (`currentUser` en `%LOCALAPPDATA%\Laina Studio\`).
   - Confirmar presencia de `laina-studio.exe`, `engine\`, `render\`, `presets\` y `node\`.
2. **Arranque aislado (`PATH` limpio):**
   - Lanzar el `.exe` instalado con `PATH` reducido a rutas básicas de Windows (sin Python, `uv` ni Node global en `PATH`) y sin variables `LAINA_ENGINE_*` ni `LAINA_DATA_DIR` en la sesión.
   - Confirmar que carga `desktop-settings.json` (`%LOCALAPPDATA%\LainaStudio\desktop-settings.json`, `LAINA_MODELS_DIR = D:\LainaModels`) y `GEMINI_API_KEY` desde Windows Credential Manager.
3. **Diagnóstico `/health` 6/6 en verde:**
   - Verificar `available: true` y rutas efectivas para: `sqlite` (`%LOCALAPPDATA%\LainaStudio\laina.sqlite3`), `kokoro_model` (`D:\LainaModels\kokoro-v1.0.onnx`), `whisper_model` (`D:\LainaModels\...`), `node` (`%LOCALAPPDATA%\Laina Studio\node\node.exe`), `remotion_browser` y `ffmpeg` (`%LOCALAPPDATA%\Laina Studio\render\node_modules\...`).
4. **Flujo E2E real completo desde el `.exe` instalado:**
   - Crear proyecto → generar guion → sintetizar voz con Kokoro (CPU) → transcribir con Whisper (`--whisper-worker` en CUDA, comprobando liberación de VRAM al terminar) → renderizar MP4 con Remotion/NVENC + mux AAC → reproducir el MP4 final y probar "Abrir en Explorador".
5. **Cierre limpio y cierre abrupto sin huérfanos:**
   - Probar cierre normal de la ventana y cierre forzado de `laina-studio.exe` (Administrador de Tareas / `Stop-Process -Force`).
   - Verificar con `Get-Process laina-engine, node, chrome-headless-shell -ErrorAction SilentlyContinue` que quedan **0 procesos huérfanos**.
6. **Desinstalación limpia:**
   - Ejecutar el desinstalador de Windows y confirmar que elimina `%LOCALAPPDATA%\Laina Studio\` preservando `%LOCALAPPDATA%\LainaStudio\` (proyectos/SQLite/settings) y `D:\LainaModels`.
7. **Cierre documental de Fase 4:**
   - Redactar `docs/phase-4-report.md` con tamaños medidos, resultados del checklist y hallazgos.
   - Actualizar la fila de Fase 4 en `project.md` referenciando `T-025` – `T-031` y `docs/phase-4-report.md`.

## Dependencias
- `T-030`.

## Archivos que puede tocar
- `docs/phase-4-report.md`
- `project.md`

## Contrato que debe respetar
- Criterio de aceptación de Fase 4 (`project.md`): *"Funciona en un Windows limpio con sus dependencias, sin procesos huérfanos; tamaño medido"*.
- `AGENTS.md` (Regla 3 y cierre limpio `KILL_ON_JOB_CLOSE`).

## Criterios de aceptación
- El instalador `.exe` instala y ejecuta fuera del repo con `PATH` limpio y `GET /health` 6/6 en verde.
- Un video E2E completo (guion + Kokoro CPU + Whisper CUDA + Remotion NVENC + mux AAC) se genera y reproduce desde la app instalada.
- 0 procesos huérfanos tras cierre normal y cierre forzado.
- La desinstalación limpia la app sin borrar datos de usuario ni `D:\LainaModels`.
- `docs/phase-4-report.md` y `project.md` reflejan resultados reales y tamaños medidos.

## Comando de verificación
```powershell
# Verificación rápida de ausencia de procesos huérfanos tras cerrar o matar la app
Get-Process laina-engine, node, chrome-headless-shell -ErrorAction SilentlyContinue
# Verificar preservación de datos y modelos tras desinstalar
Test-Path "$env:LOCALAPPDATA\LainaStudio\desktop-settings.json"
Test-Path "D:\LainaModels\kokoro-v1.0.onnx"
```

## Resumen final de la Fase 4 (`T-031`, `en_revision`)

Informe completo: [`docs/phase-4-report.md`](../docs/phase-4-report.md). `project.md` actualizado con la fila de Fase 4 (`T-025` – `T-031`) y el enlace al informe.

**Verificado con el `.exe` instalado fuera del repo:**

- Instalación per-user en `%LOCALAPPDATA%\Laina Studio\` con `laina-studio.exe`, `engine\`, `render\`, `presets\` y `node\` (`node.exe` v24.15.0).
- Tamaños medidos: instalador `Laina Studio_0.1.0_x64-setup.exe` **1 550,78 MB** (`1 626 107 024` bytes, SHA-256 `9944391F0DFCBD7A31888985CA1266AF410F9AA10D88CB97EAF6A3B8E08476A6`); staging `resources/`: `engine/` 2 093,57 MB, `render/` 543,85 MB, `node/` 87,45 MB, `presets/` ~4,9 KB (total 2 724,88 MB); instalación efectiva **2 734,95 MB**.
- Arranque aislado con `PATH` reducido a rutas base de Windows, sin variables `LAINA_*`/`GEMINI_API_KEY`/`HF_HOME` en la sesión; `desktop-settings.json` (`LAINA_MODELS_DIR = D:\LainaModels`, `LAINA_GEMINI_MODEL = gemini-4-hydrogen`) y credencial `gemini_api_key.LainaStudio` presentes.
- `GET /health` del motor instalado en sonda aislada: `status=ok`, `data_dir_ready=true` y **6/6 dependencias en verde** (`sqlite`, `kokoro_model` en `D:\LainaModels\kokoro-v1.0.onnx`, `whisper_model` en `D:\LainaModels\...`, `node` empaquetado, `remotion_browser` y `ffmpeg` en `render\node_modules`); GPU RTX 3060 Ti (8192 MB).
- Cierre limpio: `CloseMainWindow` → app y motor terminan solos; `Get-Process laina-studio,laina-engine,node,chrome-headless-shell` → **0 procesos huérfanos**. `POST /shutdown` del motor → `exit 0`, 0 huérfanos. Comando de verificación del checklist: `Test-Path` de `desktop-settings.json` y `kokoro-v1.0.onnx` → `True`.

**Bloqueo externo (E2E no completado):**

- Proyecto `Pulpos: maestros del camuflaje` (`f35c9f46df844bca97be113eb62e1874`) creado desde la app instalada; job de guion `9d8deaf83f7744a9bb389e7eba13174a` atascado en `running`/`phase=queued`/`progress=0`/`error=null` en los intentos 1–3 (≈11 min 39 s en el primero; ≥3 min observados en los siguientes), manteniendo una conexión TCP abierta a `172.217.115.4:443` y emitiendo solo `engine.heartbeat`. `recover_interrupted_jobs()` sí lo retomó tras reiniciar (`attempt` 1→2→3), pero volvió a colgarse sin error.
- Causa: **latencia/cuelgue de la API externa de Gemini** y **falta de timeout en `GeminiScriptProvider.generate()`** (`engine/src/engine/providers/script_gemini.py`, líneas 331–368: `genai.Client` sin `http_options` de timeout y `await client.aio.models.generate_content(...)` sin `asyncio.wait_for`). Recomendación: timeout configurable por entorno + mapeo a `ScriptGenerationError` retriable y test con cliente que no responde.
- No se reintentó el job en bucle. No se alcanzaron Kokoro CPU, Whisper CUDA, render Remotion/NVENC, reproducción del MP4 ni «Abrir en Explorador» desde el `.exe` instalado. Tampoco se ejecutó la desinstalación (se conserva la instalación para el reintento) ni un cierre forzado adicional (cubierto por Job Object en `T-019`/`T-024`).
- `T-031` queda en `en_revision`; pendientes en §7 de `docs/phase-4-report.md` para pasar a `hecha`.

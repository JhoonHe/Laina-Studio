---
id: T-031
titulo: Verificación en aislamiento/PATH limpio, E2E, cierre y desinstalación
estado: pendiente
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

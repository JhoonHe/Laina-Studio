# AGENTS.md — Laina Studio

Guía operativa para agentes implementadores (OpenCode Go) y revisores. Máximo 1 página.

## Producto y prohibiciones
- **Laina Studio:** app de escritorio Windows (`.exe`) que genera videos verticales `1080x1920` a `30 fps` (`60` opcional), en español, de `30–60 s`.
- **Visuales 100 % HTML, CSS y SVG** como componentes React en `render/src/remotion/`. **Prohibido** usar ComfyUI o generación de imágenes/video con IA.
- **Fuera del MVP:** publicación en TikTok, n8n, generación IA de imágenes/video, multiusuario.
- **Contratos como fuente de verdad:** `contracts/` (JSON Schema 2020-12 + OpenAPI 3.1). Prohibido editar tipos generados a mano; modifica `contracts/` y regenera. Todo esquema lleva `schema_version`.

## Reglas de arquitectura inviolables
1. `engine/core/` no importa proveedores concretos (`engine/providers/`). Solo usa interfaces: `ScriptProvider`, `TTSProvider`, `Transcriber`, `Renderer`.
2. Cero rutas o claves fijas en código. Datos de usuario en `LAINA_DATA_DIR` (`%LOCALAPPDATA%` por defecto); modelos y cachés (`LAINA_MODELS_DIR`, `HF_HOME`) configurables (en este equipo, disco `D:`); claves en variables de entorno o Windows Credential Manager.
3. **VRAM (RTX 3060 Ti, 8 GB):** máximo 1 tarea pesada de GPU a la vez, estrictamente por fases: **voz (CPU) → transcripción (subproceso CUDA que termina al acabar) → render (Remotion/NVENC)**. Ante OOM: liberar memoria, 1 reintento con perfil más ligero y luego `failed` con mensaje claro.
4. **Remotion (`render/src/remotion/`):** animaciones solo en función de `useCurrentFrame()`. **Sin transiciones ni animaciones CSS.** Colores siempre por nombre de token del Style Pack activo (`editorial` / `neobrutalism`), nunca hex fijos. Fuentes y texturas locales. Validar todo guion contra `catalog.json`.
5. **Cola y repetibilidad:** la cola vive en SQLite (WAL) y sobrevive a reinicios. Cada paso es repetible por escena; regenerar una escena no rehace el video entero.
6. **Frontera UI/API:** la interfaz habla únicamente con la API local (`127.0.0.1:<puerto>`, token de sesión): REST para órdenes y WebSocket para progreso.
7. **Cambios de arquitectura:** prohibido cambiar diseño sin actualizar `docs/architecture.md`.

## Flujo de tareas (MarkBoard)
- Toma una sola tarea en `tasks/T-XXX-*.md` por sesión.
- Los archivos `tasks/*.md` usan las claves YAML obligatorias `id`, `titulo`, `estado` (`pendiente`, `en_curso`, `en_revision`, `hecha`), `prioridad` (`alta`, `media`, `baja`) y `creada` (`YYYY-MM-DD`).
- Actualiza `estado` en su frontmatter YAML: `pendiente` → `en_curso` → `en_revision` → `hecha`.
- Respeta estrictamente **Archivos que puede tocar** y **Contrato que debe respetar**.
- Ejecuta el **Comando de verificación** de la tarea antes de pasarla a `en_revision` o `hecha`.
- Si una decisión o versión no es viable, repórtalo con una alternativa concreta antes de improvisar.

## Mapa del repositorio
| Ruta | Responsabilidad |
| --- | --- |
| `project.md` | Ficha del proyecto para MarkBoard |
| `tasks/` | Tareas atómicas `T-XXX-*.md` (Fases 0 y 1 inicialmente) |
| `contracts/` | `storyboard.schema.json`, `job.schema.json`, `event.schema.json`, `openapi.yaml` |
| `docs/` | `architecture.md`, decisiones (ADR) y evaluaciones |
| `render/` | Proyecto Node + Remotion v4 (`src/remotion/`: `styles/`, `assets/`, `templates/`, `catalog.json`) |
| `engine/` | Backend Python 3.11 + `uv` (`api/`, `core/`, `providers/`, `workers/`, `db/`) |
| `app-desktop/` | Escritorio Tauri v2 (Rust + Job Object) + React/Vite/Tailwind + Remotion Player |
| `presets/` | Voces, estilos y ajustes por defecto |

## Convenciones rápidas
- **Modelos externos:** ID de modelo Gemini configurable vía `LAINA_GEMINI_MODEL` (no fijar nombres deprecados).
- **Remotion NVENC:** usar `hardwareAcceleration: 'if-possible'` + `videoBitrate` (nunca combinar con `crf`).
- **Windows CUDA:** en subproceso Whisper, registrar DLLs de `nvidia-cublas-cu12` y `nvidia-cudnn-cu12` antes de importar `faster_whisper`.
- **Cierre limpio en Windows:** Rust encapsula el motor en un Job Object con `KILL_ON_JOB_CLOSE`.

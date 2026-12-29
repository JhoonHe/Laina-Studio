# Arquitectura de Laina Studio

> **Única fuente de verdad de diseño.** Todo cambio de arquitectura debe reflejarse en este documento antes o durante su implementación. Basado en `SPEC_Laina.md` (sin ComfyUI ni generación de imágenes/video con IA).

## 1. Propósito y alcance del MVP

**Laina Studio** es una aplicación de escritorio para **Windows (`.exe`)** que transforma un tema en un video vertical **1080×1920 a 30 fps** (60 fps opcional), en español y de 30 a 60 segundos.

- **Flujo MVP:** tema → guion y escenas (editable) → voz → composición visual → subtítulos → vista previa → MP4.
- **Apartado visual:** 100 % **HTML, CSS y SVG reutilizable** en React/Remotion (`render/src/remotion/`), compartido entre vista previa y render final.
- **Fuera del MVP:** publicación en TikTok, n8n, generación de imágenes o video con IA, múltiples usuarios.
- **Hardware de referencia:** NVIDIA RTX 3060 Ti (8 GB VRAM). Máximo **una tarea pesada de GPU a la vez**.

## 2. Diagrama de arquitectura

```mermaid
flowchart TB
    subgraph Desktop["app-desktop/ (Tauri v2)"]
        UI["React + TypeScript + Vite + Tailwind\n+ Remotion Player"]
        Rust["Host Rust\nWindows Job Object (KILL_ON_JOB_CLOSE)\nPuerto dinámico + Token de sesión"]
    end

    subgraph Engine["engine/ (Python 3.11 + uv)"]
        API["api/ (FastAPI)\nREST + WebSocket /ws/events"]
        DB["db/ (SQLite WAL)\nSQLAlchemy 2 + Alembic\nCola persistente"]
        Core["core/\nPipeline por fases + Interfaces\nCatalogValidator + Caché por hash"]
        Providers["providers/\nGemini / Kokoro / Edge / Whisper / Remotion"]
    end

    subgraph Subprocesses["Subprocesos efímeros"]
        Whisper["workers/whisper_worker.py\nfaster-whisper (CUDA, int8_float16)"]
        NodeRender["render/ (Node + Remotion v4)\nHeadless Shell + FFmpeg (h264_nvenc)"]
    end

    Contracts["contracts/\nJSON Schema 2020-12 + OpenAPI 3.1"]
    RemotionAssets["render/src/remotion/\nStyle Packs, Assets SVG, Templates, catalog.json"]
    Storage["Almacenamiento configurable\nLAINA_DATA_DIR (%LOCALAPPDATA%)\nLAINA_MODELS_DIR / HF_HOME (disco D:)"]

    Rust -- "lanza y supervisa\n/health · /shutdown" --> API
    UI -- "REST Bearer + WS ?token=" --> API
    UI -. "importa componentes" .-> RemotionAssets
    API --> DB
    API --> Core
    Core --> DB
    Core -- "Protocolos" --> Providers
    Providers -- "spawn + exit (libera VRAM)" --> Whisper
    Providers -- "spawn Node" --> NodeRender
    NodeRender --> RemotionAssets
    Contracts -. "codegen Pydantic v2 / TS" .-> Engine
    Contracts -. "codegen TS" .-> Desktop
    Engine --> Storage
```

## 3. Estructura de carpetas e inversión de dependencias

```text
Laina Studio/
  project.md           Ficha del proyecto para MarkBoard
  AGENTS.md            Reglas operativas para agentes (máx. 1 página)
  tasks/               Tareas atómicas T-XXX-*.md (MarkBoard)
  contracts/           Única fuente de verdad (JSON Schema 2020-12 + OpenAPI 3.1)
  docs/                Arquitectura, decisiones (ADR) y evaluaciones
  presets/             Configuraciones de voces y perfiles de render
  render/              Proyecto Node + Remotion v4
    src/remotion/      Style Packs, assets SVG, templates y catalog.json
    src/cli/           Script de render invocando @remotion/bundler y @remotion/renderer
  engine/              Motor Python 3.11 gestionado con uv
    api/               Routers FastAPI, auth por token, WebSocket
    core/              Lógica de dominio, pipeline, interfaces y validadores
    providers/         Implementaciones concretas de proveedores externos/locales
    workers/           Subprocesos aislados (p. ej. whisper_worker.py)
    db/                Modelos SQLAlchemy 2, Alembic y cola SQLite WAL
  app-desktop/         Tauri v2 (Rust) + React + TypeScript + Vite + Tailwind + Remotion Player
```

### Regla de dependencia estricta en `engine/core/`

`engine/core/` **nunca** importa módulos de `engine/providers/`. Define protocolos (`typing.Protocol`) que los proveedores implementan e inyectan desde el composition root (`api/` o `cli.py`):

| Interfaz (`core/interfaces.py`) | Responsabilidad | Implementación inicial (`providers/`) |
| --- | --- | --- |
| `ScriptProvider` | Genera un `Storyboard` estructurado restringido a `catalog.json` | `GeminiScriptProvider` (`google-genai`), `MockScriptProvider` |
| `TTSProvider` | Sintetiza locución por escena en WAV 24 kHz y mide duración real | `KokoroTTSProvider` (`kokoro-onnx`, CPU), `EdgeTTSProvider` (opcional) |
| `Transcriber` | Genera timestamps palabra por palabra por escena en subproceso | `FasterWhisperTranscriber` (`faster-whisper`, CUDA) |
| `Renderer` | Compone y codifica el video final MP4 1080×1920 | `RemotionRenderer` (Node + Remotion v4 + FFmpeg NVENC) |

## 4. Contratos y generación de código

Todos los esquemas de `contracts/` utilizan **JSON Schema Draft 2020-12** u **OpenAPI 3.1.0**, llevan `schema_version` (`"1.0.0"`) y definen `additionalProperties: false` en objetos cerrados. Nunca se editan tipos generados manualmente.

- **Modelos Python (Pydantic v2):**
  ```bash
  datamodel-codegen \
    --input contracts/storyboard.schema.json \
    --input-file-type jsonschema \
    --output-model-type pydantic_v2.BaseModel \
    --target-python-version 3.11 \
    --use-annotated \
    --use-field-description \
    --output engine/core/models/storyboard.py
  ```
  (Repetir para `job.schema.json` y `event.schema.json`.)

- **Tipos TypeScript desde OpenAPI 3.1:**
  ```bash
  npx openapi-typescript contracts/openapi.yaml -o app-desktop/src/types/api.generated.d.ts
  ```

- **Tipos TypeScript desde JSON Schema:**
  ```bash
  npx json-schema-to-typescript contracts/storyboard.schema.json -o render/src/types/storyboard.generated.ts
  ```
  (Repetir para `job.schema.json` y `event.schema.json`.)

> **Nota sobre DTOs HTTP en FastAPI:** los esquemas de petición/respuesta en `engine/src/engine/api/schemas.py` **componen directamente** los modelos Pydantic v2 generados en `engine/src/engine/core/models/` (evitando la duplicación de clases y colisiones de enums que produce `datamodel-codegen` ante `$ref` externos en `contracts/openapi.yaml`). La conformidad exacta contra `openapi.yaml` se valida mediante pruebas automatizadas en Fase 2.

## 5. Sistema visual (Sección 13 del spec)

Todo lo visual vive en `render/src/remotion/` organizado como prefabs reutilizables compartidos entre el render headless y `Remotion Player`:

```text
render/src/remotion/
  styles/       editorial.ts, neobrutalism.ts
  assets/       characters/  props/  cards/
  templates/    Escenas que ensamblan personaje, props, tarjetas y subtítulos
  catalog.json  Registro canónico de assets, tokens, ángulos, poses y variantes
```

- **Style Packs con interfaz idéntica de tokens** (paleta, bordes, sombras, tipografía, textura):
  - `editorial` (02): crema y coral, sombras suaves, enfoque de divulgación moderna.
  - `neobrutalism` (04): amarillo y azul eléctrico, bordes negros de `4px`, sombras duras de `6px`.
- **Assets parametrizados:** propiedades `angle` (`front` | `side` | `3/4`), `color` (siempre nombre de token del Style Pack activo, **nunca** un valor `#hex` o RGB fijo), `variant`, `expression` y `pose`.
- **Catálogo único (`catalog.json`):** el prompt de Gemini solo expone IDs y valores del catálogo; `CatalogValidator` valida el storyboard antes de guardar o renderizar y rechaza cualquier referencia inexistente.
- **Subtítulos dinámicos:** sincronizados palabra por palabra usando los `CaptionWord` generados por `faster-whisper`.
- **Determinismo por fotograma:** toda animación se calcula exclusivamente con `useCurrentFrame()`. **Prohibido** usar animaciones o transiciones CSS para evitar parpadeos y divergencias entre vista previa y render final.
- **Recursos 100 % locales:** fuentes y texturas empaquetadas localmente; cero peticiones de red durante el render.

### Style Packs importables (`style.json`) y recarga en caliente

- **Formato `style.json` (contrato en `contracts/openapi.yaml`, `StylePackDocument`):**
  ```json
  {
    "schema_version": "1.0.0",
    "id": "mi_estilo",
    "label": "Mi estilo",
    "description": "Descripción breve del Style Pack.",
    "colors": {
      "background": "#F3EBDD",
      "surface": "#FFFBF4",
      "ink": "#2B2420",
      "primary": "#E85D4A",
      "accent": "#1E6E6A",
      "highlight": "#F2B84B",
      "muted": "#8E7F72"
    },
    "typography": {
      "headingFamily": "\"Fraunces\", Georgia, serif",
      "bodyFamily": "\"DM Sans\", \"Segoe UI\", sans-serif"
    },
    "assets": {
      "templates": ["vertical-explainer"],
      "characters": ["lumi"],
      "props": ["lightbulb", "megaphone"],
      "cards": ["headline-card"],
      "variants": {"lumi": ["classic", "hoodie"]}
    }
  }
  ```
  `schema_version`, `id`, `label`, `description` y `colors` (con exactamente los 7 tokens obligatorios `background`, `surface`, `ink`, `primary`, `accent`, `highlight`, `muted`) son obligatorios; `typography` y `assets` son opcionales. `id` debe ser un identificador seguro (`^[a-z][a-z0-9_-]{0,63}$`), no puede coincidir con un pack integrado y se valida dinámicamente contra el catálogo activo (`StylePackId` en `storyboard.schema.json` es un string con patrón). Se prohíben `url()`, URLs, `@import`, `data:`, path traversal (`..`, rutas absolutas o unidades) y cualquier recurso externo; las fuentes son pilas locales y los colores aceptan hex, `rgb/rgba`/`hsl/hsla` o nombre de color.
- **Almacenamiento y validación:** los paquetes de usuario viven en `<LAINA_DATA_DIR>/style-packs/<id>/style.json` (regla 2: nada de rutas fijas en código). `engine/src/engine/core/catalog_validator.py` fusiona el catálogo base (`render/src/remotion/catalog.json`) con los paquetes locales válidos y expone `validate_style_pack_document` / `build_combined_catalog`; un paquete inválido nunca tumba el motor y se reporta con `{path, message}`.
- **API local:** `GET /catalog` devuelve el catálogo combinado; `POST /catalog/reload` relee y valida base + packs en caliente devolviendo `CatalogReloadResponse` (`ok`, `catalog`, `errors`, `warnings`, `loadedStylePacks`); `POST /catalog/style-packs:import` acepta `application/json`, `multipart/form-data` (campo `file`) o un `.zip` con un único `style.json`, lo valida (incluida la ausencia de path traversal/entradas peligrosas en el ZIP) y lo persiste atómicamente; si es inválido responde `422 CATALOG_VALIDATION_ERROR` con detalle legible.
- **Remotion y UI:** `render/src/remotion/templates/style-registry.ts` mantiene `editorial`/`neobrutalism` y registra dinámicamente packs importados (`registerStylePack`, `registerStylePacksFromCatalog`) con fallback seguro a `editorial` si faltan tokens o el id es desconocido; las plantillas siguen consumiendo exclusivamente `var(--color-<token>)`, sin hex fijos. En `app-desktop`, el área de diagnóstico/configuración (`StylePackCatalogPanel` dentro de `DiagnosticsModal`) ofrece **Validar / Recargar catálogo** e importación de `style.json`/`.zip`; al responder, la UI hace `CATALOG_SET` sobre `state.catalog` sin reiniciar el motor y muestra errores/advertencias legibles.

## 6. Pipeline por fases, gestión de VRAM y caché incremental

En una RTX 3060 Ti (8 GB VRAM) nunca coexisten dos cargas pesadas de GPU:

1. **Guion (`script`):** llamada HTTPS a Gemini Flash con salida estructurada (`google-genai`, `response_mime_type="application/json"`, `response_schema`) y modelo definido en `LAINA_GEMINI_MODEL`. La petición está acotada por `LAINA_GEMINI_TIMEOUT_SEC` (`http_options=types.HttpOptions(timeout=<ms>)` y `asyncio.wait_for`); si se agota, lanza `ScriptGenerationError` con código `SCRIPT_TIMEOUT` (sin exponer `GEMINI_API_KEY`), el `JobWorker` lo traduce a `JobError` con `retriable: true` y el trabajo pasa a `failed`. Validación inmediata contra `catalog.json`.
2. **Voz (`tts`):** ejecución en **CPU** mediante `kokoro-onnx` (24 kHz WAV por escena). Cero consumo de VRAM. Se mide `actualDurationSec` real de cada audio.
3. **Transcripción (`transcribe`):** se lanza `engine/workers/whisper_worker.py` como **subproceso efímero**. Carga `faster-whisper` (`large-v3-turbo`, `compute_type="int8_float16"`, `device="cuda"`, `word_timestamps=True`), escribe los subtítulos JSON y **termina**, garantizando la liberación del 100 % de la VRAM en Windows.
4. **Render (`render`):** se invoca el CLI Node (`@remotion/bundler` → `selectComposition` → `renderMedia`) con `chromeMode: 'headless-shell'`, `codec: 'h264'`, `hardwareAcceleration: 'if-possible'` y `videoBitrate` (sin `crf`, ya que Remotion prohíbe combinar `crf` con NVENC). El render visual se hace sin audio (`muted`); al terminar, el propio CLI multiplexa la pista de locución desde los WAV por escena (`scene.audio.path`, relativo al workspace e incluyendo `audio/`, p. ej. `audio/escena-01-<hash>.wav`) con el binario FFmpeg empaquetado en `@remotion/renderer` (`adelay` + `amix` + `apad` + `atrim`, codificación AAC), quedando un único MP4 `1080×1920` con audio y subtítulos.

### Política de OOM y reintento único

- Cada trabajo permite como máximo `max_oom_retries = 1`.
- Ante un error de memoria (OOM CUDA, fallo de `h264_nvenc` o agotamiento de RAM):
  1. Termina el subproceso y espera liberación de recursos.
  2. Registra `oom_retried = true`, guarda `oom_fallback_profile` y emite evento `job.oom_retry`.
  3. Reintenta **una sola vez** con perfil ligero:
     - En `transcribe`: `medium` o `small` con `int8` (y fallback final a `cpu` + `int8`).
     - En `render`: `hardwareAcceleration: 'disable'` (codificación por software `libx264`) y concurrencia reducida (`1`).
  4. Si el segundo intento falla, marca el trabajo como `failed` con código y mensaje claros para el usuario.

### Caché incremental por escena

Cada escena calcula un `contentHash` (SHA-256) de sus entradas relevantes:
- **Audio:** hash de `(narration, provider, voiceId, speed)`.
- **Subtítulos:** hash de `(audio.contentHash, whisper_model)`.
- **Edición o regeneración de una escena:** solo invalida y regenera los artefactos de las escenas modificadas; el resto se reutiliza sin rehacer el trabajo previo.

## 7. Cola persistente y ciclo de vida de procesos en Windows

> **Diseño detallado de Fase 2:** ver [`docs/phase-2-architecture.md`](./phase-2-architecture.md) para el esquema SQLite WAL, migraciones Alembic, contratos de endpoints FastAPI, `EventBus`/WebSocket `/ws/events` y recuperación del worker tras reinicio.
>
> **Diseño detallado y cierre de Fase 3:** ver [`docs/phase-3-architecture.md`](./phase-3-architecture.md) y [`docs/phase-3-report.md`](./phase-3-report.md) para la aplicación de escritorio Tauri v2 + React/Remotion Player en `app-desktop/`, conectada exclusivamente a la API local, con E2E del flujo completo contra el motor FastAPI real, streaming `Range`/`206` del MP4 y verificación de cierre limpio sin procesos huérfanos mediante `WindowsJobObject` (`KILL_ON_JOB_CLOSE`).

- **Cola en SQLite (WAL):** SQLAlchemy 2 + Alembic. Al arrancar, cualquier trabajo en estado `running` huérfano por cierre abrupto se devuelve a `pending` (o se retoma desde la última fase con artefactos válidos).
- **Supervisión desde Tauri v2 (Rust):**
  - El proceso padre Rust crea un **Windows Job Object** con `CreateJobObjectW`, aplica `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` con `SetInformationJobObject` (crate `windows-sys` o `windows`) y asigna el proceso hijo del motor con `AssignProcessToJobObject`.
  - Si la app se cierra normalmente, Rust invoca `POST /shutdown` (flush de WAL y cierre ordenado) y solo después aplica terminación forzada si supera el timeout.
  - Si la app muere o se mata desde el Administrador de Tareas, Windows cierra el handle del Job Object y elimina el motor y sus subprocesos sin dejar huérfanos.
- **Red y seguridad local:** bind exclusivo en `127.0.0.1` en puerto dinámico (`LAINA_ENGINE_PORT`), token aleatorio por sesión (`LAINA_SESSION_TOKEN`) exigido como `Authorization: Bearer` en REST y `?token=` (o `Bearer`) en WebSocket `/ws/events`.
- **Empaquetado (Fase 4):** PyInstaller en modo `onedir`, binario de Node y Chromium sin ventana predescargado con `npx remotion browser ensure`. Los modelos de voz y transcripción se descargan aparte y la app verifica su existencia y carga en `/health`.
  - **Instalador NSIS (`app-desktop/src-tauri/tauri.conf.json`):** `bundle.targets` es `["nsis"]` (instalador `.exe` nativo de Windows, que evita los límites de WiX/MSI con miles de archivos de `node_modules`) y `bundle.windows.nsis` usa `"installMode": "currentUser"` (instala en `%LOCALAPPDATA%\Laina Studio` sin UAC y mantiene consistencia con `%LOCALAPPDATA%\LainaStudio\desktop-settings.json`) y `"languages": ["Spanish", "English"]`. La configuración base no exige `resources/` para que `npm run tauri dev` y `cargo test` pasen sin ejecutar antes PyInstaller.
  - **Overlay de producción (`app-desktop/src-tauri/tauri.bundle.conf.json`):** declara únicamente `bundle.resources` para empaquetar `resources/engine` → `engine`, `resources/render` → `render`, `resources/presets` → `presets` y `resources/node` → `node`. El empaquetado final aplica este overlay (`tauri build --config tauri.bundle.conf.json` tras poblar `resources/`).
  - **Modo frozen y `--whisper-worker`:** en el binario empaquetado el motor se ejecuta en modo frozen (PyInstaller `onedir`) y el subproceso de transcripción se invoca con el flag `--whisper-worker`, que arranca el worker de Whisper embebido en lugar de resolver un script externo de `engine/workers/whisper_worker.py`. Las rutas de recursos empaquetados se resuelven mediante `LAINA_RESOURCES_DIR` y los binarios de Node/Chromium mediante `LAINA_NODE_BIN` y `LAINA_REMOTION_BROWSER_BIN` (ver §8).
- **CORS local restringido (`engine/src/engine/api/app.py`):** `CORSMiddleware` autoriza únicamente los orígenes locales explícitos del WebView de Tauri y del servidor de desarrollo de Vite: `http://localhost:1420`, `http://127.0.0.1:1420`, `http://tauri.localhost`, `https://tauri.localhost` y `tauri://localhost` (nunca `*`). Métodos permitidos: `GET`, `POST`, `PATCH`, `DELETE`, `OPTIONS`; cabeceras permitidas: `Authorization`, `Content-Type`, `Range`; cabeceras expuestas: `Content-Length`, `Content-Range`, `Accept-Ranges`; `allow_credentials=false` (autenticación exclusivamente por `Bearer` o query `?token=`).
- **Endpoint de importación manual de guion (`POST /projects/{project_id}/script:import`):** declarado en `contracts/openapi.yaml` (`operationId: importProjectScript`) e implementado en `engine/src/engine/api/routes/projects.py`. Exige `Authorization: Bearer` y un cuerpo JSON `application/json` que referencia `./storyboard.schema.json`; lo valida como `Storyboard` Pydantic (`422 VALIDATION_ERROR`) y con `CatalogValidator` contra `catalog.json` (`422 CATALOG_VALIDATION_ERROR`). Devuelve `404` si el proyecto no existe y `409 CONFLICT` si tiene un trabajo activo. Persiste el storyboard atómicamente con `persist_storyboard_update` (SQLite + `<workspace>/storyboard.json`), deja el proyecto en `status: "ready"` y sincroniza `title`/`topic` con el guion importado; no invoca Gemini ni encola la fase `script` (el `full_pipeline` existente omite `script` cuando ya hay storyboard y ejecuta `tts → transcribe → render`).
- **Endpoint de medios (`GET /projects/{project_id}/media`):** declarado en `contracts/openapi.yaml` e implementado en `engine/src/engine/api/routes/media.py` y `engine/src/engine/api/routes/projects.py`. Acepta `Authorization: Bearer` o query parameter `token` (misma política que `/ws/events`, comparación en tiempo constante) y exige el query parameter `path` relativo al workspace del proyecto (p. ej. `audio/scene-01-<hash>.wav`, `output/video.mp4` o la portada `cover.png`/`cover.jpg`/`cover.webp` en la raíz). Devuelve `401` si el token falta o no coincide y `404` si el proyecto o el archivo no existen; rechaza con `400 BAD_REQUEST` rutas vacías, absolutas o con segmentos `..`, escapes fuera de `<workspace>/audio/`, `<workspace>/output/` o de la portada raíz permitida (verificado tras `Path.resolve()`, incluidos symlinks) y extensiones distintas de `.wav` (`audio/wav`), `.mp4` (`video/mp4`) o portada (`image/png`, `image/jpeg`, `image/webp`). La respuesta usa `FileResponse` con soporte nativo de `Range` / `206 Partial Content`, `Content-Range` y `Accept-Ranges: bytes` para la reproducción y scrubbing en la app de escritorio sin cabeceras `Authorization`.
- **Portada local del proyecto (`POST/DELETE /projects/{project_id}/cover`):** el DTO `Project` incorpora `cover_image_path` (nullable) persistido en SQLite (migración `0002_project_cover_image`). La subida valida el tipo real por firma binaria (PNG, JPEG o WebP) y un máximo de 5 MB, ignora el nombre enviado por el cliente y escribe atómicamente `cover.<ext>` en `<LAINA_DATA_DIR>/projects/<id>/`; la eliminación borra `cover.*` y deja `cover_image_path` en `null`. `ProjectsView` muestra tarjetas con portada: imagen personalizada vía `/media` o portada automática generada con los tokens del Style Pack activo y el resumen de la primera escena.
- **Fuente única de estado de proyectos en la UI:** `StudioContext.refresh()` rehidrata también `state.projects` (`GET /projects`) y el reducer sincroniza atómicamente `projects` y `activeProject` en `PROJECTS_SET`, `PROJECT_UPSERT` y `ACTIVE_PROJECT_SET`, de modo que `TopBar` y la tarjeta del proyecto activo en `ProjectsView` reflejan siempre el mismo `status`, `title`, `updated_at` y `output_video_path` tras refrescos, eventos WS, ediciones o cambios de trabajo.
- **Codegen compartido (`scripts/codegen.ps1`):** mantiene `contracts/` como única fuente de verdad y regenera los modelos Pydantic v2 y los tipos TypeScript de `render/src/types/`; cuando existe la carpeta `app-desktop/`, regenera además `storyboard.generated.ts`, `job.generated.ts`, `event.generated.ts` y `api.generated.ts` en `app-desktop/src/types/`. Los archivos `*.generated.ts` nunca se editan manualmente.
- **Validación del MP4 de salida (`T-035`):** el worker (`engine/src/engine/workers/job_worker.py`) valida, tras el render, que `output_video_path` apunte a un `.mp4` existente, no vacío y contenido en `<workspace>/output/` antes de `mark_done`; si no, el trabajo pasa a `failed` con código `RENDER_NO_OUTPUT` / `RENDER_EMPTY_OUTPUT` / `RENDER_INVALID_OUTPUT`. La capa API (`engine/src/engine/api/routes/projects.py`) aplica la misma validación en `project_to_dto`, publicando `output_video_path: null` cuando la ruta está rota o apunta a 0 bytes, de modo que la UI nunca reproduce ni expone un artefacto inválido.
- **Configuración de escritorio ampliada (`T-035`):** `desktop-settings.json` (`config_store.rs`) persiste además `LAINA_GEMINI_TIMEOUT_SEC` (validado como número `> 0` antes de guardar) junto a `LAINA_GEMINI_MODEL`. El selector de modelo ofrece sugerencias editables desde `presets/gemini.json` (ningún ID de modelo se fija en código) con entrada manual libre. El host Rust expone el comando `select_directory` (diálogo nativo de carpetas vía crate `rfd`) para `LAINA_DATA_DIR`, `LAINA_MODELS_DIR` y `HF_HOME`, y la UI (`DiagnosticsModal.tsx`) separa **Diagnóstico** y **Configuración** en pestañas accesibles (`role="tablist"`) abiertas directamente desde `TopBar.tsx`, mostrando el `stderr` redactado del motor en un bloque `<pre>` copiable con botón **Reintentar arranque del motor** (`restart_engine`).

## 8. Variables de entorno, rutas y secretos

Ninguna ruta absoluta ni clave de API se codifica en el repositorio.

| Variable | Propósito | Valor de referencia |
| --- | --- | --- |
| `LAINA_DATA_DIR` | Workspace de proyectos, SQLite y logs | `%LOCALAPPDATA%\LainaStudio` (o ruta elegida) |
| `LAINA_MODELS_DIR` | Modelos locales de Kokoro/Piper y transcripción | Configurable (en este equipo, en disco `D:`) |
| `HF_HOME` | Caché de descargas de Hugging Face | Configurable (en este equipo, en disco `D:`) |
| `GEMINI_API_KEY` | Clave de API de Gemini (o Windows Credential Manager) | Nunca en repo ni logs |
| `LAINA_GEMINI_MODEL` | Identificador exacto de modelo Gemini Flash | Configurable en env / `presets/` |
| `LAINA_GEMINI_TIMEOUT_SEC` | Timeout por petición de `GeminiScriptProvider.generate()` en segundos (validado `> 0`; al agotarse lanza `SCRIPT_TIMEOUT`) | `90` por defecto |
| `LAINA_ENGINE_PORT` | Puerto loopback dinámico asignado por Tauri (`0` = puerto efímero del SO) | Ej. `8765` o `0` |
| `LAINA_SESSION_TOKEN` | Token aleatorio por sesión para REST y WS | Generado por Rust al arrancar |
| `LAINA_RESOURCES_DIR` | Directorio raíz de recursos empaquetados en la instalación NSIS (`engine/`, `render/`, `presets/`, `node/`) | En producción, el directorio de recursos de Tauri (`$RESOURCE`); en desarrollo, la raíz del repositorio |
| `LAINA_NODE_BIN` | Ruta al ejecutable de Node empaquetado (`resources/node`) usada por el render y los subprocesos | Configurable; por defecto se resuelve bajo `LAINA_RESOURCES_DIR/node` |
| `LAINA_REMOTION_BROWSER_BIN` | Ruta al Chromium/Headless Shell predescargado para Remotion (`npx remotion browser ensure`, `chromeMode: 'headless-shell'`) | Configurable; en producción apunta al navegador empaquetado o a la caché local configurada |

## 9. Auditoría de viabilidad, licencias y riesgos (Secciones 0 y 12)

Verificación realizada contra documentación oficial antes de iniciar implementación:

| Componente | Estado / Licencia | Riesgo o requisito técnico | Decisión / Alternativa concreta |
| --- | --- | --- | --- |
| **Kokoro-82M (`kokoro-onnx`)** | Pesos **Apache 2.0** (uso comercial permitido) | El paquete PyTorch `kokoro` arrastra ~2 GB en PyInstaller. El G2P de español depende de **eSpeak-NG (GPLv3)**, y las voces (`ef_dora`, `em_alex`, `em_santa`) requieren prueba de calidad real en español. | Preferir **`kokoro-onnx`** (ONNX Runtime CPU) y tratar `espeak-ng` como binario externo separado (no enlace estático). Validar en `T-002`; si la calidad en español no convence, alternativa local: **Piper TTS** (MIT, ONNX CPU, voces `es_MX` / `es_ES`). |
| **`edge-tts`** | Código **LGPL-3.0** | Usa un endpoint **no oficial** de Microsoft Edge (Read Aloud). Riesgo de violación de ToS en uso comercial/monetizado y de roturas ante cambios de protocolo. | Mantener únicamente como proveedor opcional de pruebas/uso personal. Alternativa comercial oficial: **Azure AI Speech** o **Google Cloud TTS**. |
| **Gemini Flash (`google-genai`)** | SDK **Apache 2.0** | Los IDs de modelos Flash se deprecan rápidamente (`gemini-2.0-flash` retirado; `gemini-2.5-flash` deprecado y enrutado a familia Gemini 3 Flash). | Nunca fijar el ID en código: exponer `LAINA_GEMINI_MODEL` y `presets/`. Usar `google-genai` con `types.GenerateContentConfig(response_mime_type="application/json", response_schema=...)`. |
| **Remotion v4** | **Source-available** (modelo dual) | Gratis para individuos y empresas de **hasta 3 personas**. Licencia comercial de pago (Creators/Automators) para equipos de 4 o más. | Compatible con equipo ≤ 3 personas; documentar licencia si el equipo crece. Usar `npx remotion browser ensure` (`chromeMode: 'headless-shell'`). |
| **Remotion + NVENC** | Incluido en FFmpeg empaquetado de Remotion (Windows x64) | Activar `hardwareAcceleration` junto con `crf` produce error en Remotion. | Usar `hardwareAcceleration: 'if-possible'` + `videoBitrate` (sin `crf`) y fallback a `'disable'` ante fallo NVENC. |
| **`faster-whisper` (`large-v3-turbo`)** | **MIT** | En Windows, CTranslate2 no busca automáticamente las DLLs instaladas por pip (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`) y puede lanzar error de `cublas64_12.dll`. | Registrar explícitamente los directorios `bin`/`lib` de `nvidia.cublas` y `nvidia.cudnn` con `AddDllDirectory` / `PATH` antes de importar `faster_whisper`. Ejecutar siempre en subproceso efímero. |
| **FFmpeg** | LGPL/GPL según compilación | En Fase 4, verificar licencia del binario redistribuido (evitar distribuir builds GPL incompatibles). | Reutilizar el FFmpeg provisto por Remotion en Fases 0–3 y auditar redistribución en Fase 4. |
| **TikTok Content Posting API (Fase 5)** | API oficial | Requiere app registrada, OAuth 2.0 (`video.publish`) y auditoría previa de TikTok para publicar videos públicos. | Fuera del MVP; revisar requisitos vigentes al iniciar Fase 5. |

## 10. Decisiones de arquitectura iniciales (ADRs)

- **ADR-001 — Visuales 100 % HTML/CSS/SVG en Remotion:** se descarta ComfyUI y cualquier generación de imágenes/video con IA para garantizar determinismo, estilo consistente, bajo consumo de VRAM y tiempos de iteración rápidos en 8 GB.
- **ADR-002 — Contratos en JSON Schema 2020-12 y OpenAPI 3.1:** una sola fuente de verdad en `contracts/` evita desincronización entre FastAPI (Pydantic v2), Remotion y la app Tauri (TypeScript).
- **ADR-003 — `kokoro-onnx` en CPU por defecto:** elimina la dependencia pesada de PyTorch en Windows y deja los 8 GB de VRAM libres exclusivamente para Whisper y NVENC.
- **ADR-004 — Subproceso efímero para Whisper y Job Object para el motor:** asegura liberación real de memoria CUDA en Windows y cero procesos huérfanos tras cierres o fallos de la interfaz.
- **ADR-005 — DTOs HTTP componiendo modelos generados de `core/models/`:** se mantiene `datamodel-codegen` sobre los 3 JSON Schema de dominio y se validan los DTOs de `api/schemas.py` contra `contracts/openapi.yaml` en pruebas automatizadas, evitando la duplicación de clases y enums que genera `datamodel-codegen` ante `$ref` externos en OpenAPI.
- **ADR-006 — SQLAlchemy 2 síncrono (SQLite WAL) y worker único secuencial (`max_workers = 1`):** se usa SQLite síncrono con `PRAGMA journal_mode=WAL`, Alembic y `engine.dispose()` al cerrar para estabilidad en Windows y PyInstaller, acoplado a un único worker en segundo plano que invoca `Pipeline` secuencialmente para proteger los 8 GB de VRAM y reanudar trabajos tras reinicio.

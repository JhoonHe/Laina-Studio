# Arquitectura detallada — Fase 3: Interfaz de escritorio (`app-desktop/`)

> **Estado:** Diseño aprobado para implementación (`T-017` – `T-024`).  
> **Documento padre:** [`docs/architecture.md`](./architecture.md).  
> **Antecedentes:** [`docs/phase-2-architecture.md`](./phase-2-architecture.md) y [`docs/phase-2-report.md`](./phase-2-report.md) (Fase 2 cerrada: `T-001` – `T-016` en estado `hecha`, 192 pruebas en verde).  
> **Fuentes de verdad:** `SPEC_Laina.md`, `AGENTS.md`, `contracts/openapi.yaml`, `contracts/storyboard.schema.json`, `contracts/job.schema.json`, `contracts/event.schema.json`, `render/src/remotion/catalog.json` y `presets/voices.json`.

---

## 1. Alcance y criterio de aceptación de Fase 3

El objetivo de la **Fase 3** es construir la **aplicación de escritorio para Windows** en `app-desktop/` (**Tauri v2 (Rust)** + **React 19 + TypeScript + Vite + Tailwind CSS v4 + Remotion Player**), conectada exclusivamente a la API local FastAPI de Fase 2 (`127.0.0.1:<puerto>`, autenticación `Authorization: Bearer` y WebSocket `/ws/events?token=`).

- **Criterio de aceptación (`SPEC_Laina.md` §10):**
  **El flujo completo funciona desde la app:**
  `tema → crear proyecto → generar guion → editar guion y composición visual (validado contra catalog.json) → generar voz (CPU) → transcribir subtítulos (CUDA) → vista previa sincronizada en Remotion Player → regenerar una escena sin rehacer el video entero → renderizar MP4 → reproducir/abrir MP4 final`, con progreso en tiempo real por WebSocket y cierre limpio sin procesos huérfanos en Windows.
- **Límites explícitos de esta fase:**
  - **No** incluye el empaquetado instalador final `.exe`, PyInstaller `onedir` ni validación en un Windows limpio (Fase 4), aunque el lanzador Rust deja listo el hook `LAINA_ENGINE_BIN` para el sidecar/binario de Fase 4.
  - **No** incluye publicación en TikTok, `n8n`, generación de imágenes/video con IA ni multiusuario (fuera del MVP / Fase 5).
  - **No** duplica visuales: `app-desktop/` importa directamente `render/src/remotion/` (`StoryboardVideo`, Style Packs, assets SVG y fuentes locales).
  - Los cambios mínimos y acotados en `contracts/` y `engine/` necesarios para la app de escritorio (CORS local y streaming seguro de WAV/MP4 mediante `GET /projects/{project_id}/media`, más extensión de `scripts/codegen.ps1`) se concentran exclusivamente en la tarea preparatoria **`T-017`**, sin romper las 192 pruebas existentes de Fases 1 y 2.

---

## 2. Diagrama de arquitectura y flujo de ciclo de vida

### 2.1 Componentes y fronteras

```mermaid
flowchart TB
    subgraph Desktop["app-desktop/ (Tauri v2)"]
        subgraph RustHost["src-tauri/ (Host Rust)"]
            JobObj["job_object.rs\nWindows Job Object\n(KILL_ON_JOB_CLOSE)"]
            CfgStore["config_store.rs\ndesktop-settings.json\n+ Windows Credential Manager"]
            EngMgr["engine_manager.rs\nPuerto dinámico 0 + token aleatorio\nHandshake /health · POST /shutdown"]
            Cmds["commands.rs (solo host OS)\nget_engine_connection · restart_engine\nreveal_project_output · desktop_config"]
        end

        subgraph Frontend["src/ (React 19 + Vite + Tailwind v4)"]
            API["api/\nbridge · client (REST) · wsClient (WS)"]
            Store["state/\nStudioContext + studioReducer"]
            Projects["features/projects/\nLista, creación y ajustes"]
            Editor["features/editor/\nGuion, escenas, catálogo y captions"]
            Preview["features/preview/\nRemotion Player + MP4 final"]
            Jobs["features/jobs/\nCola WS, OOM, cancelar/reintentar"]
            Diag["features/diagnostics/\n/health, GPU y config local"]
        end
    end

    subgraph SharedAssets["Recursos compartidos (cero duplicación)"]
        Remotion["render/src/remotion/\nStoryboardVideo · Style Packs\nassets SVG · catalog.json"]
        Fonts["render/public/fonts/\nFraunces · DM Sans · Archivo Black"]
        Voices["presets/voices.json"]
    end

    subgraph Engine["engine/ (FastAPI 127.0.0.1:<puerto>)"]
        CORS["CORSMiddleware\n(orígenes locales explícitos)"]
        Routes["REST /health /shutdown /catalog\n/projects /scenes /jobs\n+ GET /projects/{id}/media (Range)"]
        WS["WebSocket /ws/events?token="]
        Worker["JobWorker (max_workers = 1)\nSQLite (WAL) + Pipeline por fases"]
    end

    EngMgr -- "spawn + assign" --> JobObj
    EngMgr -- "stdout engine.listening\nGET /health · POST /shutdown" --> Routes
    Cmds --> EngMgr
    Cmds --> CfgStore
    API -- "IPC get_engine_connection" --> Cmds
    API -- "REST Bearer + media ?token=" --> CORS
    CORS --> Routes
    API -- "WS ?token=" --> WS
    Store --> API
    Projects --> Store
    Editor --> Store
    Preview --> Store
    Jobs --> Store
    Diag --> Store
    Diag -- "IPC config/restart" --> Cmds
    Preview -- "IPC reveal_project_output" --> Cmds
    Preview -. "importa directo" .-> Remotion
    Preview -. "publicDir ../render/public" .-> Fonts
    Projects -. "importa" .-> Voices
    Routes --> Worker
    Worker --> WS
```

### 2.2 Secuencia de arranque, flujo de trabajo y cierre limpio

```mermaid
sequenceDiagram
    participant U as Usuario
    participant R as Tauri Host (Rust)
    participant E as Motor FastAPI (Python)
    participant UI as React + Remotion Player

    R->>R: Crea WindowsJobObject (KILL_ON_JOB_CLOSE)
    R->>R: Resuelve config (env > desktop-settings.json / keyring)
    R->>R: Genera LAINA_SESSION_TOKEN aleatorio
    R->>E: spawn engine (LAINA_ENGINE_PORT=0, CREATE_NO_WINDOW)
    R->>R: AssignProcessToJobObject(child)
    E-->>R: stdout {"event":"engine.listening","host":"127.0.0.1","port":P}
    R->>E: GET /health (sondeo hasta 200 OK)
    UI->>R: invoke("get_engine_connection")
    R-->>UI: { base_url, ws_url, token, port, status }
    UI->>E: GET /catalog, GET /projects, GET /jobs
    UI->>E: WS /ws/events?token=...

    U->>UI: Crear proyecto + Generar guion
    UI->>E: POST /projects + POST /projects/{id}/script:generate
    E-->>UI: WS job.created -> job.started -> job.completed
    UI->>E: GET /projects/{id} (carga storyboard)

    U->>UI: Editar escena (composición validada por catálogo)
    UI->>UI: Vista previa borrador en Remotion Player
    UI->>E: PATCH /projects/{id}/scenes/{scene_id}

    U->>UI: Generar voz / transcribir / render o full_pipeline
    UI->>E: POST /jobs (o /scenes/{id}/regenerate)
    E-->>UI: WS job.phase_changed / job.progress / job.scene_completed
    UI->>E: GET /projects/{id}/media?path=audio/...wav&token=...
    E-->>UI: WS job.completed (output_video_path)
    UI->>E: GET /projects/{id}/media?path=output/video.mp4&token=... (206 Range)

    U->>R: Cerrar ventana (ExitRequested)
    R->>E: POST /shutdown (Authorization: Bearer)
    E->>E: worker.stop() (requeue pending) + wal_checkpoint(TRUNCATE)
    E-->>R: salida limpia
    R->>R: Fallback kill() si > 6s + Drop WindowsJobObject (0 huérfanos)
```

---

## 3. Puente de API local para escritorio (`T-017`)

Antes de construir la UI se añaden dos ajustes mínimos al contrato/API de Fase 2 y se extiende el script de generación de tipos.

### 3.1 CORS local restringido (`engine/src/engine/api/app.py`)

El WebView de Tauri y el servidor de desarrollo de Vite ejecutan en orígenes distintos al puerto dinámico `127.0.0.1:<puerto>`, por lo que `app.py` debe registrar `CORSMiddleware` **exclusivamente** para orígenes locales explícitos (nunca `*`):

- `allow_origins`:
  - `http://localhost:1420`
  - `http://127.0.0.1:1420`
  - `http://tauri.localhost`
  - `https://tauri.localhost`
  - `tauri://localhost`
- `allow_methods`: `["GET", "POST", "PATCH", "DELETE", "OPTIONS"]`
- `allow_headers`: `["Authorization", "Content-Type", "Range"]`
- `expose_headers`: `["Content-Length", "Content-Range", "Accept-Ranges"]`
- `allow_credentials`: `false` (autenticación exclusivamente por `Bearer` o query `?token=`).

### 3.2 Endpoint `GET /projects/{project_id}/media` (`contracts/openapi.yaml` + `engine/src/engine/api/routes/media.py`)

Los elementos HTML `<Audio>` (Remotion Player) y `<video>` (reproductor del MP4 final) **no pueden adjuntar cabeceras `Authorization: Bearer`**. Por ello se agrega un endpoint de streaming seguro alineado con el patrón de `/ws/events`:

- **Ruta:** `GET /projects/{project_id}/media`
- **Parámetros query:**
  - `path` (string, requerido): ruta relativa al workspace del proyecto (p. ej. `audio/scene-01-<hash>.wav` o `output/video.mp4`).
  - `token` (string, opcional): alternativa a `Authorization: Bearer <token>` (`security: [{SessionBearerAuth: []}, {SessionQueryToken: []}]`).
- **Por qué query param `path` en vez de `{path:path}`:** mantiene una correspondencia exacta `(método, ruta)` entre el router real de FastAPI y `contracts/openapi.yaml` verificada por `test_openapi_routes_and_methods_match_app_router`.
- **Contención y validación de seguridad:**
  1. Valida el token de sesión con `hmac.compare_digest` (`401 UNAUTHORIZED` si falta o no coincide).
  2. Comprueba que el proyecto exista en SQLite (`404 NOT_FOUND` si no existe).
  3. Normaliza separadores (`\` → `/`), rechaza rutas vacías, absolutas o con segmentos `..` (`400 BAD_REQUEST`).
  4. Resuelve la ruta real con `Path.resolve()` (siguiendo symlinks) y verifica pertenencia estricta a `<workspace>/audio/` o `<workspace>/output/` (`400 BAD_REQUEST` si escapa).
  5. Permite únicamente extensiones `.wav` (`media_type="audio/wav"`) y `.mp4` (`media_type="video/mp4"`); cualquier otra extensión responde `400 BAD_REQUEST`.
  6. Si el archivo no existe responde `404 NOT_FOUND`.
  7. Responde con `starlette.responses.FileResponse`, que soporta nativamente cabeceras HTTP `Range` / `206 Partial Content` y `Accept-Ranges: bytes` para scrubbing en `<Player>` y `<video>`.
- **Respuestas declaradas en OpenAPI:** `200`, `206`, `400`, `401`, `404`.

### 3.3 Codegen compartido (`scripts/codegen.ps1`)

`scripts/codegen.ps1` mantiene `contracts/` como única fuente de verdad (Regla 2 de `AGENTS.md`). Se extiende para que, cuando exista la carpeta `app-desktop/`, regenere también:

- `app-desktop/src/types/storyboard.generated.ts`
- `app-desktop/src/types/job.generated.ts`
- `app-desktop/src/types/event.generated.ts`
- `app-desktop/src/types/api.generated.ts`

Los archivos `*.generated.ts` nunca se editan manualmente.

---

## 4. Host de escritorio Tauri v2 en Windows (`app-desktop/src-tauri/`)

### 4.1 Toolchain verificado en el equipo

- Node `v24.15.0` / npm `11.12.1`
- Rust `rustc 1.101.0` / `cargo 1.101.0`
- `uv 0.14.0`

### 4.2 Crates Rust principales

| Crate | Propósito |
| --- | --- |
| `tauri = "2"`, `tauri-build = "2"` | Runtime WebView2, ventana principal, comandos IPC y eventos de ciclo de vida |
| `serde`, `serde_json` | Serialización de estado, IPC, `desktop-settings.json` y línea `engine.listening` |
| `reqwest` (`default-features = false`, `features = ["json"]`) | Sondeo `GET /health` y cierre `POST /shutdown` en loopback `127.0.0.1` sin stack TLS innecesario |
| `getrandom` (o `rand` con `OsRng`) | Generación criptográfica de `LAINA_SESSION_TOKEN` (32 bytes en hex/urlsafe) |
| `keyring = { version = "3", features = ["windows-native"] }` | Lectura/escritura/borrado opcional de `GEMINI_API_KEY` en Windows Credential Manager |
| `windows-sys` (`[target.'cfg(windows)'.dependencies]`, `0.59`) | Features `Win32_Foundation`, `Win32_System_JobObjects`, `Win32_System_Threading` para Job Object |

### 4.3 Módulos Rust

#### `job_object.rs`
- Wrapper RAII seguro `WindowsJobObject`:
  - `CreateJobObjectW(null, null)`
  - `SetInformationJobObject(..., JobObjectExtendedLimitInformation, ...)` activando `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`.
  - `assign_process(&self, child: &Child)` mediante `AsRawHandle` y `AssignProcessToJobObject`.
  - `Drop` llama `CloseHandle`: incluso ante un crash o cierre desde el Administrador de Tareas, Windows termina el motor y sus subprocesos (`whisper_worker`, Node/Remotion) sin dejar huérfanos.
- En plataformas no Windows compila un stub no-op para no bloquear compilaciones cruzadas.

#### `config_store.rs`
- Rutas no secretas persistidas en `%LOCALAPPDATA%\LainaStudio\desktop-settings.json` (resuelto en tiempo de ejecución desde la variable `LOCALAPPDATA`; cero rutas fijas en código):
  - `LAINA_DATA_DIR`
  - `LAINA_MODELS_DIR`
  - `HF_HOME`
  - `LAINA_GEMINI_MODEL`
- Clave secreta `GEMINI_API_KEY` almacenada opcionalmente en **Windows Credential Manager** (`service = "LainaStudio"`, `user = "gemini_api_key"`). Nunca se escribe en `desktop-settings.json`, logs ni respuestas IPC.
- **Regla estricta de precedencia:**
  `variable de entorno explícita del proceso padre > desktop-settings.json / Windows Credential Manager > defaults del motor`.
  De este modo, pruebas automatizadas y sesiones CLI con variables explícitas nunca quedan contaminadas por la configuración previa del usuario.

#### `engine_manager.rs`
- **Resolución del ejecutable (sin rutas fijas):**
  1. `LAINA_ENGINE_BIN` (hook preparado para el binario PyInstaller `onedir` de Fase 4).
  2. `LAINA_ENGINE_DIR` o descubrimiento relativo hacia arriba desde `current_dir`/`current_exe` buscando `engine/pyproject.toml`.
  3. Si existe `engine/.venv/Scripts/python.exe`, invoca ese intérprete con `-m engine.api.server`.
  4. Fallback: `uv run --directory <engine_dir> python -m engine.api.server`.
- **Arranque:**
  - `CREATE_NO_WINDOW` (`0x08000000`) en Windows para no abrir consolas negras.
  - Pasa `LAINA_ENGINE_PORT=0` (salvo override explícito), `LAINA_SESSION_TOKEN=<token aleatorio>` (nunca logueado) y los overrides resueltos por `config_store`.
  - Captura `stdout` y `stderr`, y asigna el proceso hijo al `WindowsJobObject` inmediatamente tras el `spawn`.
  - Lee `stdout` línea por línea hasta recibir `{"event":"engine.listening","host":"127.0.0.1","port":<n>}` (timeout `20 s`).
  - Sondea `GET http://127.0.0.1:<n>/health` hasta recibir `200 OK` (aunque `status` sea `"degraded"`, para que la UI pueda abrir el panel de diagnóstico).
- **Apagado ordenado (`RunEvent::ExitRequested` / `RunEvent::Exit`):**
  1. Envía `POST http://127.0.0.1:<port>/shutdown` con `Authorization: Bearer <token>`.
  2. Espera la salida limpia del proceso hijo hasta `6 s` (margen suficiente para `JobWorker.stop()` y `PRAGMA wal_checkpoint(TRUNCATE)`).
  3. Si supera el timeout, llama `child.kill()` y deja que `Drop` de `WindowsJobObject` cierre cualquier descendiente restante.

#### `commands.rs` (frontera estricta Regla 6)
Los comandos IPC se limitan **exclusivamente** a integración con el sistema operativo y supervisión del motor. Ningún comando accede a SQLite ni ejecuta lógica de dominio:

| Comando IPC | Entrada | Salida | Responsabilidad |
| --- | --- | --- | --- |
| `get_engine_connection` | — | `EngineConnection` | Devuelve `{ base_url, ws_url, token, port, status, last_error }` |
| `restart_engine` | — | `EngineConnection` | Ejecuta apagado ordenado y relanza el motor aplicando nueva configuración |
| `reveal_project_output` | `project_id`, `relative_path` | `Result<(), String>` | Valida contención estricta dentro de `<LAINA_DATA_DIR>/projects/<project_id>/output/` y ejecuta `explorer.exe /select,<ruta>` |
| `get_desktop_config` | — | `DesktopConfigView` | Devuelve overrides guardados, rutas efectivas (env vs archivo) y booleano `has_gemini_api_key` (jamás la clave) |
| `save_desktop_config` | `DesktopConfigInput` | `Result<(), String>` | Persiste rutas en `desktop-settings.json` y/o actualiza/borra `GEMINI_API_KEY` en Credential Manager |

---

## 5. Interfaz Frontend (`app-desktop/src/`) — Stack, comunicación y vistas

### 5.1 Dependencias alineadas con `render/package.json`

- `react`: `"19.3.1"` y `react-dom`: `"19.3.1"` (coincidencia exacta con `render/`)
- `remotion`: `"4.0.551"` y `@remotion/player`: `"4.0.551"` (**versión exacta sin `^`**, requisito de Remotion)
- `vite`: `"^6.2.0"`, `@vitejs/plugin-react`, `tailwindcss` v4 + `@tailwindcss/vite`, `typescript`: `"5.9.3"`, `@tauri-apps/api`: `"^2.5.0"`
- Pruebas: `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `@testing-library/user-event`, `jsdom`.

### 5.2 Configuración crítica de `app-desktop/vite.config.ts`

```ts
server: {
  port: 1420,
  strictPort: true, // alineado con tauri.conf.json build.devUrl
  fs: {
    allow: [path.resolve(__dirname, '..')], // permite importar ../render/src/remotion y ../presets/voices.json
  },
},
publicDir: path.resolve(__dirname, '../render/public'), // sirve /fonts/*.woff2 sin duplicar binarios
resolve: {
  dedupe: ['react', 'react-dom', 'remotion'], // evita múltiples instancias de React/Remotion
},
```

Esta configuración garantiza que `useLocalFonts()` (`staticFile('fonts/...')` en `render/src/remotion/templates/fonts.tsx`) resuelva las fuentes localmente tanto en desarrollo (`localhost:1420/fonts/...`) como en el bundle de producción (`dist/fonts/...`), con cero peticiones externas.

### 5.3 Estructura de carpetas de `app-desktop/src/`

```text
app-desktop/src/
  types/                  *.generated.ts (regenerados por scripts/codegen.ps1)
  api/                    bridge.ts · errors.ts · client.ts · wsClient.ts · index.ts
  state/                  studioReducer.ts · StudioContext.tsx
  components/             TopBar.tsx · StatusBadge.tsx · ErrorBanner.tsx · ConfirmDialog.tsx
  features/
    projects/             ProjectsView.tsx · CreateProjectModal.tsx · ProjectSettingsModal.tsx · voicePresets.ts
    diagnostics/          DiagnosticsModal.tsx
    editor/               ProjectStudioView.tsx · SceneListPanel.tsx · SceneEditorPanel.tsx
                          CompositionFields.tsx · CaptionsViewer.tsx
    preview/              PreviewComposition.tsx · PreviewPanel.tsx · OutputVideoPanel.tsx
    jobs/                 JobQueuePanel.tsx · EventLogDrawer.tsx
  e2e/                    phase3Flow.test.tsx (T-024)
```

### 5.4 Cliente REST + WebSocket (`T-020`)

- **`bridge.ts`:**
  - En Tauri (`'__TAURI_INTERNALS__' in window`), invoca `get_engine_connection` mediante `@tauri-apps/api/core`.
  - Fuera de Tauri (modo desarrollo navegador o pruebas), lee `import.meta.env.VITE_LAINA_ENGINE_URL` y `import.meta.env.VITE_LAINA_SESSION_TOKEN` (sin valores fijos ni secretos embebidos). Si faltan, muestra pantalla de conexión clara.
- **`client.ts`:**
  - Tipado exclusivamente con `app-desktop/src/types/*.generated.ts`.
  - Cubre el 100 % de las operaciones de `contracts/openapi.yaml` (`/health`, `/shutdown`, `/catalog`, `/projects`, `/projects/{id}`, `/projects/{id}/script:generate`, `/projects/{id}/scenes`, `/projects/{id}/scenes/{scene_id}`, `/projects/{id}/scenes/{scene_id}/regenerate`, `/jobs`, `/jobs/{id}`, `/jobs/{id}/cancel`, `/jobs/{id}/retry`).
  - Traduce cualquier respuesta de error JSON `ErrorResponse` en `ApiClientError(status, code, message, details)`.
  - Expone `buildMediaUrl(projectId: string, relativePath: string): string` agregando `?path=<enc>&token=<enc>`.
- **`wsClient.ts`:**
  - Conecta a `${wsUrl}?token=${encodeURIComponent(token)}`.
  - Reconexión exponencial (`1 s → 2 s → 4 s → máx. 10 s`) al cerrarse inesperadamente.
  - Mantiene `lastSeq` para detectar duplicados o saltos de secuencia.
  - Maneja `engine.heartbeat` (estado `connected`) y `engine.shutting_down` (estado `shutting_down` sin bucle agresivo de reconexión).
  - Expone callback `onReconnect` para rehidratar `GET /health`, `GET /jobs` y `GET /projects/{activeProjectId}`.

### 5.5 Sincronización reactiva de eventos (`StudioContext`)

| Evento WebSocket | Efecto en estado de la UI |
| --- | --- |
| `job.created`, `job.started`, `job.phase_changed`, `job.progress` | Actualiza estado, fase, progreso `[0, 1]`, `frame/total_frames` y `scene_id` en el trabajo activo |
| `job.oom_retry` | Marca indicador de reintento OOM y muestra banner informativo con `payload.fallback_profile` |
| `job.scene_completed` | Agrega al log y refresca `GET /projects/{activeProjectId}` para reflejar WAVs, `actualDurationSec` y `captions` recién guardados |
| `job.completed` | Refresca `GET /jobs`, `GET /projects/{activeProjectId}` (con `output_video_path`) y `GET /health` |
| `job.failed`, `job.cancelled` | Actualiza lista de trabajos, refresca `GET /health` y muestra `error.message` legible cuando aplica |
| `engine.heartbeat` | Actualiza timestamp de latido del canal WS |
| `engine.shutting_down` | Cambia estado WS a `shutting_down` y deshabilita acciones de encolado |

### 5.6 Vistas principales (`T-021` – `T-023`)

- **`TopBar`:** navegación a Proyectos / Estudio, título y estado del proyecto activo, badges de conexión REST/WS, indicador GPU (`busy` / libre + VRAM si `nvidia-smi` la reporta) y botón **Diagnóstico**.
- **`ProjectsView` + `CreateProjectModal` + `ProjectSettingsModal`:** CRUD completo conectado a `/projects`. El selector de `stylePack` viene de `GET /catalog`; el selector de voz lee `presets/voices.json` (`kokoro` + `em_santa` por defecto, aviso explícito en `edge_tts`: *"solo pruebas o uso personal"*). Maneja `409 CONFLICT` al eliminar con trabajo activo y avisa que cambiar `voice` invalidará el audio de las escenas afectadas.
- **`DiagnosticsModal`:** muestra `GET /health` (`ok`/`degraded`, `data_dir_ready`, GPU, y las 6 dependencias: `sqlite`, `kokoro_model`, `whisper_model`, `node`, `remotion_browser`, `ffmpeg`). Cuando corre bajo Tauri, agrega formulario de rutas locales (`LAINA_DATA_DIR`, `LAINA_MODELS_DIR`, `HF_HOME`, `LAINA_GEMINI_MODEL`), estado/actualización segura de `GEMINI_API_KEY` (Windows Credential Manager) y botón **Guardar y reiniciar motor**.
- **`ProjectStudioView` (layout de 3 paneles):**
  1. **Izquierda (`SceneListPanel`):** si no hay storyboard, ofrece **Generar guion** y **Ejecutar flujo completo**. Con storyboard, lista ordenada por `order` con badges de voz/subtítulos, duración planificada vs real y acciones por fase (`script`, `tts`, `transcribe`, `render`) bloqueadas si hay un trabajo activo.
  2. **Centro (`SceneEditorPanel`):** edición de `narration`, `onScreenText`, `durationSec` (con aviso y botón de 1 clic *"Ajustar duración al audio"* cuando `actualDurationSec > durationSec`, acotado a `[1.0, 30.0]`), campos de composición 100 % derivados de `GET /catalog` (`stylePack`, `template`, `character`, `angle`, `expression`, `pose`, `characterVariant`, `characterColorToken` como nombre de token con muestra visual del Style Pack activo sin hex libre, `props` por slot según `template.slots`, `card` opcional). Guarda vía `PATCH /projects/{id}/scenes/{scene_id}`, muestra errores `422 CATALOG_VALIDATION_ERROR`, permite **Regenerar escena** (`tts`, `transcribe`, `render` seleccionables) e incluye visor de `captions` palabra por palabra.
  3. **Derecha (`PreviewPanel`):** vista previa en tiempo real con `Remotion Player` y pestaña `MP4 Final`.
- **Inferior (`JobQueuePanel` + `EventLogDrawer`):** cola persistente en vivo con barra `0–100%`, fase actual, `frame/total_frames`, `scene_id`, banner de OOM fallback, acciones **Cancelar** / **Reintentar** y log colapsable de eventos WS.

---

## 6. Vista previa con `Remotion Player` y fidelidad con el render

- **Reutilización directa:** `PreviewComposition.tsx` importa `StoryboardVideo` desde `render/src/remotion/templates/StoryboardVideo` y resuelve tokens con `render/src/remotion/templates/style-registry` (sin copiar ningún componente visual).
- **Cálculo idéntico de fotogramas:** cada escena dura exactamente `Math.max(1, Math.round(scene.durationSec * fps))` — la misma fórmula que `StoryboardVideo.tsx` y `render/src/cli/render-video.ts`. La duración total del `<Player>` es la suma exacta de esos fotogramas redondeados (evitando recortes o desalineaciones de 1 fotograma).
- **Audio sincronizado por escena:** cuando `enableAudio` está activo, `PreviewComposition` monta, para cada escena con `scene.audio`, un `<Sequence from={sceneFrom} durationInFrames={sceneDuration}><Audio src={buildMediaUrl(project.id, scene.audio.path)} /></Sequence>`.
- **Modos de vista previa:**
  - **Video completo:** reproduce todo el storyboard; al seleccionar una escena en `SceneListPanel`, `playerRef.current?.seekTo(sceneStartFrame)` salta automáticamente al inicio de esa escena.
  - **Solo escena actual:** reproduce únicamente la escena seleccionada (con opción de bucle) para iterar rápido sobre guion y composición.
- **Borrador local en vivo:** cualquier cambio sin guardar en `SceneEditorPanel` actualiza un `draftScene` superpuesto sobre el storyboard mostrado en el `<Player>`, acompañado de la insignia `"Borrador sin guardar"`.
- **Aislamiento de CSS (Regla 4 de `AGENTS.md`):** el contenedor del `<Player>` no aplica `transition-*` ni animaciones CSS heredables sobre `StoryboardVideo`.
- **Reproducción de MP4 final:** pestaña `MP4 Final` disponible cuando `project.output_video_path` existe; renderiza `<video controls src={`${buildMediaUrl(project.id, project.output_video_path)}&v=${encodeURIComponent(project.updated_at)}`} />` y botón **Abrir en Explorador** conectado a `reveal_project_output`.

---

## 7. Matriz de pruebas y criterios de verificación de Fase 3

| Capa | Suite / comando | Cobertura clave |
| --- | --- | --- |
| Backend (`engine/`) | `uv run pytest tests/test_api_media_cors.py tests/test_phase2_integration.py -v` y `uv run pytest -q` | CORS solo orígenes locales, `GET /projects/{id}/media` (`401`/`400`/`404`/`200`/`206`), contención contra traversal/symlinks, cero regresiones sobre las 192 pruebas previas |
| Render (`render/`) | `npm run typecheck` | Integridad de tipos tras regenerar `render/src/types/*.generated.ts` desde `contracts/openapi.yaml` |
| Host Rust (`app-desktop/src-tauri/`) | `cargo test -- --nocapture` | `WindowsJobObject` (terminación real de subproceso al soltar el Job Object), parseo de `engine.listening`, precedencia de configuración, contención en `reveal_project_output` e integración `engine_lifecycle.rs` con motor real (0 huérfanos) |
| Frontend (`app-desktop/`) | `npm run typecheck && npm test -- --run && npm run build` | `bridge`, `client`, `wsClient`, `studioReducer`, CRUD de proyectos, diagnóstico `/health`, editor validado por catálogo, `PreviewComposition`/`Remotion Player` con `StoryboardVideo` real, `JobQueuePanel` (progreso/OOM/cancelar/reintentar) |
| E2E (`T-024`) | `app-desktop/src/e2e/phase3Flow.test.tsx` + `docs/phase-3-report.md` | Flujo completo UI ↔ motor FastAPI real (`127.0.0.1:0` aislado con proveedores deterministas/mock): crear proyecto → guion → editar escena → vista previa → regenerar escena → render → WS → MP4 |

---

## 8. Secuencia de tareas atómicas (`tasks/T-017` – `tasks/T-024`)

```mermaid
flowchart LR
    T017["T-017\nPuente API\nCORS + media + codegen"] --> T018["T-018\nScaffold app-desktop\nTauri + React + Vite"]
    T018 --> T019["T-019\nHost Rust Tauri\nJob Object + lifecycle"]
    T018 --> T020["T-020\nCliente REST/WS\n+ StudioContext"]
    T019 --> T021["T-021\nShell, Proyectos\n+ Diagnóstico /health"]
    T020 --> T021
    T021 --> T022["T-022\nEditor de guion,\nescenas y catálogo"]
    T022 --> T023["T-023\nRemotion Player,\nMP4 final y cola WS"]
    T023 --> T024["T-024\nPruebas E2E Fase 3\ne informe"]
```

> **Paralelismo permitido:** una vez completada `T-018`, **`T-019`** (host Rust) y **`T-020`** (cliente REST/WS + store frontend) son completamente independientes y pueden implementarse en paralelo.

| ID | Título | Depende de | Entregables principales | Verificación |
| --- | --- | --- | --- | --- |
| `T-017` | Puente API: CORS local, endpoint de medios y codegen desktop | Fase 2 (`T-016`) | `contracts/openapi.yaml`, `api/app.py`, `api/routes/media.py`, `scripts/codegen.ps1`, `test_api_media_cors.py`, `test_phase2_integration.py`, `docs/architecture.md` | `.\scripts\codegen.ps1 && uv run pytest tests/test_api_media_cors.py tests/test_phase2_integration.py -v && uv run pytest -q && npm run typecheck` (en `render/`) |
| `T-018` | Scaffold de app-desktop con Tauri v2, React 19, Vite y Tailwind | `T-017` | `app-desktop/` (`package.json`, `vite.config.ts`, `vitest.config.ts`, `src/types/*`, `src-tauri/*` base, `App.test.tsx`) | `.\scripts\codegen.ps1 && npm run typecheck && npm test -- --run && npm run build && cargo check` |
| `T-019` | Host Rust Tauri: Windows Job Object y ciclo de vida del motor | `T-018` | `src-tauri/src/{job_object,config_store,engine_manager,commands,lib,main}.rs`, `capabilities/default.json` | `cargo test -- --nocapture` |
| `T-020` | Cliente REST, WebSocket en tiempo real y store de estado | `T-018` | `src/api/{bridge,errors,client,wsClient,index}.ts`, `src/state/{studioReducer,StudioContext}.ts(x)` y tests unitarios | `npm run typecheck && npm test -- --run src/api src/state` |
| `T-021` | Shell principal, gestión de proyectos y diagnóstico `/health` | `T-019`, `T-020` | `App.tsx`, `components/*`, `features/projects/*`, `features/diagnostics/*`, `App.test.tsx` | `npm run typecheck && npm test -- --run` |
| `T-022` | Editor de guion, escenas y composición validada por catálogo | `T-021` | `features/editor/*` (`ProjectStudioView`, `SceneListPanel`, `SceneEditorPanel`, `CompositionFields`, `CaptionsViewer`) | `npm run typecheck && npm test -- --run src/features/editor` |
| `T-023` | Vista previa Remotion Player, MP4 final y panel de cola WS | `T-022` | `features/preview/*` (`PreviewComposition`, `PreviewPanel`, `OutputVideoPanel`), `features/jobs/*` (`JobQueuePanel`, `EventLogDrawer`) | `npm run typecheck && npm test -- --run && npm run build` |
| `T-024` | Pruebas E2E de Fase 3, cierre sin huérfanos e informe | `T-023` | `src/e2e/phase3Flow.test.tsx`, `src-tauri/tests/engine_lifecycle.rs`, `docs/phase-3-report.md`, `docs/architecture.md`, `project.md` | Suites completas de `engine/`, `render/`, `app-desktop/` y `app-desktop/src-tauri/` |

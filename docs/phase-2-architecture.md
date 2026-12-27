# Arquitectura detallada — Fase 2: API y cola persistente

> **Estado:** Diseño aprobado para implementación (`T-010` – `T-016`).  
> **Documento padre:** [`docs/architecture.md`](./architecture.md).  
> **Fuentes de verdad:** `SPEC_Laina.md`, `contracts/openapi.yaml`, `contracts/job.schema.json`, `contracts/event.schema.json` y `contracts/storyboard.schema.json`.

---

## 1. Alcance y criterio de aceptación de Fase 2

El objetivo de la **Fase 2** es exponer el motor validado en Fase 1 (`engine/src/engine/core/pipeline.py`) detrás de una **API local FastAPI** con **cola persistente en SQLite (WAL)**, **progreso en tiempo real por WebSocket** y un **worker en segundo plano recuperable**.

- **Criterio de aceptación (`SPEC_Laina.md` §10):**
  1. Un trabajo se encola por REST (`POST /jobs`, `POST /projects/{id}/script:generate` o `POST /projects/{id}/scenes/{scene_id}/regenerate`) y se persiste en SQLite con `journal_mode=WAL`.
  2. La ejecución emite progreso en tiempo real por WebSocket (`/ws/events`) conforme a `contracts/event.schema.json`.
  3. **Un trabajo en curso o pendiente se retoma automáticamente tras reiniciar** el proceso del motor, reutilizando los artefactos ya persistidos (`storyboard.json`, WAVs por `contentHash` y `captions`) sin rehacer escenas completadas.
- **Límites de esta fase:**
  - No incluye la interfaz de escritorio Tauri/React (`app-desktop/`, Fase 3) ni el empaquetado PyInstaller `.exe` (Fase 4).
  - No modifica `contracts/` ni rompe el CLI de Fase 1 (`python -m engine.cli render`) ni las 101+ pruebas existentes.
  - No implementa `n8n`, publicación en TikTok ni generación de imágenes/video con IA.

---

## 2. Diagrama de arquitectura y flujo de recuperación

```mermaid
flowchart TB
    Client["Cliente local (Tauri UI / pruebas)\n127.0.0.1:puerto dinámico"]

    subgraph EngineAPI["engine/api/ (FastAPI + Uvicorn)"]
        Auth["auth.py\nBearer / ?token=\nhmac.compare_digest"]
        Routes["routers/\nsystem · catalog · projects\nscenes · jobs · events"]
        Bus["events.py\nEventBus (seq monótono)\nColas acotadas por cliente"]
        Deps["dependencies.py\nComposition root de proveedores"]
    end

    subgraph EngineDB["engine/db/ (SQLAlchemy 2 + Alembic)"]
        Repos["repositories.py\nProjectRepository · JobRepository"]
        SQLite[("SQLite (WAL)\nLAINA_DATA_DIR/laina.sqlite3")]
    end

    subgraph EngineCore["engine/core/ + engine/workers/"]
        Worker["workers/job_worker.py\nJobWorker (max_workers = 1)\nRecuperación + cancelación cooperativa"]
        Pipe["core/pipeline.py\nPipeline (solo Protocolos)\nCheckpoints + caché incremental"]
        CatalogVal["core/catalog_validator.py\nCatalogValidator"]
    end

    subgraph Providers["engine/providers/ (inyectados)"]
        Script["Gemini / Mock"]
        TTS["Kokoro (CPU) / Edge"]
        Whisper["FasterWhisper\n(subproceso CUDA efímero)"]
        Remotion["RemotionRenderer\n(Node + FFmpeg NVENC)"]
    end

    Client -- "REST Authorization: Bearer" --> Auth
    Client -- "WS /ws/events?token=&job_id=" --> Auth
    Auth --> Routes
    Routes --> Repos
    Routes --> CatalogVal
    Routes --> Bus
    Bus --> Client
    Repos --> SQLite
    Worker --> Repos
    Worker --> Bus
    Worker --> Deps
    Deps --> Pipe
    Deps --> Script
    Deps --> TTS
    Deps --> Whisper
    Deps --> Remotion
    Pipe --> CatalogVal
```

### Flujo de interrupción y recuperación tras reinicio

```mermaid
sequenceDiagram
    participant C as Cliente REST/WS
    participant API as FastAPI
    participant DB as SQLite (WAL)
    participant W as JobWorker (1 activo)
    participant P as Pipeline

    C->>API: POST /jobs (Bearer token)
    API->>DB: enqueue(status=pending, phase=queued)
    API-->>C: 202 Accepted (Job)
    API->>W: wake()
    API-->>C: WS job.created

    W->>DB: claim_next_pending() [BEGIN IMMEDIATE]
    W-->>C: WS job.started
    W->>P: run_phases(..., on_checkpoint, cancel_check)
    P->>P: TTS escena 1 -> WAV + actualDurationSec
    P-->>W: on_checkpoint(storyboard, tts, progress)
    W->>DB: update_checkpoint(storyboard_json, artifacts_json)
    W-->>C: WS job.scene_completed (seq N)

    Note over C,P: Cierre abrupto o POST /shutdown
    C->>API: POST /shutdown
    API-->>C: 202 Accepted + WS engine.shutting_down
    API->>W: stop(grace_timeout_sec)
    W->>DB: devolver running -> pending (conserva checkpoints)
    API->>DB: PRAGMA wal_checkpoint(TRUNCATE) + dispose()

    Note over API,P: Nuevo proceso del motor sobre el mismo LAINA_DATA_DIR
    API->>DB: run_migrations()
    API->>W: start()
    W->>DB: recover_interrupted_jobs() (running -> pending, attempt += 1)
    W->>DB: claim_next_pending()
    W->>P: run_phases(..., storyboard=ultimo_checkpoint)
    P->>P: Reutiliza WAVs (contentHash) y captions existentes
    P->>P: Completa escenas y fases restantes
    W->>DB: mark_done(output_video_path)
    W-->>C: WS job.completed (progress=1.0)
```

---

## 3. Capa de datos: SQLite (WAL) + SQLAlchemy 2 + Alembic

### 3.1 Dependencias nuevas (`engine/pyproject.toml`)

- **Runtime:**
  - `fastapi>=0.115,<1`
  - `uvicorn>=0.32,<1`
  - `websockets>=13,<16`
  - `sqlalchemy>=2.0,<3`
  - `alembic>=1.14,<2`
- **Desarrollo (`[dependency-groups] dev`):**
  - `httpx>=0.27,<1` (requerido por `starlette.testclient.TestClient`).

### 3.2 Driver síncrono y ciclo de vida en Windows

Se adopta **SQLAlchemy 2 síncrono sobre `sqlite3` estándar** en lugar de `aiosqlite`:

- Compatibilidad directa y sin capas extra con **Alembic**.
- Comportamiento predecible al cerrar archivos y liberar bloqueos en **Windows** y al empaquetar con **PyInstaller `onedir`** (Fase 4).
- Las sesiones son cortas (`SessionLocal`, una unidad de trabajo por operación de repositorio); desde corrutinas de alta latencia o el worker se invocan mediante llamadas directas breves o `asyncio.to_thread` para no bloquear el event loop.
- El `lifespan` de FastAPI ejecuta `checkpoint_wal(engine)` y `engine.dispose()` al cerrar para liberar los handles de archivo `.sqlite3`, `-wal` y `-shm`.

### 3.3 Ubicación y PRAGMAs

- **Ruta por defecto:** `<LAINA_DATA_DIR>/laina.sqlite3` (cero rutas fijas; `Settings.laina_data_dir` ya existe en `engine/src/engine/config.py`). En pruebas se permite `sqlite:///:memory:` (usando `StaticPool` si aplica) o una ruta temporal bajo `tmp_path`.
- **Evento `connect` de SQLAlchemy** ejecutado en cada conexión nueva:
  - `PRAGMA journal_mode=WAL;`
  - `PRAGMA synchronous=NORMAL;`
  - `PRAGMA foreign_keys=ON;`
  - `PRAGMA busy_timeout=5000;`
- **Helper `checkpoint_wal(engine)`:** ejecuta `PRAGMA wal_checkpoint(TRUNCATE);` (solo en SQLite en archivo) y se invoca en `POST /shutdown` y en el cierre limpio del `lifespan`.

### 3.4 Esquema relacional (`engine/src/engine/db/models.py` + `0001_initial_schema.py`)

#### Tabla `projects`

| Columna | Tipo SQLite | Nulo | Descripción |
| --- | --- | --- | --- |
| `id` | `TEXT` PK | No | Identificador único del proyecto (slug seguro) |
| `title` | `TEXT` | No | Título editorial del proyecto |
| `topic` | `TEXT` | No | Tema original |
| `status` | `TEXT` | No | `draft` \| `ready` \| `rendering` \| `done` \| `failed` (default `'draft'`) |
| `config_json` | `TEXT` | No | JSON con `stylePack`, `targetDurationSec`, `fps` y `voice` elegidos en `POST /projects` o `PATCH /projects/{id}` antes de existir storyboard |
| `storyboard_json` | `TEXT` | Sí | JSON validado contra `Storyboard` (`contracts/storyboard.schema.json`) |
| `output_video_path` | `TEXT` | Sí | Ruta relativa al workspace del proyecto o `LAINA_DATA_DIR` |
| `created_at` | `TEXT` | No | Timestamp ISO-8601 en UTC |
| `updated_at` | `TEXT` | No | Timestamp ISO-8601 en UTC |

#### Tabla `jobs`

| Columna | Tipo SQLite | Nulo | Descripción |
| --- | --- | --- | --- |
| `id` | `TEXT` | PK, No | Identificador único del trabajo |
| `project_id` | `TEXT` | No | FK `REFERENCES projects(id) ON DELETE CASCADE` |
| `type` | `TEXT` | No | `JobType`: `full_pipeline` \| `script` \| `tts` \| `transcribe` \| `render` \| `scene_regenerate` |
| `status` | `TEXT` | No | `JobStatus`: `pending` \| `running` \| `done` \| `failed` \| `cancelled` |
| `phase` | `TEXT` | No | `JobPhase`: `queued` \| `script` \| `tts` \| `transcribe` \| `render` \| `packaging` \| `completed` |
| `progress` | `REAL` | No | Progreso normalizado en `[0.0, 1.0]` (default `0.0`) |
| `scene_ids_json` | `TEXT` | Sí | JSON array de IDs de escena (en `core.models.job.Job` se mapea con `SceneId.root`) |
| `payload_json` | `TEXT` | Sí | Parámetros internos de encolado que deben sobrevivir reinicios (`instructions`, `stylePack`, `targetDurationSec` de `script:generate`; `steps` de `scenes/{id}/regenerate`). **No** se expone en el contrato público `Job` (`additionalProperties: false`) |
| `attempt` | `INTEGER` | No | Número de intento actual (inicia en `1`) |
| `max_oom_retries` | `INTEGER` | No | Máximo de reintentos automáticos ante OOM (default `1`) |
| `oom_retried` | `INTEGER` | No | Booleano `0`/`1` |
| `oom_fallback_profile_json` | `TEXT` | Sí | JSON de `FallbackProfile` |
| `artifacts_json` | `TEXT` | Sí | JSON de `JobArtifacts` |
| `error_json` | `TEXT` | Sí | JSON de `JobError` |
| `created_at` | `TEXT` | No | Timestamp ISO-8601 en UTC |
| `updated_at` | `TEXT` | No | Timestamp ISO-8601 en UTC |
| `started_at` | `TEXT` | Sí | Timestamp ISO-8601 en UTC |
| `finished_at` | `TEXT` | Sí | Timestamp ISO-8601 en UTC |

#### Índices

- `idx_jobs_status_created (status, created_at)` — selección FIFO de trabajos pendientes.
- `idx_jobs_project_status (project_id, status)` — comprobación rápida de trabajo activo por proyecto.

### 3.5 Migraciones con Alembic

- Configuración en `engine/alembic.ini` y scripts en `engine/src/engine/db/migrations/` (`env.py`, `script.py.mako`, `versions/0001_initial_schema.py`).
- Helper `run_migrations(db_url: str)` que resuelve `script_location` de forma relativa al paquete (`Path(__file__).parent / "migrations"`) e invoca `command.upgrade(cfg, "head")` sin depender del directorio de trabajo (`CWD`) ni de rutas absolutas.
- Se ejecuta automáticamente en el `lifespan` de FastAPI antes de iniciar `JobWorker`.

### 3.6 Operaciones atómicas de cola (`JobRepository`)

| Método | Comportamiento transaccional |
| --- | --- |
| `enqueue(...)` | Inserta un trabajo `pending` / `queued` con `attempt=1`, `progress=0.0` y `payload_json` opcional. |
| `has_active_job(project_id)` | Comprueba si el proyecto tiene algún trabajo en estado `pending` o `running`. |
| `claim_next_pending()` | Ejecuta `BEGIN IMMEDIATE`, selecciona el `pending` más antiguo (`ORDER BY created_at ASC, id ASC LIMIT 1`), lo marca `running`, asigna `started_at` y devuelve la entidad (atómico ante lectores concurrentes). |
| `recover_interrupted_jobs()` | Al arrancar el worker, devuelve todos los trabajos `running` a `pending`, incrementa `attempt += 1`, limpia `started_at` y **preserva** `phase`, `progress`, `artifacts_json` y `payload_json` para trazabilidad y reanudación incremental. |
| `requeue_on_shutdown(job_id)` | Al detenerse por `POST /shutdown`, devuelve el trabajo `running` a `pending` preservando `phase`, `progress` y `artifacts_json` (sin marcarlo `cancelled`). |
| `update_checkpoint(job_id, ...)` | Actualiza `phase`, `progress`, `artifacts_json` y `updated_at` (y opcionalmente `storyboard_json` del proyecto en la misma transacción). |
| `mark_done(job_id, ...)` | Marca `done`, `phase='completed'`, `progress=1.0`, `finished_at` y actualiza `artifacts_json` / `output_video_path`. |
| `mark_failed(job_id, error, ...)` | Marca `failed`, `finished_at`, `error_json`, `oom_retried` y `oom_fallback_profile_json`. |
| `mark_cancelled(job_id)` | Marca `cancelled` y `finished_at` (solo desde `pending` o `running`). |
| `retry_job(job_id)` | Solo desde `failed` o `cancelled`: pasa a `pending`, `phase='queued'`, `progress=0.0`, `attempt += 1`, limpia `error_json`, `oom_retried=0`, `oom_fallback_profile_json=None`, `started_at=None` y `finished_at=None`. |

---

## 4. API FastAPI, autenticación, puerto dinámico y contratos

### 4.1 Red local y puerto dinámico

- **Bind exclusivo en loopback:** `127.0.0.1` (nunca `0.0.0.0`).
- **Configuración (`engine/src/engine/config.py`):** relajar `laina_engine_port` de `ge=1` a `ge=0, le=65535` (default `8765`). El valor `0` solicita un puerto efímero libre al sistema operativo.
- **Entrypoint `python -m engine.api.server`:**
  1. Valida `LAINA_SESSION_TOKEN` (falla con código de salida != 0 si falta, salvo flag explícito `--generate-token` pensado únicamente para desarrollo manual).
  2. Crea y hace `bind` de un socket TCP en `("127.0.0.1", settings.laina_engine_port)`.
  3. Lee el puerto efectivo con `sock.getsockname()[1]`.
  4. Escribe una línea JSON en `stdout` con `flush=True` para el proceso padre (Tauri/Rust o pruebas):
     ```json
     {"event":"engine.listening","host":"127.0.0.1","port":54321}
     ```
  5. Arranca `uvicorn.Server` reutilizando `sockets=[sock]` (evitando condiciones de carrera TOCTOU en el puerto).

### 4.2 Autenticación por token de sesión

- Implementada en `engine/src/engine/api/auth.py` usando `hmac.compare_digest` para comparación en tiempo constante.
- El valor de `LAINA_SESSION_TOKEN` **nunca** se imprime en logs, mensajes de error ni respuestas HTTP.
- **`GET /health`:** autenticación opcional (`security: [{}, {SessionBearerAuth: []}]`).
- **Resto de endpoints REST:** exigen `Authorization: Bearer <token>`; si falta o es inválido responden `401 Unauthorized` con `ErrorResponse`.
- **`GET /ws/events`:** acepta `?token=<token>` (preferido para WebSocket desde Tauri/navegadores) o `Authorization: Bearer <token>`. Si falta o es inválido, rechaza el handshake con `401` antes de emitir cualquier evento.

### 4.3 DTOs HTTP (`engine/src/engine/api/schemas.py`)

Los DTOs HTTP de FastAPI **componen directamente** los modelos Pydantic v2 ya generados en `engine/src/engine/core/models/` (`Storyboard`, `Scene`, `SceneComposition`, `StylePackId`, `VoiceConfig`, `Job`, `JobStatus`, `JobType`, `Event`).

- **Por qué no se ejecuta `datamodel-codegen` sobre `contracts/openapi.yaml`:** durante el diseño se verificó en dry-run que `datamodel-codegen` al procesar los `$ref` externos (`./job.schema.json`, `./storyboard.schema.json`, `./event.schema.json`) genera un módulo `_internal.py` duplicado con colisiones de nombres en enums (`Status`, `Status1`, `Step`). Reutilizar `engine/core/models/` mantiene una sola definición Python por esquema de dominio.
- La fidelidad frente a `contracts/openapi.yaml` (rutas, códigos HTTP, campos requeridos, `additionalProperties: false` y `schema_version: "1.0.0"`) se verifica automáticamente en la suite de integración `engine/tests/test_phase2_integration.py` (`T-016`).

### 4.4 Manejo uniforme de errores (`engine/src/engine/api/errors.py`)

Todas las respuestas `400`, `401`, `404`, `409`, `422` y `500` devuelven estrictamente `ErrorResponse`:

```json
{
  "schema_version": "1.0.0",
  "code": "CATALOG_VALIDATION_ERROR",
  "message": "Descripción legible para el usuario",
  "details": "Contexto técnico opcional o null"
}
```

| Origen de error | HTTP | `code` |
| --- | --- | --- |
| Token ausente o inválido | `401` | `UNAUTHORIZED` |
| Proyecto, escena o trabajo inexistente | `404` | `NOT_FOUND` |
| Trabajo activo impide borrar/encolar o transición inválida | `409` | `CONFLICT` |
| `CatalogValidationError` | `422` | `CATALOG_VALIDATION_ERROR` |
| `RequestValidationError` (Pydantic/FastAPI) | `422` | `VALIDATION_ERROR` |
| Solicitud mal formada | `400` | `BAD_REQUEST` |
| Excepción no controlada | `500` | `INTERNAL_ERROR` |

### 4.5 Tabla completa de endpoints (`contracts/openapi.yaml`)

| Método y ruta | Auth | Estado OK | Responsabilidad y reglas clave |
| --- | --- | --- | --- |
| `GET /health` | Opcional | `200` | Sondea GPU mediante `nvidia-smi` externo **sin inicializar CUDA en el proceso principal** (`busy` viene de `JobWorker.gpu_busy`). Verifica `sqlite`, `kokoro_model`, `whisper_model`, `node`, `remotion_browser` y `ffmpeg`. Devuelve `status: "ok"` solo si `data_dir_ready=True` y las 6 dependencias están disponibles; si no `"degraded"`. |
| `POST /shutdown` | Bearer | `202` | Emite `engine.shutting_down`, detiene ordenadamente `JobWorker` (devolviendo trabajo `running` a `pending`), ejecuta `checkpoint_wal()` y dispara el cierre de Uvicorn (`should_exit = True`, hook inyectable en pruebas). |
| `GET /catalog` | Bearer | `200` | Lee `render/src/remotion/catalog.json` y transforma los diccionarios `stylePacks`, `templates`, `characters`, `props` y `cards` en arrays de objetos `[{"id": k, **v}, ...]` para cumplir `CatalogResponse`, preservando `colorTokens`, `angles`, `expressions` y `poses`. |
| `GET /projects` | Bearer | `200` | Lista todos los proyectos (`ProjectListResponse`). |
| `POST /projects` | Bearer | `201` | Crea proyecto en BD (`status='draft'`, `config_json` con `stylePack`, `targetDurationSec`, `fps`, `voice`) y prepara el workspace `<LAINA_DATA_DIR>/projects/<id>/`. |
| `GET /projects/{project_id}` | Bearer | `200` | Obtiene proyecto con `storyboard` actual o `null`. `404` si no existe. |
| `PATCH /projects/{project_id}` | Bearer | `200` | Actualiza metadatos y `config_json`. Si ya existe storyboard: propaga cambios, valida `stylePack` contra catálogo (`422` si inválido) e invalida `audio`/`actualDurationSec`/`captions` solo en las escenas cuyo `hash_audio` cambie si se modificó `voice`. |
| `DELETE /projects/{project_id}` | Bearer | `204` | `409` si tiene trabajo activo (`pending`/`running`). Elimina registro en BD (cascada en `jobs`) y su directorio `<LAINA_DATA_DIR>/projects/<id>/`. |
| `POST /projects/{project_id}/script:generate` | Bearer | `202` | `409` si hay trabajo activo. Encola `JobType.script` guardando `instructions`, `stylePack` y `targetDurationSec` en `payload_json`, emite `job.created` y despierta al worker. |
| `GET /projects/{project_id}/scenes` | Bearer | `200` | Devuelve las escenas ordenadas por `order` (`SceneListResponse`; lista vacía si no hay storyboard aún). |
| `PATCH /projects/{project_id}/scenes/{scene_id}` | Bearer | `200` | Valida la escena resultante con `CatalogValidator.validate_scene` (`422` si inválido). Si cambia `narration`, invalida `audio`, `actualDurationSec` y `captions` **solo de esa escena**. Persiste BD + `<workspace>/storyboard.json` atómicamente. |
| `POST /projects/{project_id}/scenes/{scene_id}/regenerate` | Bearer | `202` | `409` si hay trabajo activo; `404` si no existe proyecto o escena. Encola `JobType.scene_regenerate` con `scene_ids=[scene_id]` y `steps` en `payload_json`, emite `job.created` y despierta al worker. |
| `GET /jobs` | Bearer | `200` | Lista trabajos filtrables por `?project_id=` y `?status=`. |
| `POST /jobs` | Bearer | `202` | Valida proyecto, prerrequisitos del tipo de trabajo (p. ej. storyboard existente para `tts`/`transcribe`/`render`, `scene_ids` válidos para `scene_regenerate`) y `409` si hay trabajo activo. Encola, emite `job.created` y despierta al worker. |
| `GET /jobs/{job_id}` | Bearer | `200` | Detalle del trabajo conforme a `job.schema.json`. `404` si no existe. |
| `POST /jobs/{job_id}/cancel` | Bearer | `200` | `409` si el trabajo ya está en `done`/`failed`/`cancelled`. Si está `pending`, lo marca `cancelled` en BD. Si está `running`, señala cancelación cooperativa al `JobWorker`. Emite `job.cancelled`. |
| `POST /jobs/{job_id}/retry` | Bearer | `202` | Solo desde `failed` o `cancelled` (`409` en otro caso o si ya hay otro trabajo activo del mismo proyecto). Reencola, limpia `error`/OOM, incrementa `attempt`, emite `job.created` y despierta al worker. |
| `GET /ws/events` | Query o Bearer | `101` | Flujo WebSocket JSON de eventos conformes a `event.schema.json`, filtrable con `?job_id=`. |

### 4.6 Workspace por proyecto

```text
<LAINA_DATA_DIR>/
  laina.sqlite3              # Base de datos SQLite (WAL)
  laina.sqlite3-wal          # Write-Ahead Log
  laina.sqlite3-shm          # Shared memory index
  projects/
    <project_id>/
      storyboard.json        # Escritura atómica (.tmp -> os.replace)
      audio/
        <sceneId>-<hash16>.wav
      output/
        video.mp4
```

---

## 5. Progreso en tiempo real por WebSocket (`EventBus` y `/ws/events`)

Implementado en `engine/src/engine/api/events.py` y `engine/src/engine/api/routes/events.py`:

- **Secuencia global monótona (`seq`):** `EventBus` mantiene un contador interno protegido por lock que asigna `seq` creciente a cada evento emitido durante la sesión, sobrescribiendo el `seq` local del `Pipeline` para garantizar un orden total sin duplicados ni retrocesos entre trabajos.
- **Validación de contrato:** todo mensaje publicado se valida como instancia de `engine.core.models.event.Event` (`contracts/event.schema.json`, `schema_version: "1.0.0"`, `additionalProperties: false`) y se serializa con `model_dump_json()`.
- **Aislamiento de clientes lentos:** cada suscripción WebSocket recibe una `asyncio.Queue(maxsize=256)`. Si la cola se llena, el bus descarta el evento más antiguo o desconecta al suscriptor lento sin bloquear jamás al `JobWorker` ni al resto de clientes.
- **Métodos principales:**
  - `emit(type_, message, *, job_id=None, project_id=None, phase=None, progress=None, scene_id=None, payload=None) -> Event`
  - `publish_from_pipeline(event: Event, *, job_id: str, project_id: str) -> Event`
  - `subscribe(job_id: str | None = None)` (context manager asíncrono)
- **Filtro `?job_id=<id>`:** cuando el cliente pasa `job_id`, solo recibe eventos cuyo `event.job_id == job_id`.
- **Eventos de sistema:**
  - `engine.heartbeat` emitido periódicamente (intervalo configurable, default `15 s`).
  - `engine.shutting_down` emitido al iniciar `POST /shutdown`.

---

## 6. Worker en segundo plano, extensión de `Pipeline` y recuperación

### 6.1 Extensión compatible de `engine/src/engine/core/pipeline.py`

Se respeta estrictamente la Regla 1 (`core/` nunca importa `providers/`) y se mantiene intacta la firma pública de `Pipeline.run(...)` para `cli.py` y `test_pipeline.py`.

1. **Nueva excepción en `engine/src/engine/core/errors.py`:** `JobCancelledError(LainaError)` con `code = "JOB_CANCELLED"`.
2. **Parámetros opcionales en `Pipeline.__init__`:**
   - `job_id: str | None = None`
   - `project_id: str | None = None`
   - `cancel_check: Callable[[], bool] | None = None`
   - `on_checkpoint: Callable[[Storyboard, JobPhase, float], None] | None = None`
3. **Nuevo método `Pipeline.run_phases(...)`:**
   ```python
   async def run_phases(
       self,
       phases: Sequence[JobPhase],
       *,
       topic: str | None = None,
       storyboard: Storyboard | None = None,
       scene_ids: Sequence[str] | None = None,
       output_path: Path | None = None,
       force_scene_steps: Sequence[str] | None = None,
   ) -> PipelineResult:
   ```
   - Ejecuta exclusivamente las fases solicitadas en orden estricto (`script` → `tts` → `transcribe` → `render`).
   - En `scene_regenerate`: limpia `audio`/`actualDurationSec`/`captions` únicamente en las escenas listadas en `scene_ids` (según `force_scene_steps`), dejando intacta la caché del resto.
   - Evalúa `cancel_check()` antes de iniciar cada fase y antes de procesar cada escena en `tts` y `transcribe`; si devuelve `True`, lanza `JobCancelledError`.
   - Persiste `<workspace>/storyboard.json` de forma **atómica** (escribir archivo temporal en el mismo directorio y ejecutar `os.replace`) tras cada escena en `tts`/`transcribe` y tras cada fase.
   - Invoca `on_checkpoint(storyboard, phase, progress)` en los mismos puntos para sincronizar SQLite antes de continuar.
   - Inspecciona `last_fallback_profile` tanto en `transcriber` como en `renderer` para poblar `oom_retried` y `oom_fallback_profile`.

### 6.2 `JobWorker` (`engine/src/engine/workers/job_worker.py`)

- **Concurrencia estricta:** un único bucle secuencial (`max_workers = 1`) para garantizar que nunca se solapen dos cargas de GPU en la RTX 3060 Ti (8 GB VRAM).
- **Activación:** `asyncio.Event` disparado por `wake()` al encolar o reintentar un trabajo, más polling de respaldo cada `2.0 s`.
- **Arranque (`start()`):** ejecuta `job_repo.recover_interrupted_jobs()` y llama a `wake()` para retomar inmediatamente los trabajos interrumpidos o pendientes.
- **Apagado (`stop(grace_timeout_sec=5.0)`):** activa `_shutting_down = True`, señala al trabajo en curso que se interrumpa cooperativamente y espera su cierre limpio. Al distinguir `_shutting_down` de una cancelación explícita (`_cancelled_job_ids`):
  - Si fue **cancelación**, marca `cancelled` y emite `job.cancelled`.
  - Si fue **shutdown**, ejecuta `requeue_on_shutdown()` devolviendo el trabajo a `pending` para que el siguiente arranque lo retome desde el último checkpoint.
- **Visibilidad de GPU:** expone `gpu_busy: bool`, que pasa a `True` únicamente durante las fases `transcribe` y `render` y es leída por `GET /health`.
- **Fábrica de proveedores (`engine/src/engine/api/dependencies.py`):** composition root de la API (análogo a `cli.py`).
  - Producción: `GeminiScriptProvider` (o `MockScriptProvider` si `LAINA_USE_MOCK_SCRIPT=true`), `KokoroTTSProvider` (o `EdgeTTSProvider` si `storyboard.voice.provider == "edge_tts"`), `FasterWhisperTranscriber`, `RemotionRenderer`.
  - Pruebas: permite inyectar fábricas deterministas sin GPU ni red.

### 6.3 Mapeo de `JobType` a fases del `Pipeline`

| `JobType` | Fases ejecutadas | Requiere storyboard previo |
| --- | --- | --- |
| `full_pipeline` | `[script?, tts, transcribe, render]` (`script` solo si no existe storyboard) | No |
| `script` | `[script]` | No |
| `tts` | `[tts]` | Sí |
| `transcribe` | `[transcribe]` | Sí |
| `render` | `[render]` | Sí |
| `scene_regenerate` | Subconjunto de `[tts, transcribe, render]` según `payload_json.steps` | Sí + `scene_ids` válidos |

### 6.4 Transiciones de estado `Job` ↔ `Project`

| Evento / resultado | `Job.status` | `Project.status` |
| --- | --- | --- |
| Trabajo `script` termina OK | `done` | `ready` |
| Trabajo `tts` / `transcribe` termina OK | `done` | `ready` |
| Trabajo `full_pipeline` / `render` / `scene_regenerate` con `render` en curso | `running` | `rendering` |
| Trabajo `full_pipeline` / `render` / `scene_regenerate` (con `render`) termina OK | `done` | `done` |
| Trabajo termina con error | `failed` | `failed` |
| Trabajo cancelado por usuario | `cancelled` | `ready` si tiene storyboard, si no `draft` |
| Trabajo devuelto a `pending` por `POST /shutdown` | `pending` | Conserva estado previo (`ready`/`rendering`) |

---

## 7. Secuencia de tareas atómicas (`tasks/T-010` – `T-016`)

| ID | Título | Depende de | Entregables principales | Verificación |
| --- | --- | --- | --- | --- |
| `T-010` | Capa de persistencia SQLite (WAL), SQLAlchemy 2 y Alembic | Fase 1 | `pyproject.toml`, `config.py`, `db/*`, `alembic.ini`, `test_db_queue.py` | `uv run pytest tests/test_db_queue.py -v` |
| `T-011` | Bus de eventos tipado y canal WebSocket `/ws/events` | `T-010` | `api/auth.py`, `api/events.py`, `api/routes/events.py`, `test_ws_events.py` | `uv run pytest tests/test_ws_events.py -v` |
| `T-012` | Núcleo FastAPI, autenticación, `/health`, `/shutdown`, `/catalog` y puerto dinámico | `T-010`, `T-011` | `api/schemas.py`, `api/errors.py`, `api/health.py`, `api/app.py`, `api/server.py`, `test_api_system.py` | `uv run pytest tests/test_api_system.py -v` |
| `T-013` | Endpoints REST de proyectos y edición validada de escenas | `T-012` | `api/routes/projects.py`, `api/routes/scenes.py`, `test_api_projects_scenes.py` | `uv run pytest tests/test_api_projects_scenes.py -v` |
| `T-014` | Endpoints REST de la cola persistente de trabajos (`/jobs`) | `T-012`, `T-013` | `api/routes/jobs.py`, `test_api_jobs.py` | `uv run pytest tests/test_api_jobs.py -v` |
| `T-015` | Extensión incremental de `Pipeline` y worker persistente con recuperación | `T-010`–`T-014` | `core/errors.py`, `core/pipeline.py`, `workers/job_worker.py`, `api/dependencies.py`, `test_job_worker.py` | `uv run pytest tests/test_pipeline.py tests/test_job_worker.py -v` |
| `T-016` | Pruebas E2E de Fase 2, conformidad OpenAPI y recuperación tras reinicio | `T-015` | `tests/test_phase2_integration.py`, `docs/phase-2-report.md` | `uv run pytest tests/test_phase2_integration.py -v && uv run pytest -q` |

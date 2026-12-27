# Informe de Fase 2 — Pruebas E2E, conformidad OpenAPI y recuperación tras reinicio

- **Tarea:** `T-016` — Pruebas E2E de Fase 2, conformidad OpenAPI y recuperación tras reinicio
- **Fecha:** 2026-12-26
- **Estado:** implementación y verificación completas (`hecha`).

---

## 1. Resumen

Se implementó la suite de integración de extremo a extremo
`engine/tests/test_phase2_integration.py` con **5 pruebas** que validan el
criterio de aceptación de la Fase 2 (`SPEC_Laina.md` §10):

1. Un trabajo `full_pipeline` encolado por REST se ejecuta en un **servidor
   uvicorn real** enlazado a `127.0.0.1:0` con `LAINA_DATA_DIR` y
   `LAINA_SESSION_TOKEN` aislados y proveedores dobles deterministas inyectados
   (sin GPU ni red).
2. El progreso se observa por **REST** (`/jobs/{id}`, `/projects/{id}`,
   `/projects/{id}/scenes`) y por **WebSocket real** `/ws/events` filtrado por
   `job_id`, con eventos conformes a `contracts/event.schema.json` y `seq`
   estrictamente monótono.
3. Tras una **muerte abrupta simulada del worker** quedando el registro
   `running` en SQLite WAL, una segunda instancia sobre el mismo
   `LAINA_DATA_DIR` **retoma automáticamente** el trabajo, reutiliza el audio ya
   sintetizado (`cache_hit` por `contentHash`) y los subtítulos persistidos
   (no re-transcribe `scene-01`) y finaliza en `done` con el proyecto actualizado.
4. El apagado ordenado por **`POST /shutdown`** devuelve el trabajo en curso a
   `pending` conservando checkpoints; la siguiente instancia lo completa
   reutilizando la caché de las escenas ya sintetizadas.
5. Se verifica la **conformidad contractual** frente a `contracts/openapi.yaml`
   y los tres JSON Schema de dominio: rutas, métodos, códigos HTTP,
   `schema_version: "1.0.0"`, `additionalProperties: false` y
   `event.schema.json` en cada evento emitido.

Tras cerrar el hallazgo de `artifacts` (§4), el contrato `contracts/job.schema.json`
declara el campo como nullable (`anyOf: [JobArtifacts, null]`), se regeneraron los
tipos TypeScript derivados y la validación de respuestas HTTP es estrictamente
conforme al contrato, sin tolerancias temporales a `null`.

---

## 2. Archivos creados / modificados

| Archivo | Cambio |
| --- | --- |
| `contracts/job.schema.json` | **Modificado.** `artifacts` pasa de `$ref` no nullable a `anyOf: [JobArtifacts, null]` con `default: null`, coherente con los demás campos opcionales anulables del esquema. |
| `render/src/types/job.generated.ts` | **Regenerado.** `artifacts?: JobArtifacts \| null`. |
| `render/src/types/api.generated.ts` | **Regenerado.** `artifacts: JobArtifacts \| null` en el esquema `Job` de OpenAPI. |
| `engine/tests/test_phase2_integration.py` | **Creado y ajustado.** Suite E2E de Fase 2, conformidad OpenAPI/JSON Schema y recuperación tras reinicio (5 pruebas); se eliminó la tolerancia temporal a `null` opcional para validar respuestas con la misma estrictez que los eventos. |
| `docs/phase-2-report.md` | **Creado y actualizado.** Este informe con diseño, hallazgo resuelto y resultados reales de verificación. |
| `tasks/T-016-pruebas-integracion-fase-2-y-recuperacion-reinicio.md` | **Modificado solo en frontmatter YAML:** `estado: pendiente` → `en_curso` → `en_revision` → `hecha`. |

`engine/src/engine/core/models/job.py` se regeneró con `datamodel-codegen` sin
cambios de contenido (ya exponía `artifacts: JobArtifacts | None = None`).

---

## 3. Diseño de la suite (`engine/tests/test_phase2_integration.py`)

### 3.1 Servidor real e inyección determinista

- `LiveEngineServer` crea un socket TCP con `create_loopback_socket(0)` (bind
  exclusivo en `127.0.0.1`, puerto efímero del SO), construye la app con
  `create_app(settings=..., event_bus=...)` y ejecuta un `uvicorn.Server` real en
  un hilo del test, con `shutdown_hook` conectado a `server.should_exit` igual
  que `engine/api/server.py`.
- Los proveedores concretos se sustituyen inyectando una fábrica determinista en
  `engine.api.app.ProviderFactory` (`monkeypatch`): guion (`MockScriptProvider`
  pregenerado y validado contra `catalog.json`), TTS con caché real en disco por
  `contentHash`, transcriptor con timestamps y renderer de marcador MP4.
- `EventStreamCollector` usa el cliente WebSocket síncrono de `websockets`
  (`?token=` y `?job_id=`), y `RecordingEventBus` conserva todos los eventos
  emitidos para validar el flujo completo aunque el WebSocket se conecte después.

### 3.2 Escenarios E2E

| Prueba | Cobertura |
| --- | --- |
| `test_full_pipeline_recovers_after_abrupt_restart_reusing_scene_cache` | Instancia 1: crea proyecto y encola `full_pipeline`; completa las 4 pistas de voz y `scene-01` transcrita, y simula caída abrupta del worker en `scene-02` (`CancelledError`). Verifica `running`, `attempt=1`, checkpoint parcial, 4 WAV, `storyboard.json`, `journal_mode=wal` y eventos WS. `POST /shutdown` cierra el proceso dejando el trabajo `running`. Instancia 2 sobre el mismo `LAINA_DATA_DIR`: `recover_interrupted_jobs` lo pasa a `pending` (`attempt=2`) y lo retoma; confirma `cache_hit` en las 4 escenas TTS, omisión de `scene-01` en transcripción, render único, `GET /jobs/{id}` en `done` y proyecto `done` con `output/video.mp4`. |
| `test_post_shutdown_requeues_running_job_and_second_instance_completes` | Bloquea la primera síntesis TTS, solicita `POST /shutdown` desde otro hilo y confirma la señal cooperativa; el trabajo queda `pending`, `attempt=1`, con `scene-01` sintetizada y sin render. Instancia 2 lo completa reutilizando `scene-01` y sintetizando solo `scene-02..04`. |
| `test_contracts_declare_schema_version_and_closed_objects` | Verifica en `contracts/*.schema.json`: `$schema` 2020-12, `schema_version` requerido con `const "1.0.0"`, `additionalProperties: false`. En `openapi.yaml`: OpenAPI 3.1, versión `1.0.0`, servidor `127.0.0.1` y objetos cerrados (salvo `CatalogResponse`, que por contrato admite los campos extra del catálogo). |
| `test_openapi_routes_and_methods_match_app_router` | Compara el conjunto exacto `(método, ruta)` del contrato (incluido `GET /ws/events`) contra el router real de FastAPI y contra `app.openapi()`. |
| `test_openapi_endpoints_status_codes_and_closed_payloads` | Ejercita **todas las operaciones** de `openapi.yaml` con respuestas reales y valida cada una: códigos `200/201/202/204/401/404/409/422`, cuerpo contra el schema del contrato, `schema_version`, rechazo de propiedades extra en objetos cerrados, y rechazo de campos extra en peticiones. Incluye el `401` del handshake WebSocket con `ErrorResponse`. |

### 3.3 Validador de contratos sin dependencias nuevas

Al no estar `jsonschema` en `pyproject.toml` (y no poder modificarlo en esta
tarea), la prueba incorpora un validador JSON Schema 2020-12 mínimo que soporta
`$ref` locales y externos (`openapi.yaml` → `./job.schema.json`,
`./storyboard.schema.json#/$defs/...`), `anyOf`, `oneOf`, `const`, `enum`,
`type` simple/múltiple, `required`, `properties`,
`additionalProperties: false`, `items`, longitudes, `pattern`, `minimum`,
`maximum` y `format: date-time`. Los eventos se validan además con el modelo
Pydantic generado `engine.core.models.event.Event`.

---

## 4. Hallazgo de contrato detectado y resuelto

`contracts/job.schema.json` definía la propiedad opcional `artifacts` con
`$ref: "#/$defs/JobArtifacts"` (tipo `object`) sin rama `null`. Sin embargo, el
DTO generado `Job` (`engine/src/engine/core/models/job.py`) serializaba
`"artifacts": null` cuando el trabajo aún no tenía artefactos (por ejemplo al
encolarse), tal como se observa en `POST /jobs` y `GET /jobs/{id}` antes de
completar. La suite toleraba temporalmente `null` en propiedades opcionales no
requeridas únicamente en respuestas HTTP.

**Resolución aplicada:** se declaró `artifacts` como
`anyOf: [JobArtifacts, null]` con `default: null` en `contracts/job.schema.json`,
siguiendo el mismo patrón ya usado por `oom_fallback_profile`, `error` y
`scene_ids`, y coherente con el DTO Pydantic y la columna nullable
`artifacts_json` de SQLite. Se regeneraron los tipos derivados
(`render/src/types/job.generated.ts` y `render/src/types/api.generated.ts`) con
el codegen del proyecto; no fue necesario modificar código de producción ni
serialización de rutas.

Se retiró por completo `allow_optional_null` del validador de
`engine/tests/test_phase2_integration.py`: las respuestas HTTP, los eventos y los
cuerpos de error se validan ahora estrictamente contra los JSON Schema/OpenAPI,
sin aceptar `null` fuera del contrato.

---

## 5. Verificación ejecutada (resultados reales)

Entorno: Windows, Python 3.11.18, `uv run pytest` en `engine/`.

```powershell
cd engine
uv run pytest tests/test_phase2_integration.py -v
```

Resultado:

```text
5 passed in 4.34s
```

```powershell
cd engine
uv run pytest -q
```

Resultado:

```text
192 passed in 23.88s
```

- Suite previa de Fase 1 + Fase 2: **187 pruebas**, sin regresiones.
- Suite nueva `T-016`: **5 pruebas**; total **192 pruebas** en verde.
- Se ejecutaron corridas completas adicionales de la suite total (192/192) y de
  la suite nueva (5/5) para comprobar estabilidad de los escenarios con sockets,
  WebSocket y SQLite WAL.

Criterios confirmados:

- El trabajo interrumpido queda `running` en SQLite con `journal_mode=wal` y es
  retomado automáticamente por la nueva instancia hasta `done`.
- Las escenas ya completadas se reutilizan: TTS sin nueva síntesis (`cache_hit`)
  y transcripción que omite escenas con subtítulos persistidos.
- Todos los eventos emitidos (bus y WebSocket real) cumplen
  `event.schema.json` con `seq` monótono creciente.
- Las respuestas HTTP y rutas/métodos cumplen estrictamente
  `contracts/openapi.yaml` con `schema_version: "1.0.0"`,
  `additionalProperties: false` y sin tolerancias a `null` fuera de contrato;
  `artifacts` es nullable explícitamente en `contracts/job.schema.json`.

# Informe de Fase 3 — Interfaz de escritorio, flujo E2E y cierre sin huérfanos

- **Tarea:** `T-024` — Pruebas E2E de Fase 3, cierre sin huérfanos e informe
- **Fecha:** 2026-12-27
- **Estado:** implementación y verificación completas (`en_revision`).
- **Criterio validado (`SPEC_Laina.md` §10):** *«El flujo completo funciona desde la app»*: tema → crear proyecto → generar guion → editar escena validada contra `catalog.json` → vista previa con Remotion Player → regenerar una escena sin rehacer el video entero → render del MP4 → eventos reales por `/ws/events` → streaming `Range`/`206` del MP4 final, más arranque/apagado ordenado del motor y cero procesos huérfanos tras cierre abrupto en Windows.

---

## 1. Resumen

Se incorporaron las dos pruebas de extremo a extremo de cierre de Fase 3 y la documentación de la fase:

1. **E2E Frontend ↔ motor FastAPI real** (`app-desktop/src/e2e/phase3Flow.test.tsx`): renderiza la aplicación real en jsdom, levanta un subproceso Python con el servidor FastAPI/uvicorn real en `127.0.0.1:0` y `LAINA_DATA_DIR`/`LAINA_SESSION_TOKEN` aislados, sustituye únicamente los cuatro proveedores de dominio por dobles deterministas sin GPU ni red, y recorre desde la interfaz todo el flujo de Fase 3, incluyendo WebSocket real, validación de catálogo, regeneración por escena y streaming `Range` del MP4.
2. **Ciclo de vida Rust ↔ motor real** (`app-desktop/src-tauri/tests/engine_lifecycle.rs`): arranca el motor real bajo el `EngineManager`/`WindowsJobObject`, valida handshake `engine.listening` + `GET /health`, crea un proyecto por REST, comprueba apagado ordenado con `POST /shutdown` y persistencia SQLite WAL, y verifica el cierre abrupto liberando el Job Object con **0 procesos huérfanos**.

No fue necesario modificar código de producción ni contratos: la implementación existente (`engine/`, `render/`, `app-desktop/src/` y `app-desktop/src-tauri/src/`) ya cumple el flujo; las pruebas detectaron únicamente particularidades del entorno de pruebas documentadas en §4.

---

## 2. Archivos creados / modificados

| Archivo | Cambio |
| --- | --- |
| `app-desktop/src/e2e/phase3Flow.test.tsx` | **Creado.** Prueba E2E de flujo completo Frontend ↔ FastAPI real (1 test, timeout 120 s, limpieza garantizada de servidor y directorio temporal). |
| `app-desktop/src-tauri/tests/engine_lifecycle.rs` | **Creado.** Pruebas de integración de ciclo de vida Rust ↔ motor real (2 tests: apagado ordenado con WAL y cierre abrupto con Job Object). |
| `docs/phase-3-report.md` | **Creado.** Este informe con diseño, hallazgos y resultados reales. |
| `docs/architecture.md` | **Modificado.** Referencia al diseño detallado y cierre de Fase 3 (`docs/phase-3-architecture.md`, `docs/phase-3-report.md`). |
| `project.md` | **Modificado.** Tabla de fases actualizada con el rango de tareas de Fases 2 y 3 (`T-010`–`T-024`) y enlace al informe de cierre. |
| `tasks/T-024-pruebas-e2e-fase-3-cierre-sin-huerfanos-e-informe.md` | **Modificado solo en frontmatter YAML:** `estado: pendiente` → `en_curso` → `en_revision`. |

---

## 3. Diseño de las pruebas

### 3.1 E2E Frontend ↔ motor FastAPI real (`phase3Flow.test.tsx`)

**Servidor real con proveedores deterministas.** El test genera un pequeño bootstrap Python temporal (`e2e_bootstrap.py`) que:

- importa la aplicación real `engine.api.app.create_app` y el protocolo de escucha de `engine.api.server` (`create_loopback_socket`, `format_listening_event`);
- sustituye en el proceso del test únicamente `engine.api.app.ProviderFactory` por una fábrica determinista que construye el `Pipeline` real con:
  - guion: `MockScriptProvider` real (valida contra `catalog.json`, sin red);
  - TTS: WAV silencioso determinista por escena con `hash_audio` real y caché por `contentHash`;
  - transcripción: `CaptionWord` deterministas;
  - render: MP4 sintético determinista de 8192 bytes con cabecera `ftyp`;
- registra cada llamada de proveedor en `provider_calls.jsonl` para verificar la ejecución por escena;
- arranca `uvicorn.Server` real con `lifespan="on"` (migraciones Alembic, SQLite WAL, `JobWorker`, `EventBus`, WebSocket `/ws/events`) en `127.0.0.1:0` y anuncia el puerto por stdout con `{"event":"engine.listening",...}`;
- usa `LAINA_DATA_DIR` temporal, `LAINA_SESSION_TOKEN` aleatorio aislado y `LAINA_ENGINE_PORT=0`.

La UI consume el motor a través de `VITE_LAINA_ENGINE_URL` y `VITE_LAINA_SESSION_TOKEN` (`import.meta.env`) sin mocks de `fetch` ni de WebSocket: el tráfico REST y el canal `/ws/events` son reales contra `127.0.0.1`.

**Recorrido verificado desde la interfaz:**

1. **Crear proyecto** en `Nuevo proyecto` (tema, título y Style Pack cargado de `GET /catalog` real) y abrir el estudio.
2. **Generar guion** desde el formulario del editor; el trabajo `script` se encola y completa por el worker real, aparecen las 4 escenas del `MockScriptProvider` y el proyecto se refresca por eventos WebSocket reales.
3. **Vista previa Remotion Player real:** se monta la composición real `render/src/remotion/templates/StoryboardVideo` a través de `PreviewPanel`/`PreviewComposition` (sin mock de `@remotion/player`), con `1200 fotogramas · 30 fps` (4 escenas × 10 s × 30 fps) y contenido textual propio de la plantilla renderizado.
4. **Editar escena:** los selectores de composición provienen de `GET /catalog` (`editorial`, `neobrutalism`, sin colores libres); al editar la narración aparece `Borrador sin guardar` en editor y vista previa; `Guardar cambios` ejecuta `PATCH /projects/{id}/scenes/scene-01` y persiste la narración. Además se comprueba que un `PATCH` con `characterColorToken: "#ff0000"` es rechazado por el motor real con `422 CATALOG_VALIDATION_ERROR`.
5. **Regenerar una escena:** se desmarca `render (video)` y se pulsa `Regenerar escena` (`POST /scenes/scene-01/regenerate` con `steps: ["tts","transcribe"]`). El registro de proveedores confirma que solo se sintetizó `scene-01` (1 TTS, 1 transcripción, 0 renders), que las demás escenas conservaron `audio: null` y que la UI muestra `Voz lista` y `Subtítulos listos` para la escena regenerada.
6. **Completar render:** `Render (render)` encola el trabajo `render`; el renderer determinista se invoca una sola vez con las 4 escenas, el proyecto queda `status: "done"` y `output_video_path: "output/video.mp4"`.
7. **Eventos reales `/ws/events`:** el log de eventos de la UI muestra `job.created`, `job.completed` (≥ 3 trabajos) y `job.scene_completed` (≥ 2) recibidos por WebSocket real con secuencia monótona.
8. **MP4 Final con streaming:** al aparecer `project.output_video_path` se habilita la pestaña **MP4 Final**; `<video data-testid="output-video">` usa la URL `GET /projects/{id}/media?path=output%2Fvideo.mp4&token=…`. Una petición `Range: bytes=0-1023` devuelve `206`, `Accept-Ranges: bytes`, `Content-Range: bytes 0-1023/8192`, `Content-Type: video/mp4` y 1024 bytes con cabecera `ftyp`; la petición completa devuelve `200` y 8192 bytes.

**Aislamiento y limpieza.** El test detiene el servidor con `POST /shutdown` autenticado en `finally`, espera la salida del subproceso (con `kill()` de respaldo a los 8 s), desmonta React, restaura variables de entorno/globales y elimina el directorio temporal con reintentos. También verifica que el stderr del motor no contiene el token de sesión.

### 3.2 Ciclo de vida Rust ↔ motor real (`engine_lifecycle.rs`)

Ambas pruebas comparten un mutex de entorno para serializar los cambios de variables de proceso y las restauran con RAII (`EnvGuard`); usan `LAINA_DATA_DIR` temporal y resuelven el motor con `resolve_launch` (`engine/.venv/Scripts/python.exe -m engine.api.server`, sin rutas fijas en código).

| Prueba | Cobertura |
| --- | --- |
| `engine_manager_lifecycle_handshake_health_ordered_shutdown_and_wal` | `EngineManager::with_timeouts(30s, 8s).start()` lanza el motor real; verifica estado `ready`, puerto > 0, `base_url`/`ws_url` loopback y token hexadecimal de 64 caracteres. Consulta `GET /health` (`200`, `schema_version: "1.0.0"`, `data_dir_ready: true`), crea un proyecto vía `POST /projects` con `Authorization: Bearer`, comprueba la cabecera SQLite (`journal_mode` WAL en bytes 18/19 = `2,2`), ejecuta `manager.shutdown()` (`POST /shutdown` + `wal_checkpoint(TRUNCATE)`), verifica que `/health` deja de responder, que `-wal` queda vacío si existe y que, mediante el `sqlite3` del propio venv, `PRAGMA journal_mode` devuelve `wal` y el proyecto persiste (`COUNT(*) = 1`). |
| `abrupt_job_object_close_leaves_zero_orphan_engine_processes` | Lanza el motor real con `resolve_launch`, lo asigna inmediatamente a un `WindowsJobObject` nuevo (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) y valida el handshake `engine.listening` por stdout y `GET /health` (`200`). Sin enviar `POST /shutdown`, hace `drop(job)` y comprueba en ≤ 5 s que el proceso hijo termina (`try_wait`), que su PID ya no aparece en `tasklist /FI "PID eq <pid>" /NH /FO CSV` (0 huérfanos) y que el puerto `/health` deja de responder. |

---

## 4. Hallazgos y decisiones de las pruebas

1. **WebSocket en jsdom + Node 24:** el `WebSocket` global de undici choca con el `Event` de jsdom en Vitest (`ERR_INVALID_ARG_TYPE` en `dispatchEvent`). La prueba usa la implementación `ws` (ya presente en `render/node_modules` como dependencia transitiva de Remotion) para el WebSocket real de `/ws/events`, sin sustituir el servidor ni el protocolo. No se modificó `vitest.config.ts` (fuera del alcance de `T-024`); si se desea centralizar en el futuro, bastaría un polyfill en `src/test/setup.ts`.
2. **Copias duplicadas de React/Remotion en `render/node_modules`:** `vite.config.ts` define `resolve.dedupe` para la app, pero `vitest.config.ts` no lo hereda, por lo que al montar el Remotion Player real en la prueba aparecía *Invalid hook call* entre `render/node_modules/react` y `app-desktop/node_modules/react`. Para no tocar configuración fuera de `T-024`, el propio archivo de prueba redirige con `vi.mock` las importaciones de `render/node_modules/{react,react/jsx-runtime,react/jsx-dev-runtime,remotion}` a las copias de `app-desktop`; así se comparte una única instancia de React y el contexto del Player. Se recomienda añadir `resolve.dedupe` también a `vitest.config.ts` en una tarea futura.
3. **Remotion Player en jsdom:** `StoryboardVideo` usa `useLocalFonts()` (`document.fonts`) y el Player usa APIs de navegador no implementadas por jsdom (`ResizeObserver`, `matchMedia`, `AudioContext`). La prueba instala polyfills mínimos para `ResizeObserver`/`matchMedia`/`document.fonts`; el aviso `AudioContext is not supported` de Remotion es informativo y no afecta al resultado. No se sustituye el Player ni la composición visual.
4. **Código de salida en cierre abrupto de Windows:** al liberar el `WindowsJobObject`, Windows termina el proceso del motor con código de salida `0` (no necesariamente no-cero). Por eso la aserción verifica la **terminación efectiva** y la ausencia del PID en `tasklist`, no el signo del código de salida.
5. **Traza benigna de asyncio en stderr al apagar:** durante el apagado del servidor uvicorn en Windows puede registrarse en stderr una traza de `_ProactorBasePipeTransport._call_connection_lost` (`socket.shutdown`). Es ruido conocido del loop proactor al cerrar el socket; las pruebas pasan y el código de salida del motor es limpio. No se modifica `engine/` en `T-024` (fuera de los archivos permitidos).

---

## 5. Arquitectura entregada en Fase 3 (resumen)

- **`app-desktop/` (Tauri v2 + React 19 + TypeScript + Vite + Tailwind v4):**
  - Host Rust (`src-tauri/`): `WindowsJobObject` RAII con `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `EngineManager` con puerto dinámico `127.0.0.1:0`, token criptográfico de sesión, handshake `engine.listening` + `GET /health`, apagado ordenado `POST /shutdown` con timeout de 6 s y cierre forzado de respaldo; comandos IPC limitados a integración con el SO (Regla 6).
  - Frontend (`src/`): cliente REST tipado desde contratos (`api/client.ts`), WebSocket con reconexión y `seq` (`api/wsClient.ts`), store/reducer reactivo (`state/`), gestión de proyectos, diagnóstico `/health`, editor de escenas con composición 100 % derivada de `catalog.json`, vista previa en vivo con Remotion Player reutilizando `render/src/remotion/`, pestaña MP4 Final con streaming `Range`/`206` y panel de cola/eventos con OOM/cancelar/reintentar.
- **`engine/` (FastAPI + SQLite WAL):** API local autenticada (`/health`, `/shutdown`, `/catalog`, `/projects`, escenas, `/jobs`, `/ws/events` y `GET /projects/{id}/media` con validación de contención y `Range`), cola persistente con `JobWorker` secuencial y recuperación tras reinicio, `Pipeline` por fases con caché incremental por escena.
- **`render/`:** composiciones y Style Packs HTML/CSS/SVG en `render/src/remotion/`, importados directamente por la app sin duplicación visual.
- **`contracts/`:** fuente de verdad JSON Schema 2020-12 + OpenAPI 3.1 con `schema_version` y tipos generados.

---

## 6. Verificación ejecutada (resultados reales)

Entorno: Windows, Node `v24.15.0`, Python 3.11 en `engine/.venv` gestionado con `uv`, Rust `1.101.0`.

### 6.1 Backend `engine/`

```powershell
cd engine
uv run pytest -q
```

Resultado real:

```text
222 passed in 29.62s
```

Sin regresiones: la suite previa de Fase 2 (192 pruebas) queda incluida y en verde junto con las pruebas añadidas en T-017 a T-023.

### 6.2 Render `render/`

```powershell
cd render
npm run typecheck
```

Resultado real: `tsc --noEmit` sin errores (código de salida 0).

### 6.3 Escritorio `app-desktop/`

```powershell
cd app-desktop
npm run typecheck
npm test -- --run
npm run build
```

Resultados reales:

- `npm run typecheck`: `tsc --noEmit` sin errores.
- `npm test -- --run`: `Test Files 13 passed (13)` / `Tests 85 passed (85)` (incluye `src/e2e/phase3Flow.test.tsx`, que pasa en ~4 s).
- `npm run build`: `✓ 81 modules transformed` y `✓ built in 1.90s`; salida en `dist/` (`index.html`, `assets/index-CdyqErbU.css` 22.13 kB, `assets/index-DP0PrFFX.js` 763.45 kB). Aviso informativo de Vite por tamaño de chunk > 500 kB, sin errores.

### 6.4 Host Rust `app-desktop/src-tauri/`

```powershell
cd app-desktop/src-tauri
cargo test -- --nocapture
```

Resultado real:

```text
Running unittests src\lib.rs
test result: ok. 17 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out

Running tests\engine_lifecycle.rs
test abrupt_job_object_close_leaves_zero_orphan_engine_processes ... ok
test engine_manager_lifecycle_handshake_health_ordered_shutdown_and_wal ... ok
test result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out
```

Total: **19 pruebas Rust en verde** (17 unitarias + 2 de integración). Las dos pruebas de integración usan el motor Python real y confirman handshake, `/health`, apagado ordenado con WAL persistido y **0 procesos huérfanos** al soltar el `WindowsJobObject`.

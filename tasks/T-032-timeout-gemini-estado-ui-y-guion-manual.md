---
id: T-032
titulo: "Timeout configurable en Gemini, estado running en la UI e importación manual de guion"
estado: en_revision
prioridad: alta
creada: 2026-12-28
---

## Objetivo
Resolver exactamente los 3 hallazgos documentados en `T-031` (`docs/phase-4-report.md` §5–§7) sin ampliar el alcance del MVP:

1. **Timeout configurable en `GeminiScriptProvider.generate()` (`engine/src/engine/providers/script_gemini.py`, líneas 331–368):**
   - Añadir `LAINA_GEMINI_TIMEOUT_SEC` en `engine/src/engine/config.py` (valor por defecto razonable de 60–120 s, p. ej. `90`, validado `> 0`) y documentarla en `docs/architecture.md` §8. Sin valores fijos de rutas ni claves en código.
   - Crear `genai.Client` con `http_options=types.HttpOptions(timeout=<ms>)` y envolver `await client.aio.models.generate_content(...)` con `asyncio.wait_for(..., timeout=...)`, permitiendo sobrescribir el timeout en `__init__` para pruebas sin red.
   - Capturar `asyncio.TimeoutError`/`TimeoutError` y lanzar `ScriptGenerationError` con código específico `SCRIPT_TIMEOUT` (mensaje claro indicando el timeout agotado y `details` saneado sin `GEMINI_API_KEY`). El `JobWorker` ya traduce cualquier `LainaError` a `JobError` con `retriable: true`, de modo que el trabajo pasa a `failed` en lugar de quedar `running` indefinidamente.
   - Añadir prueba unitaria en `engine/tests/test_script_providers.py` con un cliente falso que nunca responde y timeout corto: verificar `ScriptGenerationError`, código `SCRIPT_TIMEOUT`, finalización acotada y que la clave API nunca aparece en mensaje ni `details`; cubrir también la lectura de `LAINA_GEMINI_TIMEOUT_SEC` por entorno.

2. **Corregir `studioReducer.applyEvent` para reflejar `running` (`app-desktop/src/state/studioReducer.ts`):**
   - En los eventos `job.started` y `job.phase_changed`, actualizar el `status` del trabajo cuyo `id` coincide con `event.job_id` a `running`, además de actualizar `phase`, `progress` y `jobProgressById` como ya hace `updateJobPhaseProgress`/`updateJobProgress`. No crear trabajos inexistentes ni modificar el comportamiento del resto de eventos (`job.created` continúa en `pending`).
   - Añadir pruebas unitarias en `app-desktop/src/state/studioReducer.test.ts`: partiendo de un trabajo `pending`, `job.started` y `job.phase_changed` dejan `status === 'running'` (con fase/progreso actualizados), evitando que la tarjeta de `JobQueuePanel` se quede mostrando `Pendiente`.

3. **Permitir importar/pegar un guion manual en JSON validado contra `storyboard.schema.json` para desbloquear el E2E sin depender de Gemini:**
   - **Contrato:** añadir `POST /projects/{project_id}/script:import` en `contracts/openapi.yaml` (tag `Projects`, `operationId: importProjectScript`), con `requestBody` obligatorio `application/json` que referencia `./storyboard.schema.json`, respuesta `200` con `Project` (storyboard ya persistido) y errores `400`, `401`, `404`, `409` y `422` con `ErrorResponse`. Regenerar tipos con `.\scripts\codegen.ps1`; prohibido editar `*.generated.ts` a mano.
   - **Motor:** implementar el endpoint autenticado en `engine/src/engine/api/routes/projects.py`: validar el cuerpo como `Storyboard` Pydantic generado desde `storyboard.schema.json` (`422 VALIDATION_ERROR` si incumple esquema) y con `CatalogValidator` contra `catalog.json` (`422 CATALOG_VALIDATION_ERROR` si referencia assets/tokens inexistentes); `404` si el proyecto no existe y `409 CONFLICT` si tiene un trabajo activo. Persistir de forma atómica con `persist_storyboard_update` (SQLite + `<workspace>/storyboard.json`), dejar el proyecto en `status: "ready"` y sincronizar `title`/`topic` con el storyboard importado. No se invoca Gemini ni se encola trabajo de guion; con `storyboard` presente, el `full_pipeline` existente omite la fase `script` y ejecuta `tts → transcribe → render`.
   - **Probado en API:** ampliar `engine/tests/test_api_projects_scenes.py` y la conformidad de contrato en `engine/tests/test_phase2_integration.py` cubriendo importación válida (respuesta `Project`, `storyboard.json` persistido, `GET /projects/{id}/scenes` devuelve las escenas), `422 VALIDATION_ERROR` por esquema, `422 CATALOG_VALIDATION_ERROR` por asset fuera de catálogo, `401`, `404`, `409` con trabajo activo, y encolado posterior de `full_pipeline` sin fase `script`.
   - **Interfaz:** añadir `importProjectScript(projectId, storyboard)` en `app-desktop/src/api/client.ts` (y su caso en `client.test.ts`). En `SceneListPanel.tsx` (estado sin storyboard) ofrecer sección **Importar guion manual** con textarea para pegar JSON y selector de archivo `.json` que cargue el contenido; en `ProjectStudioView.tsx` manejar el envío con `POST /projects/{id}/script:import`. Un JSON sintácticamente inválido debe mostrar error local claro sin llamada HTTP; los `422 VALIDATION_ERROR`/`CATALOG_VALIDATION_ERROR` se muestran con `describeApiError`. Al importar con éxito, actualizar inmediatamente `activeProject`, `projects` y las escenas para habilitar las acciones de fase y el flujo completo. Añadir pruebas en `ProjectStudioView.test.tsx` (y `testFixtures.ts`) para pegado válido, JSON inválido, error de validación del backend y visualización de escenas tras importar.
   - **Documentación:** registrar el nuevo endpoint y `LAINA_GEMINI_TIMEOUT_SEC` en `docs/architecture.md` (§6/§7/§8 según corresponda).

> Alcance acotado: esta tarea solo cubre los 3 hallazgos anteriores. El reintento del E2E completo desde el `.exe` instalado, el cierre forzado y la desinstalación siguen perteneciendo a `T-031`.

## Dependencias
- `T-031` (hallazgos documentados en `docs/phase-4-report.md` §5–§7).
- `T-005` (`GeminiScriptProvider`), `T-020` (`studioReducer`), `T-014` y `T-022` (API de proyectos/cola y editor).

## Archivos que puede tocar
- `contracts/openapi.yaml`
- `docs/architecture.md`
- `engine/src/engine/config.py`
- `engine/src/engine/providers/script_gemini.py`
- `engine/tests/test_script_providers.py`
- `engine/src/engine/api/routes/projects.py`
- `engine/tests/test_api_projects_scenes.py`
- `engine/tests/test_phase2_integration.py`
- `render/src/types/api.generated.ts` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/types/api.generated.ts` (solo regenerado vía `scripts/codegen.ps1`)
- `app-desktop/src/api/client.ts`
- `app-desktop/src/api/client.test.ts`
- `app-desktop/src/state/studioReducer.ts`
- `app-desktop/src/state/studioReducer.test.ts`
- `app-desktop/src/features/editor/ProjectStudioView.tsx`
- `app-desktop/src/features/editor/SceneListPanel.tsx`
- `app-desktop/src/features/editor/ManualScriptImport.tsx` (nuevo, si se extrae componente)
- `app-desktop/src/features/editor/ProjectStudioView.test.tsx`
- `app-desktop/src/features/editor/testFixtures.ts`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (validación estricta 2020-12, `additionalProperties: false`, `schema_version: "1.0.0"`, 1080×1920, español, 30–60 s, tokens de color sin hex).
- `contracts/openapi.yaml` (nuevo endpoint `script:import`, respuestas `Project`/`ErrorResponse`) y `scripts/codegen.ps1` (contratos como única fuente de verdad; nunca editar tipos generados a mano).
- `contracts/job.schema.json` (`JobError.retriable` y estados `pending|running|done|failed|cancelled`).
- `contracts/event.schema.json` (`job.started`, `job.phase_changed` y campos `job_id`/`phase`/`progress`).
- `render/src/remotion/catalog.json` (todo storyboard importado se valida también con `CatalogValidator`).
- `AGENTS.md`: regla 2 (cero rutas/claves fijas), regla 4 (validar todo guion contra `catalog.json`), regla 6 (UI solo habla con la API local) y regla 7 (actualizar `docs/architecture.md` ante cambios de contrato/diseño).

## Criterios de aceptación
- `LAINA_GEMINI_TIMEOUT_SEC` es configurable por entorno (por defecto 60–120 s) y `GeminiScriptProvider.generate()` corta la petición colgada; un timeout produce `ScriptGenerationError` con código `SCRIPT_TIMEOUT`, sin fuga de clave, y el trabajo termina en `failed` con `JobError.retriable: true` en lugar de permanecer `running`.
- La prueba unitaria con cliente falso que no responde pasa en verde y verifica el corte por timeout.
- `studioReducer.applyEvent` cambia el `status` del trabajo a `running` ante `job.started` y `job.phase_changed`; las pruebas unitarias de ambos eventos pasan y la tarjeta deja de mostrar `Pendiente`.
- Existe `POST /projects/{project_id}/script:import` en contrato, tipos regenerados y backend, validando `storyboard.schema.json` y `catalog.json`, devolviendo `422 VALIDATION_ERROR`/`CATALOG_VALIDATION_ERROR` cuando corresponde y persistiendo el storyboard atómicamente con el proyecto en `ready`.
- En la UI se puede pegar o cargar un `.json` de guion, importarlo con errores claros y ver las escenas de inmediato; después se puede encolar `full_pipeline` (o `tts`/`transcribe`/`render`) sin ninguna llamada a Gemini.
- `.\scripts\codegen.ps1` se ejecuta sin errores y todos los comandos de verificación pasan en verde.

## Comando de verificación
```powershell
# Desde la raíz del repositorio
.\scripts\codegen.ps1

cd engine
uv run pytest tests/test_script_providers.py tests/test_api_projects_scenes.py -v
uv run pytest tests/test_phase2_integration.py -k "openapi" -v

cd ..\app-desktop
npm run typecheck
npm test -- --run src/state src/api src/features/editor
```

## Comentarios
- **2026-12-29 10:03:** Tener en cuenta para cuando terminemos montar el .exe

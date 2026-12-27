---
id: T-017
titulo: "Puente API: CORS local, endpoint de medios y codegen desktop"
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Preparar el puente mínimo entre el motor FastAPI existente (Fase 2) y la futura app de escritorio `app-desktop/` sin romper ninguna de las 192 pruebas actuales:

1. Declarar `GET /projects/{project_id}/media` en `contracts/openapi.yaml` con query param `path` requerido (ruta relativa dentro de `audio/` u `output/`), query param `token` opcional (`SessionBearerAuth` o `SessionQueryToken`, igual que `/ws/events`) y respuestas `200`, `206`, `400`, `401`, `404`. Usar query param `path` (en lugar de `{path:path}`) para preservar la coincidencia exacta `(método, ruta)` con `app.routes` de FastAPI.
2. Registrar `CORSMiddleware` en `engine/src/engine/api/app.py` restringido exclusivamente a orígenes locales explícitos (`http://localhost:1420`, `http://127.0.0.1:1420`, `http://tauri.localhost`, `https://tauri.localhost`, `tauri://localhost`), métodos `GET`, `POST`, `PATCH`, `DELETE`, `OPTIONS`, cabeceras `Authorization`, `Content-Type`, `Range`, y cabeceras expuestas `Content-Length`, `Content-Range`, `Accept-Ranges` (nunca `*`).
3. Implementar `engine/src/engine/api/routes/media.py` con verificación de token en tiempo constante, comprobación de proyecto en SQLite (`404`), normalización y rechazo de rutas absolutas o con `..` (`400`), resolución con `Path.resolve()` garantizando pertenencia estricta a `<workspace>/audio/` o `<workspace>/output/` (también ante symlinks), lista blanca de extensiones `.wav` (`audio/wav`) y `.mp4` (`video/mp4`), y respuesta con `FileResponse` para soporte nativo de `Range` / `206 Partial Content`.
4. Extender `scripts/codegen.ps1` para regenerar también `storyboard.generated.ts`, `job.generated.ts`, `event.generated.ts` y `api.generated.ts` en `app-desktop/src/types/` cuando exista la carpeta `app-desktop/`.
5. Documentar el endpoint de medios y la política CORS local en `docs/architecture.md` (Regla 7 de `AGENTS.md`).
6. Añadir pruebas en `engine/tests/test_api_media_cors.py` y cubrir la nueva operación en `engine/tests/test_phase2_integration.py`.

## Dependencias
- Fase 2 cerrada (`T-016` en estado `hecha`).

## Archivos que puede tocar
- `contracts/openapi.yaml`
- `engine/src/engine/api/app.py`
- `engine/src/engine/api/routes/media.py`
- `engine/tests/test_api_media_cors.py`
- `engine/tests/test_phase2_integration.py`
- `scripts/codegen.ps1`
- `render/src/types/*.generated.ts` (solo regenerados vía `scripts/codegen.ps1`)
- `docs/architecture.md`

## Contrato que debe respetar
- `contracts/openapi.yaml` (objetos cerrados `additionalProperties: false`, `schema_version: "1.0.0"`, `ErrorResponse` en `400`/`401`/`404`).
- `AGENTS.md` (Regla 2: no editar tipos generados a mano; Regla 6: frontera UI/API por token de sesión; Regla 7: actualizar `docs/architecture.md`).
- `docs/phase-3-architecture.md` §3.
- Cero regresiones sobre las 192 pruebas de Fases 1 y 2.

## Criterios de aceptación
- `GET /projects/{project_id}/media` acepta `Authorization: Bearer` y `?token=`, y responde `401` si falta o es inválido.
- Permite leer WAV en `audio/` y MP4 en `output/` con soporte `Range` (`206 Partial Content`, `Content-Range`, `Accept-Ranges: bytes`).
- Rechaza `..`, rutas absolutas, escapes por symlink y extensiones distintas de `.wav`/`.mp4` con `400 BAD_REQUEST`.
- `CORSMiddleware` autoriza solo los 5 orígenes locales declarados y no emite `Access-Control-Allow-Origin: *`.
- `scripts/codegen.ps1` regenera `render/src/types/` sin errores y queda listo para poblar `app-desktop/src/types/` en `T-018`.
- `test_openapi_routes_and_methods_match_app_router` y la suite completa de `engine/` pasan en verde.

## Comando de verificación
```powershell
.\scripts\codegen.ps1
cd engine
uv run pytest tests/test_api_media_cors.py tests/test_phase2_integration.py -v
uv run pytest -q
cd ..\render
npm run typecheck
```

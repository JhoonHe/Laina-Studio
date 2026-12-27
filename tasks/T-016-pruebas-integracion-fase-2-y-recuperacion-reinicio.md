---
id: T-016
titulo: Pruebas E2E de Fase 2, conformidad OpenAPI y recuperación tras reinicio
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar la suite de integración de extremo a extremo `engine/tests/test_phase2_integration.py` que valide el criterio de aceptación de la **Fase 2** (`SPEC_Laina.md` §10): arrancar el servidor real en `127.0.0.1:0` con `LAINA_DATA_DIR` y `LAINA_SESSION_TOKEN` aislados (usando proveedores dobles deterministas inyectables), crear proyecto y encolar un trabajo `full_pipeline`, observar progreso real por REST y WebSocket `/ws/events`, interrumpir el trabajo en curso (`POST /shutdown` y cierre simulado dejando el registro `running` en SQLite WAL), levantar una segunda instancia sobre el mismo `LAINA_DATA_DIR` y confirmar que el trabajo se retoma automáticamente, reutiliza la caché de escenas ya completadas sin volver a sintetizarlas/transcribirlas, emite eventos conformes a `event.schema.json` con `seq` monótono y finaliza en `done` con el proyecto actualizado. Verificar además la conformidad de rutas, métodos, códigos HTTP, `schema_version` y `additionalProperties: false` frente a `contracts/openapi.yaml`, ejecutar toda la suite de `engine/` y redactar `docs/phase-2-report.md`.

## Archivos que puede tocar
- `engine/tests/test_phase2_integration.py`
- `docs/phase-2-report.md`

## Contrato que debe respetar
- `contracts/openapi.yaml`
- `contracts/job.schema.json`
- `contracts/event.schema.json`
- `contracts/storyboard.schema.json`
- Criterio de aceptación de Fase 2 (`SPEC_Laina.md` §10): un trabajo se retoma automáticamente tras reiniciar el motor.
- Cero regresiones sobre las 101+ pruebas existentes de Fase 1.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_phase2_integration.py -v
uv run pytest -q
```
Confirmar que la prueba de interrupción + reinicio en SQLite WAL completa el trabajo en `done` reutilizando escenas en caché, que todos los eventos WebSocket cumplen `event.schema.json`, que las respuestas coinciden con `contracts/openapi.yaml` y que la suite completa pasa sin fallos, registrando los resultados en `docs/phase-2-report.md`.

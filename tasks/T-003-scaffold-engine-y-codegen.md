---
id: T-003
titulo: Inicializar motor Python con uv y codegen desde contratos
estado: pendiente
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Crear la estructura base de `engine/` gestionada con `uv` (Python 3.11) con los paquetes `api/`, `core/`, `providers/`, `workers/` y `db/`, el módulo de configuración por variables de entorno (`LAINA_DATA_DIR`, `LAINA_MODELS_DIR`, `HF_HOME`, `LAINA_GEMINI_MODEL`, `GEMINI_API_KEY`, `LAINA_ENGINE_PORT`, `LAINA_SESSION_TOKEN`) y el script de generación automática de modelos Pydantic v2 (`datamodel-codegen`) y tipos TypeScript (`json-schema-to-typescript` / `openapi-typescript`) a partir de `contracts/`.

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/src/engine/__init__.py`
- `engine/src/engine/config.py`
- `engine/src/engine/api/__init__.py`
- `engine/src/engine/core/__init__.py`
- `engine/src/engine/core/models/**`
- `engine/src/engine/providers/__init__.py`
- `engine/src/engine/workers/__init__.py`
- `engine/src/engine/db/__init__.py`
- `render/src/types/*.generated.ts`
- `scripts/codegen.ps1`

## Contrato que debe respetar
- `contracts/storyboard.schema.json`
- `contracts/job.schema.json`
- `contracts/event.schema.json`
- `contracts/openapi.yaml`
- Ningún modelo generado se edita manualmente; todos preservan `schema_version: "1.0.0"`.
- Cero rutas fijas ni claves embebidas en `config.py`.

## Comando de verificación
```powershell
./scripts/codegen.ps1
cd engine
uv sync
uv run python -c "from engine.core.models.storyboard import Storyboard; from engine.core.models.job import Job; from engine.core.models.event import Event; print('OK')"
```
Confirmar que todos los tipos Python y TypeScript se regeneran sin errores y pasan la importación.

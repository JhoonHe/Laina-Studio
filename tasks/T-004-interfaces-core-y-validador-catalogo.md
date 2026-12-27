---
id: T-004
titulo: Interfaces de core, validador de catálogo y hash por escena
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Definir en `engine/src/engine/core/interfaces.py` los protocolos `ScriptProvider`, `TTSProvider`, `Transcriber` y `Renderer` sin importar ningún proveedor concreto. Implementar `CatalogValidator` para validar un `Storyboard` completo o una escena individual contra `render/src/remotion/catalog.json` (rechazando Style Packs, plantillas, personajes, ángulos, expresiones, poses, props, tarjetas o tokens de color inexistentes y cualquier color literal `#hex`), además de las utilidades de hash SHA-256 para caché incremental por escena.

## Archivos que puede tocar
- `engine/src/engine/core/interfaces.py`
- `engine/src/engine/core/catalog_validator.py`
- `engine/src/engine/core/hashing.py`
- `engine/src/engine/core/errors.py`
- `engine/tests/test_catalog_validator.py`
- `engine/tests/test_hashing.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (`Scene`, `SceneComposition`, `PropPlacement`, `CardSpec`, `ColorToken`).
- `render/src/remotion/catalog.json` como fuente única de assets permitidos.
- Regla de arquitectura 1: `engine/core/` no importa nada de `engine/providers/`.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_catalog_validator.py tests/test_hashing.py -v
```
Confirmar que las pruebas aceptan un storyboard válido contra `catalog.json`, rechazan assets/tokens inexistentes y colores `#hex`, y producen hashes deterministas por escena.

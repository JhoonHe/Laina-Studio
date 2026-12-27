---
id: T-005
titulo: Proveedor de guion con Gemini Flash y salida estructurada
estado: en_revision
prioridad: alta
creada: 2026-12-26
---

## Objetivo
Implementar `GeminiScriptProvider` usando el SDK oficial `google-genai` con salida estructurada (`response_mime_type="application/json"` y `response_schema`), leyendo la clave de `GEMINI_API_KEY` y el identificador de modelo de `LAINA_GEMINI_MODEL` (nunca fijar un modelo deprecado en código). Inyectar el catálogo `render/src/remotion/catalog.json` en el prompt del sistema, validar la respuesta con `CatalogValidator` y proveer un `MockScriptProvider` determinista para pruebas offline de integración.

## Archivos que puede tocar
- `engine/pyproject.toml`
- `engine/uv.lock`
- `engine/src/engine/providers/script_gemini.py`
- `engine/src/engine/providers/script_mock.py`
- `engine/tests/test_script_providers.py`

## Contrato que debe respetar
- `contracts/storyboard.schema.json` (duración objetivo 30–60 s, idioma `es`, `resolution` 1080×1920, escenas válidas).
- Protocolo `ScriptProvider` en `engine/core/interfaces.py`.
- Validación estricta mediante `CatalogValidator` antes de devolver el storyboard.
- Sin claves de API en código ni logs.

## Comando de verificación
```powershell
cd engine
uv run pytest tests/test_script_providers.py -v
```
Confirmar que `MockScriptProvider` genera un storyboard válido contra el esquema y `catalog.json`, y que `GeminiScriptProvider` respeta `LAINA_GEMINI_MODEL` y captura errores de validación/API con excepciones de dominio claras.

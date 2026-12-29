"""Proveedor de guion con Gemini Flash y salida estructurada.

``GeminiScriptProvider`` implementa el protocolo ``ScriptProvider`` de
``engine/core/interfaces.py``. Lee la clave de ``GEMINI_API_KEY`` y el ID de
modelo de ``LAINA_GEMINI_MODEL`` (nunca fija un modelo en código), inyecta el
contenido de ``render/src/remotion/catalog.json`` en el prompt del sistema,
solicita JSON estructurado con ``response_schema`` y valida el resultado contra
el contrato ``Storyboard`` y ``CatalogValidator`` antes de devolverlo.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from engine.config import Settings
from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import LainaError
from engine.core.models.storyboard import Storyboard
from engine.paths import resources_root


class ScriptGenerationError(LainaError):
    """Error de dominio al generar un guion con un proveedor externo."""

    code = "SCRIPT_GENERATION_ERROR"


def default_catalog_path() -> Path:
    """Ruta del catálogo visual canónico dentro de la raíz de recursos."""
    return resources_root() / "render" / "src" / "remotion" / "catalog.json"


# Esquema compatible con la salida estructurada de Gemini (subconjunto OpenAPI
# de Schema). La validación estricta final la hacen Pydantic y CatalogValidator.
STORYBOARD_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "schema_version": {
            "type": "string",
            "description": 'Versión del esquema; usar siempre "1.0.0".',
        },
        "id": {
            "type": "string",
            "description": "Identificador único del storyboard (slug alfanumérico con guiones).",
        },
        "topic": {
            "type": "string",
            "description": "Tema original exacto introducido por el usuario.",
        },
        "title": {
            "type": "string",
            "description": "Título editorial breve del video en español.",
        },
        "language": {
            "type": "string",
            "enum": ["es"],
            "description": "Idioma del video: siempre es.",
        },
        "fps": {
            "type": "integer",
            "description": "Cuadros por segundo: 30 por defecto o 60 opcional.",
        },
        "resolution": {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "description": "Ancho fijo 1080."},
                "height": {"type": "integer", "description": "Alto fijo 1920."},
            },
            "required": ["width", "height"],
        },
        "stylePack": {
            "type": "string",
            "enum": ["editorial", "neobrutalism"],
            "description": "Style Pack global activo, tomado del catálogo.",
        },
        "voice": {
            "type": "object",
            "properties": {
                "provider": {
                    "type": "string",
                    "enum": ["kokoro", "edge_tts"],
                },
                "voiceId": {
                    "type": "string",
                    "description": "Voz seleccionada, por ejemplo em_santa.",
                },
                "speed": {
                    "type": "number",
                    "description": "Velocidad de lectura entre 0.5 y 2.0.",
                },
            },
            "required": ["provider", "voiceId", "speed"],
        },
        "targetDurationSec": {
            "type": "number",
            "description": "Duración objetivo total entre 30 y 60 segundos.",
        },
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {
                        "type": "string",
                        "description": "ID estable de escena, por ejemplo scene-01.",
                    },
                    "order": {
                        "type": "integer",
                        "description": "Índice de orden basado en cero.",
                    },
                    "narration": {
                        "type": "string",
                        "description": "Locución completa de la escena en español.",
                    },
                    "onScreenText": {
                        "type": "string",
                        "description": "Texto breve destacado en pantalla.",
                    },
                    "durationSec": {
                        "type": "number",
                        "description": "Duración planificada de la escena en segundos.",
                    },
                    "composition": {
                        "type": "object",
                        "properties": {
                            "stylePack": {
                                "type": "string",
                                "enum": ["editorial", "neobrutalism"],
                            },
                            "template": {
                                "type": "string",
                                "description": "ID de plantilla existente en catalog.json.",
                            },
                            "character": {
                                "type": "string",
                                "nullable": True,
                                "description": "ID de personaje del catálogo o null.",
                            },
                            "angle": {
                                "type": "string",
                                "enum": ["front", "side", "3/4"],
                                "nullable": True,
                            },
                            "expression": {
                                "type": "string",
                                "nullable": True,
                                "description": "Expresión registrada en catalog.json.",
                            },
                            "pose": {
                                "type": "string",
                                "nullable": True,
                                "description": "Pose registrada en catalog.json.",
                            },
                            "characterVariant": {
                                "type": "string",
                                "nullable": True,
                                "description": "Variante de personaje del catálogo o null.",
                            },
                            "characterColorToken": {
                                "type": "string",
                                "nullable": True,
                                "description": "Token de color del Style Pack o null.",
                            },
                            "props": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "id": {"type": "string"},
                                        "variant": {"type": "string"},
                                        "angle": {
                                            "type": "string",
                                            "enum": ["front", "side", "3/4"],
                                        },
                                        "color": {"type": "string"},
                                        "slot": {"type": "string"},
                                    },
                                    "required": [
                                        "id",
                                        "variant",
                                        "angle",
                                        "color",
                                        "slot",
                                    ],
                                },
                            },
                            "card": {
                                "type": "object",
                                "nullable": True,
                                "properties": {
                                    "id": {"type": "string"},
                                    "variant": {"type": "string"},
                                    "color": {"type": "string"},
                                    "headline": {"type": "string"},
                                    "body": {
                                        "type": "string",
                                        "nullable": True,
                                    },
                                    "badge": {
                                        "type": "string",
                                        "nullable": True,
                                    },
                                },
                                "required": ["id", "variant", "color", "headline"],
                            },
                        },
                        "required": [
                            "stylePack",
                            "template",
                            "character",
                            "angle",
                            "expression",
                            "pose",
                            "characterVariant",
                            "characterColorToken",
                            "props",
                            "card",
                        ],
                    },
                },
                "required": [
                    "id",
                    "order",
                    "narration",
                    "onScreenText",
                    "durationSec",
                    "composition",
                ],
            },
        },
    },
    "required": [
        "schema_version",
        "id",
        "topic",
        "title",
        "language",
        "fps",
        "resolution",
        "stylePack",
        "voice",
        "targetDurationSec",
        "scenes",
    ],
}

_SYSTEM_INSTRUCTIONS = """\
Eres el guionista y planificador visual de Laina Studio. Genera un guion en \
español para un video vertical de 1080x1920 y 30-60 segundos a partir del tema \
del usuario. Devuelve únicamente un objeto JSON conforme al esquema Storyboard.

Reglas obligatorias:
- schema_version debe ser "1.0.0"; language debe ser "es"; fps 30 o 60.
- resolution debe ser exactamente {"width": 1080, "height": 1920}.
- targetDurationSec debe estar entre 30 y 60; la suma de durationSec de las \
escenas debe aproximarse a targetDurationSec. Usa entre 4 y 6 escenas.
- Las escenas deben tener order consecutivo desde 0 e ids estables únicos.
- narration debe ser locución natural en español; onScreenText muy breve.
- Usa exclusivamente IDs, variantes, ángulos, expresiones, poses, slots y \
tokens de color presentes en el catálogo adjunto. Nunca inventes assets.
- Los colores SIEMPRE son nombres de token del Style Pack activo; prohibido \
usar valores hexadecimales o RGB.
- stylePack de cada escena debe coincidir con el stylePack global.
- El personaje debe poder ocupar el slot indicado por la plantilla; cada prop \
solo puede ir en un slot que lo acepte; la tarjeta solo si la plantilla la admite.
- Si un campo opcional no aplica, usa null (o [] en props).

CATÁLOGO OFICIAL (catalog.json):
"""


def _build_system_instruction(catalog_json: str) -> str:
    return f"{_SYSTEM_INSTRUCTIONS}{catalog_json}"


class GeminiScriptProvider:
    """Implementación de ``ScriptProvider`` sobre Gemini con salida JSON."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        catalog_path: str | Path | None = None,
        validator: CatalogValidator | None = None,
        client: Any | None = None,
        settings: Settings | None = None,
        timeout_sec: float | None = None,
    ) -> None:
        cfg = settings if settings is not None else Settings()
        resolved_key = api_key or (
            cfg.gemini_api_key.get_secret_value()
            if cfg.gemini_api_key is not None
            else None
        )
        self._api_key: str | None = resolved_key.strip() if resolved_key else None
        resolved_model = model or cfg.laina_gemini_model
        self._model: str | None = resolved_model.strip() if resolved_model else None
        resolved_timeout = (
            timeout_sec if timeout_sec is not None else cfg.laina_gemini_timeout_sec
        )
        self._timeout_sec = float(resolved_timeout)
        if self._timeout_sec <= 0:
            raise ValueError("El timeout de Gemini debe ser mayor que 0 segundos.")
        self._client = client

        self._catalog_path = (
            Path(catalog_path) if catalog_path is not None else default_catalog_path()
        )
        raw_catalog = self._catalog_path.read_text(encoding="utf-8")
        catalog_data = json.loads(raw_catalog)
        self._catalog_json = json.dumps(
            catalog_data, ensure_ascii=False, indent=2, sort_keys=True
        )
        self._validator = validator or CatalogValidator(catalog_data)
        self._system_instruction = _build_system_instruction(self._catalog_json)

    @property
    def model(self) -> str | None:
        """ID de modelo resuelto desde ``LAINA_GEMINI_MODEL`` o el constructor."""
        return self._model

    @property
    def timeout_sec(self) -> float:
        """Timeout por petición resuelto desde ``LAINA_GEMINI_TIMEOUT_SEC``."""
        return self._timeout_sec

    async def generate(self, *, topic: str) -> Storyboard:
        """Genera y valida un ``Storyboard`` para el tema indicado."""
        if not self._model:
            raise ScriptGenerationError(
                "Falta configurar el modelo de Gemini en LAINA_GEMINI_MODEL.",
                code="SCRIPT_CONFIG_ERROR",
            )

        client = self._client
        if client is None:
            if not self._api_key:
                raise ScriptGenerationError(
                    "Falta configurar la clave de API en GEMINI_API_KEY.",
                    code="SCRIPT_CONFIG_ERROR",
                )
            timeout_ms = max(1, int(round(self._timeout_sec * 1000)))
            self._client = client = genai.Client(
                api_key=self._api_key,
                http_options=types.HttpOptions(timeout=timeout_ms),
            )

        config = types.GenerateContentConfig(
            system_instruction=self._system_instruction,
            response_mime_type="application/json",
            response_schema=STORYBOARD_RESPONSE_SCHEMA,
            temperature=0.4,
        )

        try:
            response = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=self._model,
                    contents=self._build_user_prompt(topic),
                    config=config,
                ),
                timeout=self._timeout_sec,
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            detail = self._sanitize(
                f"timeout_sec={self._timeout_sec:g}; {type(exc).__name__}"
            )
            raise ScriptGenerationError(
                "Gemini no respondió dentro del timeout configurado "
                f"({self._timeout_sec:g} s).",
                code="SCRIPT_TIMEOUT",
                details=detail,
            ) from exc
        except genai_errors.APIError as exc:
            status_code = getattr(exc, "code", None)
            raw_detail = getattr(exc, "message", None) or str(exc)
            detail = self._sanitize(raw_detail)
            raise ScriptGenerationError(
                f"La API de Gemini devolvió un error ({status_code}): {detail}",
                code="SCRIPT_API_ERROR",
                details=f"{type(exc).__name__}:{status_code}",
            ) from exc
        except Exception as exc:
            detail = self._sanitize(str(exc))
            raise ScriptGenerationError(
                f"No se pudo invocar a Gemini: {type(exc).__name__}",
                code="SCRIPT_API_ERROR",
                details=detail,
            ) from exc

        storyboard = self._parse_response(response)
        self._validator.validate_storyboard(storyboard)
        return storyboard

    # -- Internos -------------------------------------------------------

    @staticmethod
    def _build_user_prompt(topic: str) -> str:
        return (
            "Genera el storyboard completo en español para este tema:\n"
            f"{topic}"
        )

    def _parse_response(self, response: Any) -> Storyboard:
        parsed = getattr(response, "parsed", None)
        try:
            if isinstance(parsed, Storyboard):
                return parsed
            if parsed is not None:
                if hasattr(parsed, "model_dump"):
                    parsed = parsed.model_dump()
                return Storyboard.model_validate(parsed)

            text = getattr(response, "text", None)
            if not isinstance(text, str) or not text.strip():
                raise ScriptGenerationError(
                    "La respuesta de Gemini no contiene contenido JSON.",
                    code="SCRIPT_INVALID_RESPONSE",
                )
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ScriptGenerationError(
                    "La respuesta de Gemini no es un JSON válido.",
                    code="SCRIPT_INVALID_RESPONSE",
                ) from exc
            return Storyboard.model_validate(payload)
        except ValidationError as exc:
            raise ScriptGenerationError(
                "La respuesta de Gemini no cumple el contrato Storyboard: "
                f"{exc.error_count()} error(es) de validación.",
                code="SCRIPT_INVALID_RESPONSE",
                details=self._sanitize(str(exc)),
            ) from exc

    def _sanitize(self, value: str) -> str:
        text = str(value)
        if self._api_key:
            text = text.replace(self._api_key, "[REDACTED]")
        return text


__all__ = [
    "GeminiScriptProvider",
    "STORYBOARD_RESPONSE_SCHEMA",
    "ScriptGenerationError",
    "default_catalog_path",
]

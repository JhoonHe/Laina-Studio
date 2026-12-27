"""Manejo uniforme de errores HTTP conforme a ``ErrorResponse`` de ``openapi.yaml``.

Todas las respuestas de error (``400``, ``401``, ``404``, ``409``, ``422`` y
``500``) devuelven estrictamente el esquema ``ErrorResponse``::

    {
      "schema_version": "1.0.0",
      "code": "CATALOG_VALIDATION_ERROR",
      "message": "Descripción legible",
      "details": "Contexto técnico opcional o null"
    }
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from engine.api.auth import UNAUTHORIZED_CODE, UNAUTHORIZED_MESSAGE
from engine.api.schemas import ErrorResponse, SCHEMA_VERSION
from engine.core.errors import CatalogValidationError, LainaError

logger = logging.getLogger("engine.api")

STATUS_CODE_MAP: dict[int, str] = {
    400: "BAD_REQUEST",
    401: UNAUTHORIZED_CODE,
    404: "NOT_FOUND",
    409: "CONFLICT",
    422: "VALIDATION_ERROR",
    500: "INTERNAL_ERROR",
}


class APIError(Exception):
    """Excepción de la capa HTTP traducida directamente a ``ErrorResponse``."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: str | None = None,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = int(status_code)
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_payload(
    code: str,
    message: str,
    details: str | None = None,
) -> dict[str, Any]:
    """Cuerpo JSON validado contra ``ErrorResponse``."""
    return ErrorResponse(
        schema_version=SCHEMA_VERSION,
        code=code,
        message=message,
        details=details,
    ).model_dump(mode="json")


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: str | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Construye una ``JSONResponse`` con cuerpo ``ErrorResponse``."""
    return JSONResponse(
        status_code=status_code,
        content=error_payload(code, message, details),
        headers=headers,
    )


def code_for_status(status_code: int) -> str:
    mapped = STATUS_CODE_MAP.get(status_code)
    if mapped is not None:
        return mapped
    return "INTERNAL_ERROR" if status_code >= 500 else "BAD_REQUEST"


def _error_from_detail(
    status_code: int,
    detail: Any,
    *,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Normaliza el ``detail`` de una ``HTTPException`` a ``ErrorResponse``."""
    if isinstance(detail, dict) and "code" in detail and "message" in detail:
        payload = {
            "schema_version": detail.get("schema_version", SCHEMA_VERSION),
            "code": str(detail["code"]),
            "message": str(detail["message"]),
            "details": detail.get("details"),
        }
        try:
            content = ErrorResponse.model_validate(payload).model_dump(mode="json")
        except Exception:  # noqa: BLE001 - nunca romper el manejador de errores
            content = error_payload(
                str(detail["code"]),
                str(detail["message"]),
                detail.get("details") if isinstance(detail.get("details"), str) else None,
            )
        return JSONResponse(status_code=status_code, content=content, headers=headers)

    if status_code == 401:
        message = UNAUTHORIZED_MESSAGE
    elif isinstance(detail, str) and detail.strip():
        message = detail
    else:
        message = f"Error HTTP {status_code}."
    return error_response(
        status_code,
        code_for_status(status_code),
        message,
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Registra los manejadores uniformes en la aplicación FastAPI."""

    @app.exception_handler(APIError)
    async def _handle_api_error(_request: Request, exc: APIError) -> JSONResponse:
        return error_response(
            exc.status_code,
            exc.code,
            exc.message,
            exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        headers = dict(exc.headers) if exc.headers else None
        return _error_from_detail(exc.status_code, exc.detail, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def _handle_request_validation(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        try:
            details = json.dumps(
                jsonable_encoder(exc.errors()),
                ensure_ascii=False,
                default=str,
            )
        except Exception:  # noqa: BLE001
            details = str(exc)
        return error_response(
            422,
            "VALIDATION_ERROR",
            "La solicitud no cumple el esquema esperado.",
            details,
        )

    @app.exception_handler(CatalogValidationError)
    async def _handle_catalog_validation(
        _request: Request, exc: CatalogValidationError
    ) -> JSONResponse:
        return error_response(
            422,
            "CATALOG_VALIDATION_ERROR",
            "El storyboard no cumple el catálogo visual.",
            "; ".join(exc.issues) if exc.issues else None,
        )

    @app.exception_handler(LainaError)
    async def _handle_laina_error(_request: Request, exc: LainaError) -> JSONResponse:
        return error_response(
            500,
            "INTERNAL_ERROR",
            exc.message or "Error interno del motor.",
            exc.details,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Error no controlado en la API: %s", type(exc).__name__)
        return error_response(
            500,
            "INTERNAL_ERROR",
            "Error interno inesperado del motor.",
            type(exc).__name__,
        )


__all__ = [
    "APIError",
    "STATUS_CODE_MAP",
    "code_for_status",
    "error_payload",
    "error_response",
    "register_exception_handlers",
]

"""Autenticación local por token de sesión.

Todas las comparaciones de tokens se realizan en tiempo constante con
``hmac.compare_digest``. El valor de ``LAINA_SESSION_TOKEN`` nunca se
registra en logs, mensajes de error ni respuestas HTTP/WebSocket.
"""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr

from engine.config import Settings, get_settings

UNAUTHORIZED_CODE = "UNAUTHORIZED"
UNAUTHORIZED_MESSAGE = "Token de sesión ausente o inválido."
UNAUTHORIZED_SCHEMA_VERSION = "1.0.0"

# Se usa auto_error=False para responder siempre con ErrorResponse (401)
# en lugar del 403 por defecto de HTTPBearer.
bearer_scheme = HTTPBearer(auto_error=False)


def _secret_value(value: object) -> str | None:
    """Extrae el valor real de un ``SecretStr`` u objeto similar sin exponerlo."""
    if value is None:
        return None
    if isinstance(value, SecretStr) or hasattr(value, "get_secret_value"):
        value = value.get_secret_value()  # type: ignore[union-attr]
    if not isinstance(value, str) or not value:
        return None
    return value


def get_session_token(
    settings: Settings | None = None,
    *,
    app: Any | None = None,
) -> str | None:
    """Devuelve el token esperado de la sesión actual (o ``None`` si no existe)."""
    if app is not None:
        state = getattr(app, "state", None)
        if state is not None:
            for attr in ("session_token", "laina_session_token"):
                if hasattr(state, attr):
                    token = _secret_value(getattr(state, attr))
                    if token is not None:
                        return token
            app_settings = getattr(state, "settings", None)
            if app_settings is not None and hasattr(app_settings, "laina_session_token"):
                token = _secret_value(getattr(app_settings, "laina_session_token"))
                if token is not None:
                    return token
    resolved_settings = settings if settings is not None else get_settings()
    return _secret_value(resolved_settings.laina_session_token)


def tokens_match(expected: str | None, provided: str | None) -> bool:
    """Compara dos tokens en tiempo constante con ``hmac.compare_digest``."""
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def verify_session_token(
    provided: str | None,
    *,
    expected: str | None = None,
    settings: Settings | None = None,
    app: Any | None = None,
) -> bool:
    """Verifica un token de sesión en tiempo constante."""
    resolved_expected = expected if expected is not None else get_session_token(settings, app=app)
    return tokens_match(resolved_expected, provided)


def extract_bearer_token(authorization: str | None) -> str | None:
    """Extrae el token de un header ``Authorization: Bearer <token>``."""
    if not authorization or not isinstance(authorization, str):
        return None
    scheme, separator, credentials = authorization.strip().partition(" ")
    if not separator or scheme.lower() != "bearer":
        return None
    token = credentials.strip()
    return token or None


def verify_bearer_token(
    authorization: str | None,
    *,
    expected: str | None = None,
    settings: Settings | None = None,
    app: Any | None = None,
) -> bool:
    """Verifica un header ``Authorization: Bearer`` en tiempo constante."""
    provided = extract_bearer_token(authorization)
    return verify_session_token(
        provided,
        expected=expected,
        settings=settings,
        app=app,
    )


def verify_ws_token(
    token: str | None = None,
    authorization: str | None = None,
    *,
    expected: str | None = None,
    settings: Settings | None = None,
    app: Any | None = None,
) -> bool:
    """Verifica la autenticación de ``/ws/events`` por ``?token=`` o Bearer."""
    provided = token if token else extract_bearer_token(authorization)
    return verify_session_token(
        provided,
        expected=expected,
        settings=settings,
        app=app,
    )


def unauthorized_payload() -> dict[str, object]:
    """Cuerpo ``ErrorResponse`` uniforme para respuestas ``401``."""
    return {
        "schema_version": UNAUTHORIZED_SCHEMA_VERSION,
        "code": UNAUTHORIZED_CODE,
        "message": UNAUTHORIZED_MESSAGE,
        "details": None,
    }


def unauthorized_response() -> JSONResponse:
    """Respuesta HTTP ``401`` conforme a ``contracts/openapi.yaml``."""
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content=unauthorized_payload(),
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_session_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    """Dependencia FastAPI que exige ``Authorization: Bearer`` válido."""
    provided = credentials.credentials if credentials is not None else None
    if not verify_session_token(provided, app=request.app):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=unauthorized_payload(),
            headers={"WWW-Authenticate": "Bearer"},
        )
    return provided


# Alias descriptivo para consumidores que prefieran nombrar el esquema Bearer.
require_bearer_token = require_session_token
verify_token = verify_session_token

__all__ = [
    "UNAUTHORIZED_CODE",
    "UNAUTHORIZED_MESSAGE",
    "bearer_scheme",
    "extract_bearer_token",
    "get_session_token",
    "require_bearer_token",
    "require_session_token",
    "tokens_match",
    "unauthorized_payload",
    "unauthorized_response",
    "verify_bearer_token",
    "verify_session_token",
    "verify_token",
    "verify_ws_token",
]

"""Endpoint de medios del proyecto: streaming seguro de WAV y MP4.

Implementa ``GET /projects/{project_id}/media`` de ``contracts/openapi.yaml``:

- Autenticación por ``Authorization: Bearer`` o query parameter ``?token=``
  (misma política que ``/ws/events``), comparada en tiempo constante.
- Comprueba que el proyecto exista en SQLite (``404``).
- Normaliza separadores y rechaza rutas vacías, absolutas o con ``..``
  (``400``).
- Resuelve la ruta real con ``Path.resolve()`` y exige pertenencia estricta a
  ``<workspace>/audio/`` o ``<workspace>/output/`` (también frente a symlinks).
- Lista blanca de extensiones: ``.wav`` (``audio/wav``) y ``.mp4``
  (``video/mp4``).
- Responde con ``FileResponse`` para soporte nativo de ``Range`` /
  ``206 Partial Content``.
"""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, status
from starlette.responses import FileResponse

from engine.api.auth import unauthorized_payload, verify_ws_token
from engine.api.errors import APIError
from engine.api.routes.projects import (
    get_project_repo,
    project_workspace,
    require_project,
)

router = APIRouter(tags=["Projects"])

MEDIA_ROOTS: tuple[str, ...] = ("audio", "output")
MEDIA_EXTENSIONS: dict[str, str] = {
    ".wav": "audio/wav",
    ".mp4": "video/mp4",
}
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def _bad_request(message: str, details: str | None = None) -> APIError:
    return APIError(400, "BAD_REQUEST", message, details)


def normalize_media_path(raw_path: str | None) -> tuple[str, ...]:
    """Normaliza y valida la ruta relativa solicitada (``400 BAD_REQUEST``)."""
    if raw_path is None or not raw_path.strip():
        raise _bad_request("El parámetro path es obligatorio y no puede estar vacío.")
    if "\x00" in raw_path:
        raise _bad_request("La ruta del medio contiene caracteres inválidos.")

    normalized = raw_path.replace("\\", "/")
    if (
        normalized.startswith("/")
        or normalized.startswith("//")
        or _DRIVE_PREFIX.match(normalized)
    ):
        raise _bad_request(
            "La ruta del medio debe ser relativa al workspace del proyecto.",
            normalized,
        )

    parts = normalized.split("/")
    if any(part == ".." for part in parts):
        raise _bad_request(
            "La ruta del medio no puede contener segmentos '..'.",
            normalized,
        )
    return tuple(part for part in parts if part not in ("", "."))


def resolve_media_file(workspace: Path, parts: tuple[str, ...]) -> tuple[Path, str]:
    """Resuelve el archivo dentro de ``audio/`` u ``output/`` y su ``media_type``."""
    if not parts or parts[0] not in MEDIA_ROOTS:
        raise _bad_request(
            "La ruta del medio debe estar dentro de audio/ o output/.",
            "/".join(parts),
        )

    requested_suffix = Path(parts[-1]).suffix.lower()
    if requested_suffix not in MEDIA_EXTENSIONS:
        raise _bad_request(
            "Extensión de medio no permitida; solo se admiten .wav y .mp4.",
            requested_suffix or parts[-1],
        )

    candidate = workspace.joinpath(*parts)
    try:
        resolved_candidate = candidate.resolve()
        allowed_roots = [
            (workspace / root).resolve() for root in MEDIA_ROOTS
        ]
    except OSError as exc:
        raise _bad_request(
            "No se pudo resolver la ruta del medio solicitada.",
            str(exc),
        ) from exc

    if not any(root in resolved_candidate.parents for root in allowed_roots):
        raise _bad_request(
            "La ruta del medio queda fuera de los directorios permitidos.",
            "/".join(parts),
        )

    resolved_suffix = resolved_candidate.suffix.lower()
    if resolved_suffix not in MEDIA_EXTENSIONS or resolved_suffix != requested_suffix:
        raise _bad_request(
            "Extensión de medio no permitida; solo se admiten .wav y .mp4.",
            resolved_candidate.name,
        )

    if not resolved_candidate.is_file():
        raise APIError(
            404,
            "NOT_FOUND",
            "Archivo de medio no encontrado.",
            "/".join(parts),
        )

    return resolved_candidate, MEDIA_EXTENSIONS[resolved_suffix]


@router.get("/projects/{project_id}/media", response_class=FileResponse)
async def get_project_media(
    project_id: str,
    request: Request,
    path: str | None = Query(
        default=None,
        description=(
            "Ruta relativa dentro de audio/ u output/ "
            "(p. ej. audio/scene-01-<hash>.wav o output/video.mp4)."
        ),
    ),
    token: str | None = Query(
        default=None,
        description=(
            "Token de sesión alternativo a Authorization: Bearer "
            "para etiquetas multimedia."
        ),
    ),
) -> FileResponse:
    """Sirve un WAV o MP4 del workspace del proyecto con soporte Range."""
    authorization = request.headers.get("authorization")
    if not verify_ws_token(token, authorization, app=request.app):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=unauthorized_payload(),
            headers={"WWW-Authenticate": "Bearer"},
        )

    repo = get_project_repo(request)
    require_project(repo, project_id)
    workspace = project_workspace(request, project_id)

    parts = normalize_media_path(path)
    resolved_file, media_type = resolve_media_file(workspace, parts)
    return FileResponse(resolved_file, media_type=media_type)


__all__ = [
    "MEDIA_EXTENSIONS",
    "MEDIA_ROOTS",
    "get_project_media",
    "normalize_media_path",
    "resolve_media_file",
    "router",
]

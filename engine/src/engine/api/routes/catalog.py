"""Endpoint ``GET /catalog``: catálogo visual activo adaptado a ``CatalogResponse``."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request

from engine.api.auth import require_session_token
from engine.api.errors import APIError
from engine.api.schemas import CatalogResponse, SCHEMA_VERSION

router = APIRouter(tags=["Catalog"])


def resolve_catalog_path() -> Path:
    """Localiza ``render/src/remotion/catalog.json`` relativo al checkout."""
    here = Path(__file__).resolve()
    candidates = [
        *(parent / "render" / "src" / "remotion" / "catalog.json" for parent in here.parents),
        here.parents[5] / "render" / "src" / "remotion" / "catalog.json",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return here.parents[5] / "render" / "src" / "remotion" / "catalog.json"


def _section_to_list(value: Any) -> list[dict[str, Any]]:
    """Convierte un diccionario ``{id: {...}}`` en ``[{"id": k, **v}, ...]``."""
    if isinstance(value, Mapping):
        items: list[dict[str, Any]] = []
        for key, entry in value.items():
            item: dict[str, Any] = {"id": str(key)}
            if isinstance(entry, Mapping):
                item.update(dict(entry))
            else:
                item["value"] = entry
            items.append(item)
        return items
    if isinstance(value, list):
        result: list[dict[str, Any]] = []
        for entry in value:
            if isinstance(entry, Mapping):
                result.append(dict(entry))
        return result
    return []


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def adapt_catalog(data: Mapping[str, Any]) -> CatalogResponse:
    """Adapta el contenido de ``catalog.json`` al contrato ``CatalogResponse``."""
    return CatalogResponse(
        schema_version=SCHEMA_VERSION,
        stylePacks=_section_to_list(data.get("stylePacks")),
        templates=_section_to_list(data.get("templates")),
        characters=_section_to_list(data.get("characters")),
        props=_section_to_list(data.get("props")),
        cards=_section_to_list(data.get("cards")),
        colorTokens=_string_list(data.get("colorTokens")),
        angles=_string_list(data.get("angles")),
        expressions=_string_list(data.get("expressions")),
        poses=_string_list(data.get("poses")),
    )


@router.get("/catalog", response_model=CatalogResponse)
async def get_catalog(
    request: Request,
    _token: str = Depends(require_session_token),
) -> CatalogResponse:
    """Devuelve el catálogo visual activo (requiere ``Authorization: Bearer``)."""
    state = request.app.state
    configured = getattr(state, "catalog_path", None)
    path = Path(configured) if configured is not None else resolve_catalog_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise APIError(
            500,
            "INTERNAL_ERROR",
            "No se pudo leer el catálogo visual.",
            str(exc),
        ) from exc
    if not isinstance(data, Mapping):
        raise APIError(
            500,
            "INTERNAL_ERROR",
            "El catálogo visual no tiene el formato esperado.",
            str(path),
        )
    return adapt_catalog(data)


__all__ = ["adapt_catalog", "get_catalog", "resolve_catalog_path", "router"]

"""Endpoints del catálogo visual: ``GET /catalog``, recarga e importación local.

Implementa:

- ``GET /catalog``: catálogo base fusionado con los Style Packs locales de
  ``<LAINA_DATA_DIR>/style-packs/<id>/style.json``.
- ``POST /catalog/reload``: relee y valida en caliente base + packs locales,
  devolviendo un informe estructurado de errores/advertencias y el catálogo
  combinado.
- ``POST /catalog/style-packs:import``: importa un Style Pack desde JSON o un
  paquete ``.zip`` (con un único ``style.json``), lo valida estrictamente y lo
  persiste de forma atómica en ``<LAINA_DATA_DIR>/style-packs/<id>/style.json``.
"""

from __future__ import annotations

import io
import json
import os
import re
import tempfile
import zipfile
from collections.abc import Mapping
from contextlib import suppress
from email.parser import BytesParser
from email.policy import default as email_policy
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request

from engine.api.auth import require_session_token
from engine.api.errors import APIError
from engine.api.schemas import (
    CatalogReloadResponse,
    CatalogResponse,
    SCHEMA_VERSION,
    StylePackDocument,
    StylePackImportResponse,
    StylePackIssue,
)
from engine.config import get_settings
from engine.core.catalog_validator import (
    Catalog,
    MAX_STYLE_JSON_BYTES,
    STYLE_PACK_FILENAME,
    build_combined_catalog,
    register_user_style_packs_dir,
    user_style_packs_dir_for,
    validate_style_pack_document,
)
from engine.paths import resources_root

router = APIRouter(tags=["Catalog"])

MAX_UPLOAD_BYTES = 6 * 1024 * 1024
MAX_ZIP_ENTRIES = 100
MAX_ZIP_UNCOMPRESSED_BYTES = 5 * 1024 * 1024
_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def resolve_catalog_path() -> Path:
    """Localiza ``render/src/remotion/catalog.json`` en la raíz de recursos."""
    return resources_root() / "render" / "src" / "remotion" / "catalog.json"


def catalog_file_path(request: Request) -> Path:
    """Catálogo base configurado en la app o resuelto desde los recursos."""
    configured = getattr(request.app.state, "catalog_path", None)
    if configured is not None:
        return Path(configured)
    return resolve_catalog_path()


def data_dir_for(request: Request) -> Path:
    """Directorio de datos configurado (``LAINA_DATA_DIR``)."""
    settings = getattr(request.app.state, "settings", None) or get_settings()
    return Path(settings.laina_data_dir)


def user_style_packs_dir_for_request(request: Request) -> Path:
    """Carpeta local de Style Packs de usuario del workspace activo."""
    return user_style_packs_dir_for(data_dir_for(request))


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


def read_base_catalog_data(request: Request) -> dict[str, Any]:
    """Lee el ``catalog.json`` base o responde ``500 INTERNAL_ERROR``."""
    path = catalog_file_path(request)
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
    return dict(data)


def _catalog_validation_error(
    errors: list[str],
    *,
    message: str = "El Style Pack no cumple el contrato o contiene referencias no permitidas.",
) -> APIError:
    return APIError(
        422,
        "CATALOG_VALIDATION_ERROR",
        message,
        "; ".join(errors) if errors else None,
    )


def _parse_multipart_upload(
    content_type_header: str,
    body: bytes,
) -> tuple[bytes, str | None, str]:
    """Extrae la parte ``file`` de un ``multipart/form-data`` sin dependencias extra."""
    try:
        message = BytesParser(policy=email_policy).parsebytes(
            b"Content-Type: "
            + content_type_header.encode("latin-1", errors="ignore")
            + b"\r\nMIME-Version: 1.0\r\n\r\n"
            + body
        )
    except Exception as exc:  # noqa: BLE001 - multipart mal formado
        raise APIError(
            400,
            "BAD_REQUEST",
            "No se pudo interpretar el formulario multipart.",
            str(exc),
        ) from exc

    if not message.is_multipart():
        raise APIError(
            400,
            "BAD_REQUEST",
            "El cuerpo multipart/form-data no contiene un archivo válido.",
        )

    fallback: tuple[bytes, str | None, str] | None = None
    for part in message.iter_parts():
        if part.get_content_disposition() not in {"form", "form-data"}:
            continue
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True)
        if payload is None or not isinstance(payload, (bytes, bytearray)):
            continue
        candidate = (bytes(payload), filename, part.get_content_type())
        if name == "file":
            return candidate
        if fallback is None and filename:
            fallback = candidate
    if fallback is not None:
        return fallback
    raise APIError(
        400,
        "BAD_REQUEST",
        "Falta el archivo del Style Pack (campo 'file').",
    )


def _extract_style_json_from_zip(data: bytes) -> bytes:
    """Valida un ZIP local y devuelve el contenido de su único ``style.json``."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise _catalog_validation_error(
            [f"El archivo .zip no es válido: {exc}"],
            message="El paquete .zip del Style Pack no es válido.",
        ) from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise _catalog_validation_error(
                [f"El paquete .zip supera el máximo de {MAX_ZIP_ENTRIES} entradas."],
                message="El paquete .zip del Style Pack no es válido.",
            )
        total_size = 0
        style_candidates: list[zipfile.ZipInfo] = []
        for info in infos:
            name = info.filename
            normalized = name.replace("\\", "/")
            segments = normalized.split("/")
            if (
                "\x00" in name
                or normalized.startswith("/")
                or _DRIVE_PREFIX.match(normalized)
                or any(segment == ".." for segment in segments)
            ):
                raise _catalog_validation_error(
                    [f"Ruta insegura en ZIP: '{name}' (path traversal)."],
                    message="El paquete .zip contiene rutas no permitidas.",
                )
            if info.flag_bits & 0x1:
                raise _catalog_validation_error(
                    [f"La entrada '{name}' está cifrada y no se puede validar."],
                    message="El paquete .zip del Style Pack no es válido.",
                )
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise _catalog_validation_error(
                    [f"Enlace simbólico no permitido en ZIP: '{name}'."],
                    message="El paquete .zip contiene rutas no permitidas.",
                )
            if info.is_dir():
                continue
            total_size += info.file_size
            if total_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise _catalog_validation_error(
                    [
                        "El contenido descomprimido del .zip supera el máximo de "
                        f"{MAX_ZIP_UNCOMPRESSED_BYTES} bytes."
                    ],
                    message="El paquete .zip del Style Pack no es válido.",
                )
            if segments and segments[-1] == STYLE_PACK_FILENAME:
                style_candidates.append(info)

        if not style_candidates:
            raise _catalog_validation_error(
                ["El paquete .zip no contiene style.json."],
                message="El paquete .zip del Style Pack no es válido.",
            )
        if len(style_candidates) > 1:
            raise _catalog_validation_error(
                ["El paquete .zip debe contener un único style.json."],
                message="El paquete .zip del Style Pack no es válido.",
            )
        info = style_candidates[0]
        if info.file_size > MAX_STYLE_JSON_BYTES:
            raise _catalog_validation_error(
                [
                    "style.json excede el tamaño máximo de "
                    f"{MAX_STYLE_JSON_BYTES} bytes."
                ],
                message="El paquete .zip del Style Pack no es válido.",
            )
        try:
            with archive.open(info) as handle:
                content = handle.read(MAX_STYLE_JSON_BYTES + 1)
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            raise _catalog_validation_error(
                [f"No se pudo leer style.json del .zip: {exc}"],
                message="El paquete .zip del Style Pack no es válido.",
            ) from exc
        if len(content) > MAX_STYLE_JSON_BYTES:
            raise _catalog_validation_error(
                [
                    "style.json excede el tamaño máximo de "
                    f"{MAX_STYLE_JSON_BYTES} bytes."
                ],
                message="El paquete .zip del Style Pack no es válido.",
            )
        return content


def _decode_upload(
    content_type_header: str,
    body: bytes,
) -> Any:
    """Convierte el cuerpo HTTP recibido en el documento JSON del Style Pack."""
    media_type = content_type_header.split(";", 1)[0].strip().lower()
    if media_type == "multipart/form-data":
        payload, filename, part_type = _parse_multipart_upload(content_type_header, body)
    else:
        payload, filename, part_type = body, None, media_type

    if not payload:
        raise APIError(400, "BAD_REQUEST", "El archivo del Style Pack está vacío.")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise APIError(
            400,
            "BAD_REQUEST",
            "El paquete del Style Pack supera el tamaño máximo permitido.",
            f"size={len(payload)}",
        )

    lower_name = (filename or "").lower()
    is_zip = (
        lower_name.endswith(".zip")
        or part_type in {"application/zip", "application/x-zip-compressed"}
        or payload.startswith(b"PK\x03\x04")
    )
    if is_zip:
        payload = _extract_style_json_from_zip(payload)

    try:
        text = payload.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _catalog_validation_error(
            [f"El archivo debe estar codificado en UTF-8: {exc}"],
            message="El style.json no es válido.",
        ) from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise _catalog_validation_error(
            [f"JSON inválido: {exc}"],
            message="El style.json no es un JSON válido.",
        ) from exc


def _write_style_pack_atomic(
    packs_root: Path,
    pack_id: str,
    document: Mapping[str, Any],
) -> Path:
    """Persiste ``style.json`` de forma atómica evitando escapes de ruta."""
    packs_root.mkdir(parents=True, exist_ok=True)
    try:
        resolved_root = packs_root.resolve()
        pack_dir = packs_root / pack_id
        pack_dir.mkdir(parents=True, exist_ok=True)
        resolved_pack_dir = pack_dir.resolve()
    except OSError as exc:
        raise APIError(
            500,
            "INTERNAL_ERROR",
            "No se pudo preparar la carpeta del Style Pack.",
            str(exc),
        ) from exc
    if resolved_pack_dir.parent != resolved_root:
        raise _catalog_validation_error(
            ["Path traversal detectado al preparar la carpeta del Style Pack."],
            message="El Style Pack contiene rutas no permitidas.",
        )

    target = pack_dir / STYLE_PACK_FILENAME
    content = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        prefix="style.",
        suffix=".tmp",
        dir=str(pack_dir),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            with suppress(OSError):
                os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise
    return target


@router.get("/catalog", response_model=CatalogResponse)
async def get_catalog(
    request: Request,
    _token: str = Depends(require_session_token),
) -> CatalogResponse:
    """Devuelve el catálogo visual activo, base + Style Packs locales válidos."""
    base_data = read_base_catalog_data(request)
    packs_dir = user_style_packs_dir_for_request(request)
    register_user_style_packs_dir(catalog_file_path(request), packs_dir)
    combined = build_combined_catalog(base_data, packs_dir)
    return adapt_catalog(combined.data)


@router.post("/catalog/reload", response_model=CatalogReloadResponse)
async def reload_catalog(
    request: Request,
    _token: str = Depends(require_session_token),
) -> CatalogReloadResponse:
    """Relee y valida el catálogo base y los Style Packs locales en caliente."""
    base_data = read_base_catalog_data(request)
    packs_dir = user_style_packs_dir_for_request(request)
    register_user_style_packs_dir(catalog_file_path(request), packs_dir)
    combined = build_combined_catalog(base_data, packs_dir)
    return CatalogReloadResponse(
        schema_version=SCHEMA_VERSION,
        ok=not combined.errors,
        catalog=adapt_catalog(combined.data),
        errors=[StylePackIssue.model_validate(issue.as_dict()) for issue in combined.errors],
        warnings=[
            StylePackIssue.model_validate(issue.as_dict()) for issue in combined.warnings
        ],
        loadedStylePacks=combined.loaded_style_packs,
    )


@router.post(
    "/catalog/style-packs:import",
    response_model=StylePackImportResponse,
    response_model_exclude_none=True,
)
async def import_style_pack(
    request: Request,
    _token: str = Depends(require_session_token),
) -> StylePackImportResponse:
    """Valida e importa un Style Pack desde ``style.json`` o ``.zip``."""
    raw_body = await request.body()
    if not raw_body:
        raise APIError(400, "BAD_REQUEST", "Falta el archivo del Style Pack.")
    if len(raw_body) > MAX_UPLOAD_BYTES:
        raise APIError(
            400,
            "BAD_REQUEST",
            "El paquete del Style Pack supera el tamaño máximo permitido.",
            f"size={len(raw_body)}",
        )

    document = _decode_upload(request.headers.get("content-type", ""), raw_body)
    base_data = read_base_catalog_data(request)
    base_catalog = Catalog(base_data)
    validation = validate_style_pack_document(
        document,
        base_catalog=base_catalog,
        source=STYLE_PACK_FILENAME,
    )
    if not validation.ok or validation.document is None:
        details = [f"{issue.path}: {issue.message}" for issue in validation.errors]
        raise _catalog_validation_error(details)

    normalized = validation.document
    pack_id = str(normalized["id"])
    packs_dir = user_style_packs_dir_for_request(request)
    _write_style_pack_atomic(packs_dir, pack_id, normalized)
    register_user_style_packs_dir(catalog_file_path(request), packs_dir)

    combined = build_combined_catalog(base_data, packs_dir)
    return StylePackImportResponse(
        schema_version=SCHEMA_VERSION,
        imported=True,
        stylePack=StylePackDocument.model_validate(normalized),
        catalog=adapt_catalog(combined.data),
        warnings=[
            StylePackIssue.model_validate(issue.as_dict())
            for issue in validation.warnings
        ],
    )


__all__ = [
    "MAX_UPLOAD_BYTES",
    "adapt_catalog",
    "catalog_file_path",
    "data_dir_for",
    "get_catalog",
    "import_style_pack",
    "read_base_catalog_data",
    "reload_catalog",
    "resolve_catalog_path",
    "router",
    "user_style_packs_dir_for_request",
]

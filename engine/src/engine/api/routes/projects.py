"""Endpoints REST de proyectos: CRUD, workspace y generación de guion.

Implementa las operaciones del tag ``Projects`` de ``contracts/openapi.yaml``:

- ``GET /projects``, ``POST /projects``, ``GET/PATCH/DELETE /projects/{project_id}``
- ``POST /projects/{project_id}/script:generate``
- ``POST /projects/{project_id}/script:import``

Cada proyecto gestiona su workspace en
``<LAINA_DATA_DIR>/projects/<project_id>/``. El storyboard se persiste de forma
atómica (archivo temporal + ``os.replace``) en sincronía con SQLite.
"""

from __future__ import annotations

import inspect
import json
import os
import shutil
import tempfile
import uuid
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    Body,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from starlette.responses import FileResponse

from engine.api.auth import (
    require_session_token,
    unauthorized_payload,
    verify_ws_token,
)
from engine.api.errors import APIError
from engine.api.routes.catalog import resolve_catalog_path
from engine.api.routes.events import get_event_bus
from engine.api.schemas import (
    CreateProjectRequest,
    GenerateScriptRequest,
    Project,
    ProjectListResponse,
    SCHEMA_VERSION,
    UpdateProjectRequest,
)
from engine.config import get_settings
from engine.core.catalog_validator import Catalog, CatalogValidator
from engine.core.errors import CatalogValidationError
from engine.core.hashing import hash_audio
from engine.core.models.event import EventPhase, EventType
from engine.core.models.job import Job, JobType
from engine.core.models.storyboard import Scene, Storyboard
from engine.db.models import ProjectORM
from engine.db.repositories import JobRepository, ProjectRepository

router = APIRouter(tags=["Projects"])

STORYBOARD_FILENAME = "storyboard.json"
MAX_COVER_BYTES = 5 * 1024 * 1024
COVER_EXTENSIONS: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
COVER_FILENAMES: tuple[str, ...] = tuple(
    f"cover{extension}" for extension in COVER_EXTENSIONS.values()
)
COVER_MEDIA_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
}


# -- Dependencias y helpers compartidos -------------------------------------


def get_project_repo(request: Request) -> ProjectRepository:
    """Devuelve el ``ProjectRepository`` inicializado en ``app.state``."""
    state = request.app.state
    repo = getattr(state, "project_repo", None)
    if repo is None:
        session_factory = getattr(state, "session_factory", None)
        if session_factory is None:
            raise APIError(
                500,
                "INTERNAL_ERROR",
                "El repositorio de proyectos no está inicializado.",
            )
        repo = ProjectRepository(session_factory)
        state.project_repo = repo
    return repo


def get_job_repo(request: Request) -> JobRepository:
    """Devuelve el ``JobRepository`` inicializado en ``app.state``."""
    state = request.app.state
    repo = getattr(state, "job_repo", None)
    if repo is None:
        session_factory = getattr(state, "session_factory", None)
        if session_factory is None:
            raise APIError(
                500,
                "INTERNAL_ERROR",
                "El repositorio de trabajos no está inicializado.",
            )
        repo = JobRepository(session_factory)
        state.job_repo = repo
    return repo


def get_data_dir(request: Request) -> Path:
    """Directorio de datos configurado (``LAINA_DATA_DIR``)."""
    state = request.app.state
    settings = getattr(state, "settings", None) or get_settings()
    return Path(settings.laina_data_dir)


def project_workspace(request: Request, project_id: str) -> Path:
    """Ruta del workspace ``<LAINA_DATA_DIR>/projects/<project_id>``."""
    projects_root = get_data_dir(request) / "projects"
    candidate = projects_root / project_id
    try:
        resolved_root = projects_root.resolve()
        resolved_candidate = candidate.resolve()
    except OSError:
        resolved_root = projects_root.absolute()
        resolved_candidate = candidate.absolute()
    if resolved_candidate == resolved_root or resolved_root not in resolved_candidate.parents:
        raise APIError(
            400,
            "BAD_REQUEST",
            "Identificador de proyecto inválido.",
            project_id,
        )
    return candidate


def catalog_file_path(request: Request) -> Path:
    """Localiza el ``catalog.json`` activo (inyectado o del checkout)."""
    configured = getattr(request.app.state, "catalog_path", None)
    if configured is not None:
        return Path(configured)
    return resolve_catalog_path()


def load_catalog(request: Request) -> Catalog:
    """Carga el catálogo visual activo o responde ``500 INTERNAL_ERROR``."""
    path = catalog_file_path(request)
    try:
        return Catalog.load(path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise APIError(
            500,
            "INTERNAL_ERROR",
            "No se pudo leer el catálogo visual.",
            str(exc),
        ) from exc


def validate_style_pack(catalog: Catalog, style_pack: str) -> None:
    """Valida que el Style Pack exista en ``catalog.json`` (``422``)."""
    if style_pack not in catalog.style_packs:
        raise CatalogValidationError(
            [f"stylePack: Style Pack inexistente '{style_pack}'"]
        )


def invalidate_scene_artifacts(scene: Scene) -> None:
    """Invalida audio, duración real y subtítulos de una escena afectada."""
    scene.audio = None
    scene.actualDurationSec = None
    scene.captions = []


def _provider_value(provider: Any) -> str:
    return str(provider.value) if hasattr(provider, "value") else str(provider)


def _not_found_project(project_id: str) -> APIError:
    return APIError(
        404,
        "NOT_FOUND",
        "Proyecto no encontrado.",
        f"project_id={project_id}",
    )


def require_project(repo: ProjectRepository, project_id: str) -> ProjectORM:
    project = repo.get(project_id)
    if project is None:
        raise _not_found_project(project_id)
    return project


def project_to_dto(project: ProjectORM, data_dir: Path | None = None) -> Project:
    """Convierte la fila ORM al DTO público ``Project``.

    Si se proporciona ``data_dir``, ``output_video_path`` se publica únicamente
    cuando apunta a un ``.mp4`` existente, no vacío y contenido en
    ``<workspace>/output/`` (evitando exponer rutas rotas o archivos de 0 bytes).
    """
    output_video_path = project.output_video_path
    if data_dir is not None:
        output_video_path = _valid_output_video_path(
            data_dir, project.id, output_video_path
        )
    return Project(
        schema_version=SCHEMA_VERSION,
        id=project.id,
        title=project.title,
        topic=project.topic,
        status=project.status,  # type: ignore[arg-type]
        storyboard=project.storyboard(),
        output_video_path=output_video_path,
        cover_image_path=project.cover_image_path,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _valid_output_video_path(
    data_dir: Path, project_id: str, relative_path: str | None
) -> str | None:
    """Devuelve la ruta relativa si es un MP4 válido dentro del workspace.

    Rechaza rutas vacías, extensiones distintas de ``.mp4``, archivos
    inexistentes, de 0 bytes o que escapen de ``<workspace>/output/``.
    """
    if not relative_path:
        return None
    path = Path(relative_path)
    if path.suffix.lower() != ".mp4":
        return None
    workspace = data_dir / "projects" / project_id
    candidate = workspace / relative_path
    try:
        resolved_workspace = workspace.resolve()
        resolved_candidate = candidate.resolve()
        resolved_output = (workspace / "output").resolve()
    except OSError:
        return None
    if resolved_candidate == resolved_workspace or resolved_workspace not in resolved_candidate.parents:
        return None
    if resolved_output not in resolved_candidate.parents:
        return None
    try:
        if not resolved_candidate.is_file() or resolved_candidate.stat().st_size == 0:
            return None
    except OSError:
        return None
    return relative_path


def write_storyboard_temp(workspace: Path, content: str) -> Path:
    """Escribe el storyboard en un temporal del mismo directorio del workspace."""
    workspace.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix="storyboard.",
        suffix=".tmp",
        dir=str(workspace),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
            handle.flush()
            with suppress(OSError):
                os.fsync(handle.fileno())
    except Exception:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path


def persist_storyboard_update(
    *,
    repo: ProjectRepository,
    project_id: str,
    workspace: Path,
    new_storyboard_json: str,
    update_fields: Mapping[str, Any] | None = None,
    rollback_update: Mapping[str, Any] | None = None,
) -> ProjectORM:
    """Persiste BD y ``storyboard.json`` de forma atómica con rollback.

    Escribe primero un archivo temporal en el workspace, actualiza SQLite y
    solo entonces reemplaza ``storyboard.json`` con ``os.replace``. Ante
    cualquier fallo se restaura la fila previa y se elimina el temporal.
    """
    target = workspace / STORYBOARD_FILENAME
    tmp_path = write_storyboard_temp(workspace, new_storyboard_json)
    fields = dict(update_fields or {})
    fields["storyboard_json"] = new_storyboard_json
    try:
        updated = repo.update(project_id, **fields)
        if updated is None:
            raise _not_found_project(project_id)
        os.replace(tmp_path, target)
        return updated
    except Exception:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        if rollback_update is not None:
            with suppress(Exception):
                repo.update(project_id, **dict(rollback_update))
        raise


def emit_job_created(
    request: Request,
    *,
    job_id: str,
    project_id: str,
    message: str,
    scene_id: str | None = None,
) -> None:
    """Emite ``job.created`` conforme a ``contracts/event.schema.json``."""
    bus = get_event_bus(request.app)
    bus.emit(
        EventType.job_created,
        message,
        job_id=job_id,
        project_id=project_id,
        phase=EventPhase.queued,
        progress=0.0,
        scene_id=scene_id,
    )


async def wake_job_worker(request: Request) -> None:
    """Despierta al ``JobWorker`` si la aplicación lo tiene inyectado."""
    worker = getattr(request.app.state, "job_worker", None)
    if worker is None:
        return
    wake = getattr(worker, "wake", None)
    if not callable(wake):
        return
    result = wake()
    if inspect.isawaitable(result):
        await result


# -- Prevalidación de catálogo antes de la validación Pydantic --------------


async def _read_json_body_no_raise(request: Request) -> Any:
    try:
        return await request.json()
    except Exception:  # noqa: BLE001 - el manejador de FastAPI reportará el error
        return None


async def precheck_project_style_pack(
    request: Request,
    _token: str = Depends(require_session_token),
) -> None:
    """Reporta ``CATALOG_VALIDATION_ERROR`` si el ``stylePack`` no existe.

    Se ejecuta como subdependencia antes de que FastAPI valide el DTO, de modo
    que un Style Pack inexistente responde ``422 CATALOG_VALIDATION_ERROR`` con
    el código de catálogo en lugar de un error genérico de enum.
    """
    payload = await _read_json_body_no_raise(request)
    if not isinstance(payload, Mapping):
        return
    style = payload.get("stylePack")
    if not isinstance(style, str):
        return
    catalog = load_catalog(request)
    if style not in catalog.style_packs:
        raise CatalogValidationError(
            [f"stylePack: Style Pack inexistente '{style}'"]
        )


# -- Endpoints --------------------------------------------------------------


@router.get("/projects", response_model=ProjectListResponse)
async def list_projects(
    request: Request,
    _token: str = Depends(require_session_token),
) -> ProjectListResponse:
    """Lista todos los proyectos existentes."""
    repo = get_project_repo(request)
    data_dir = get_data_dir(request)
    return ProjectListResponse(
        schema_version=SCHEMA_VERSION,
        items=[project_to_dto(project, data_dir) for project in repo.list()],
    )


@router.post("/projects", status_code=201, response_model=Project)
async def create_project(
    request: Request,
    payload: CreateProjectRequest,
    _token: str = Depends(require_session_token),
    _precheck: None = Depends(precheck_project_style_pack),
) -> Project:
    """Crea un proyecto y prepara su workspace en disco."""
    catalog = load_catalog(request)
    style_pack = payload.stylePack.value
    validate_style_pack(catalog, style_pack)

    topic = payload.topic
    raw_title = payload.title.strip() if isinstance(payload.title, str) else ""
    title = raw_title or topic.strip()[:140] or "Proyecto sin título"
    if len(title) > 140:
        title = title[:140]

    config: dict[str, Any] = {
        "stylePack": style_pack,
        "targetDurationSec": float(payload.targetDurationSec),
        "fps": int(payload.fps.value),
        "voice": (
            payload.voice.model_dump(mode="json")
            if payload.voice is not None
            else None
        ),
    }

    repo = get_project_repo(request)
    project_id = uuid.uuid4().hex
    workspace = project_workspace(request, project_id)
    project = repo.create(
        project_id=project_id,
        title=title,
        topic=topic,
        status="draft",
        config_json=config,
    )
    try:
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "audio").mkdir(parents=True, exist_ok=True)
        (workspace / "output").mkdir(parents=True, exist_ok=True)
    except Exception:
        repo.delete(project_id)
        raise
    return project_to_dto(project, get_data_dir(request))


@router.get("/projects/{project_id}", response_model=Project)
async def get_project(
    project_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Project:
    """Obtiene un proyecto con su storyboard actual o ``null``."""
    repo = get_project_repo(request)
    return project_to_dto(require_project(repo, project_id), get_data_dir(request))


@router.patch("/projects/{project_id}", response_model=Project)
async def update_project(
    project_id: str,
    request: Request,
    payload: UpdateProjectRequest,
    _token: str = Depends(require_session_token),
    _precheck: None = Depends(precheck_project_style_pack),
) -> Project:
    """Actualiza metadatos/configuración y propaga cambios al storyboard."""
    repo = get_project_repo(request)
    project = require_project(repo, project_id)

    catalog: Catalog | None = None
    if payload.stylePack is not None:
        catalog = load_catalog(request)
        validate_style_pack(catalog, payload.stylePack.value)

    config = dict(project.config_dict())
    update_fields: dict[str, Any] = {}

    if payload.title is not None:
        update_fields["title"] = payload.title
    if payload.topic is not None:
        update_fields["topic"] = payload.topic

    config_changed = False
    if payload.stylePack is not None:
        config["stylePack"] = payload.stylePack.value
        config_changed = True
    if payload.targetDurationSec is not None:
        config["targetDurationSec"] = float(payload.targetDurationSec)
        config_changed = True
    if payload.fps is not None:
        config["fps"] = int(payload.fps.value)
        config_changed = True
    if payload.voice is not None:
        config["voice"] = payload.voice.model_dump(mode="json")
        config_changed = True
    if config_changed:
        update_fields["config_json"] = config

    storyboard = project.storyboard()
    if storyboard is None:
        if not update_fields:
            return project_to_dto(project, get_data_dir(request))
        updated = repo.update(project_id, **update_fields)
        if updated is None:
            raise _not_found_project(project_id)
        return project_to_dto(updated, get_data_dir(request))

    has_changes = any(
        value is not None
        for value in (
            payload.title,
            payload.topic,
            payload.stylePack,
            payload.targetDurationSec,
            payload.fps,
            payload.voice,
        )
    )
    if not has_changes:
        return project_to_dto(project)

    new_storyboard = storyboard.model_copy(deep=True)
    if payload.title is not None:
        new_storyboard.title = payload.title
    if payload.topic is not None:
        new_storyboard.topic = payload.topic
    if payload.stylePack is not None:
        new_storyboard.stylePack = payload.stylePack
        for scene in new_storyboard.scenes:
            scene.composition.stylePack = payload.stylePack
    if payload.targetDurationSec is not None:
        new_storyboard.targetDurationSec = float(payload.targetDurationSec)
    if payload.fps is not None:
        new_storyboard.fps = payload.fps
    if payload.voice is not None:
        old_voice = storyboard.voice
        new_voice = payload.voice
        new_storyboard.voice = new_voice
        if old_voice != new_voice:
            for scene in new_storyboard.scenes:
                old_hash = hash_audio(
                    narration=scene.narration,
                    provider=_provider_value(old_voice.provider),
                    voice_id=old_voice.voiceId,
                    speed=old_voice.speed,
                )
                new_hash = hash_audio(
                    narration=scene.narration,
                    provider=_provider_value(new_voice.provider),
                    voice_id=new_voice.voiceId,
                    speed=new_voice.speed,
                )
                if old_hash != new_hash:
                    invalidate_scene_artifacts(scene)

    if payload.stylePack is not None:
        assert catalog is not None
        CatalogValidator(catalog).validate_storyboard(new_storyboard)

    new_storyboard_json = new_storyboard.model_dump_json()
    rollback = {
        "title": project.title,
        "topic": project.topic,
        "config_json": project.config_json,
        "storyboard_json": project.storyboard_json,
    }
    workspace = project_workspace(request, project_id)
    updated = persist_storyboard_update(
        repo=repo,
        project_id=project_id,
        workspace=workspace,
        new_storyboard_json=new_storyboard_json,
        update_fields=update_fields,
        rollback_update=rollback,
    )
    return project_to_dto(updated, get_data_dir(request))


@router.delete("/projects/{project_id}", status_code=204, response_class=Response)
async def delete_project(
    project_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Response:
    """Elimina un proyecto sin trabajos activos, su BD y su workspace."""
    repo = get_project_repo(request)
    require_project(repo, project_id)
    job_repo = get_job_repo(request)
    if job_repo.has_active_job(project_id):
        raise APIError(
            409,
            "CONFLICT",
            "No se puede eliminar un proyecto con un trabajo activo.",
            f"project_id={project_id}",
        )
    workspace = project_workspace(request, project_id)
    if not repo.delete(project_id):
        raise _not_found_project(project_id)
    shutil.rmtree(workspace, ignore_errors=True)
    return Response(status_code=204)


@router.post(
    "/projects/{project_id}/script:import",
    response_model=Project,
)
async def import_project_script(
    project_id: str,
    request: Request,
    payload: Storyboard = Body(...),
    _token: str = Depends(require_session_token),
) -> Project:
    """Importa manualmente un storyboard ya validado y lo persiste de forma atómica."""
    project_repo = get_project_repo(request)
    project = require_project(project_repo, project_id)
    job_repo = get_job_repo(request)
    if job_repo.has_active_job(project_id):
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto ya tiene un trabajo activo.",
            f"project_id={project_id}",
        )

    catalog = load_catalog(request)
    CatalogValidator(catalog).validate_storyboard(payload)

    workspace = project_workspace(request, project_id)
    rollback = {
        "title": project.title,
        "topic": project.topic,
        "status": project.status,
        "storyboard_json": project.storyboard_json,
    }
    updated = persist_storyboard_update(
        repo=project_repo,
        project_id=project_id,
        workspace=workspace,
        new_storyboard_json=payload.model_dump_json(),
        update_fields={
            "title": payload.title,
            "topic": payload.topic,
            "status": "ready",
        },
        rollback_update=rollback,
    )
    return project_to_dto(updated, get_data_dir(request))


@router.post(
    "/projects/{project_id}/script:generate",
    status_code=202,
    response_model=Job,
)
async def generate_project_script(
    project_id: str,
    request: Request,
    payload: GenerateScriptRequest | None = Body(default=None),
    _token: str = Depends(require_session_token),
    _precheck: None = Depends(precheck_project_style_pack),
) -> Job:
    """Encola un trabajo ``script`` con sus parámetros en ``payload_json``."""
    project_repo = get_project_repo(request)
    project = require_project(project_repo, project_id)
    job_repo = get_job_repo(request)
    if job_repo.has_active_job(project_id):
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto ya tiene un trabajo activo.",
            f"project_id={project_id}",
        )

    body = payload if payload is not None else GenerateScriptRequest()
    config = project.config_dict()
    style_pack = (
        body.stylePack.value
        if body.stylePack is not None
        else str(config.get("stylePack") or "editorial")
    )
    catalog = load_catalog(request)
    validate_style_pack(catalog, style_pack)

    target_raw = (
        body.targetDurationSec
        if body.targetDurationSec is not None
        else config.get("targetDurationSec", 45.0)
    )
    try:
        target_duration = float(target_raw)
    except (TypeError, ValueError):
        target_duration = 45.0

    payload_data: dict[str, Any] = {
        "instructions": body.instructions,
        "stylePack": style_pack,
        "targetDurationSec": target_duration,
    }
    job = job_repo.enqueue(project_id, JobType.script, payload=payload_data)
    emit_job_created(
        request,
        job_id=job.id,
        project_id=project_id,
        message="Trabajo de generación de guion encolado.",
    )
    await wake_job_worker(request)
    return job.to_pydantic()


# -- Portada local del proyecto ---------------------------------------------


def detect_cover_media_type(data: bytes) -> str | None:
    """Detecta el tipo real de imagen por firma binaria (PNG, JPEG o WebP)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if (
        len(data) >= 12
        and data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
    ):
        return "image/webp"
    return None


def remove_cover_files(workspace: Path) -> None:
    """Elimina únicamente los archivos de portada permitidos en el workspace."""
    for filename in COVER_FILENAMES:
        with suppress(OSError):
            (workspace / filename).unlink(missing_ok=True)


@router.post("/projects/{project_id}/cover", response_model=Project)
async def upload_project_cover(
    project_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Project:
    """Valida y persiste localmente la portada del proyecto como ``cover.<ext>``."""
    repo = get_project_repo(request)
    require_project(repo, project_id)

    raw_content_type = request.headers.get("content-type", "")
    declared_type = raw_content_type.split(";", 1)[0].strip().lower()
    if declared_type not in COVER_EXTENSIONS:
        raise APIError(
            400,
            "BAD_REQUEST",
            "Tipo de portada no admitido; usa PNG, JPEG o WebP.",
            declared_type or None,
        )

    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_COVER_BYTES:
                raise APIError(
                    400,
                    "BAD_REQUEST",
                    "La portada no puede superar 5 MB.",
                    f"content_length={content_length}",
                )
        except ValueError:
            pass

    data = await request.body()
    if not data:
        raise APIError(
            400,
            "BAD_REQUEST",
            "La imagen de portada está vacía.",
        )
    if len(data) > MAX_COVER_BYTES:
        raise APIError(
            400,
            "BAD_REQUEST",
            "La portada no puede superar 5 MB.",
            f"size={len(data)}",
        )

    detected_type = detect_cover_media_type(data)
    if detected_type is None or detected_type != declared_type:
        raise APIError(
            400,
            "BAD_REQUEST",
            "El contenido de la portada no coincide con una imagen PNG, JPEG o WebP válida.",
            f"declared={declared_type}; detected={detected_type or 'unknown'}",
        )

    workspace = project_workspace(request, project_id)
    workspace.mkdir(parents=True, exist_ok=True)
    filename = f"cover{COVER_EXTENSIONS[detected_type]}"  # nunca usa nombres del cliente
    target = workspace / filename
    fd, tmp_name = tempfile.mkstemp(prefix="cover.", suffix=".tmp", dir=str(workspace))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            with suppress(OSError):
                os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise

    for other in COVER_FILENAMES:
        if other != filename:
            with suppress(OSError):
                (workspace / other).unlink(missing_ok=True)

    updated = repo.update(project_id, cover_image_path=filename)
    if updated is None:
        raise _not_found_project(project_id)
    return project_to_dto(updated, get_data_dir(request))


@router.delete("/projects/{project_id}/cover", response_model=Project)
async def delete_project_cover(
    project_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Project:
    """Elimina la portada local del proyecto y limpia ``cover_image_path``."""
    repo = get_project_repo(request)
    require_project(repo, project_id)
    workspace = project_workspace(request, project_id)
    remove_cover_files(workspace)
    updated = repo.update(project_id, cover_image_path=None)
    if updated is None:
        raise _not_found_project(project_id)
    return project_to_dto(updated, get_data_dir(request))


@router.get("/projects/{project_id}/media", response_class=FileResponse)
async def get_project_media_with_cover(
    project_id: str,
    request: Request,
    path: str | None = Query(default=None),
    token: str | None = Query(default=None),
) -> FileResponse:
    """Sirve WAV/MP4 y la portada ``cover.*`` del workspace con soporte Range.

    Reutiliza las garantías de contención de ``engine.api.routes.media`` y
    añade exclusivamente la portada en la raíz del workspace.
    """
    from engine.api.routes.media import (
        normalize_media_path,
        resolve_media_file,
    )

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
    if len(parts) == 1 and parts[0] in COVER_FILENAMES:
        candidate = workspace / parts[0]
        try:
            resolved_workspace = workspace.resolve()
            resolved_candidate = candidate.resolve()
        except OSError as exc:
            raise APIError(
                400,
                "BAD_REQUEST",
                "No se pudo resolver la ruta de la portada solicitada.",
                str(exc),
            ) from exc
        if resolved_candidate.parent != resolved_workspace:
            raise APIError(
                400,
                "BAD_REQUEST",
                "La portada solicitada queda fuera del workspace permitido.",
                "/".join(parts),
            )
        suffix = resolved_candidate.suffix.lower()
        if suffix not in COVER_MEDIA_TYPES:
            raise APIError(
                400,
                "BAD_REQUEST",
                "Extensión de portada no permitida.",
                suffix or parts[0],
            )
        if not resolved_candidate.is_file():
            raise APIError(
                404,
                "NOT_FOUND",
                "Archivo de medio no encontrado.",
                "/".join(parts),
            )
        return FileResponse(resolved_candidate, media_type=COVER_MEDIA_TYPES[suffix])

    resolved_file, media_type = resolve_media_file(workspace, parts)
    return FileResponse(resolved_file, media_type=media_type)


__all__ = [
    "COVER_EXTENSIONS",
    "COVER_FILENAMES",
    "COVER_MEDIA_TYPES",
    "MAX_COVER_BYTES",
    "delete_project_cover",
    "detect_cover_media_type",
    "get_project_media_with_cover",
    "remove_cover_files",
    "upload_project_cover",
    "STORYBOARD_FILENAME",
    "catalog_file_path",
    "create_project",
    "delete_project",
    "emit_job_created",
    "generate_project_script",
    "get_data_dir",
    "get_job_repo",
    "get_project",
    "get_project_repo",
    "import_project_script",
    "invalidate_scene_artifacts",
    "list_projects",
    "load_catalog",
    "persist_storyboard_update",
    "precheck_project_style_pack",
    "project_to_dto",
    "project_workspace",
    "require_project",
    "router",
    "update_project",
    "validate_style_pack",
    "wake_job_worker",
    "write_storyboard_temp",
]

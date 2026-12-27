"""Endpoints REST de escenas: listado, edición validada y regeneración.

Implementa las operaciones del tag ``Scenes`` de ``contracts/openapi.yaml``:

- ``GET /projects/{project_id}/scenes``
- ``PATCH /projects/{project_id}/scenes/{scene_id}``
- ``POST /projects/{project_id}/scenes/{scene_id}/regenerate``

La edición valida la composición contra ``catalog.json`` y solo invalida
``audio``, ``actualDurationSec`` y ``captions`` de la escena afectada cuando
cambia su ``narration``. La regeneración encola un trabajo
``scene_regenerate`` sin rehacer el resto del video.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Body, Depends, Request

from engine.api.auth import require_session_token
from engine.api.errors import APIError
from engine.api.routes.projects import (
    emit_job_created,
    get_job_repo,
    get_project_repo,
    invalidate_scene_artifacts,
    load_catalog,
    persist_storyboard_update,
    project_workspace,
    require_project,
    wake_job_worker,
)
from engine.api.schemas import (
    RegenerateSceneRequest,
    SCHEMA_VERSION,
    SceneListResponse,
    UpdateSceneRequest,
)
from engine.core.catalog_validator import Catalog, CatalogValidator
from engine.core.errors import CatalogValidationError
from engine.core.models.job import Job, JobType
from engine.core.models.storyboard import Scene, Storyboard

router = APIRouter(tags=["Scenes"])


# -- Prevalidación de catálogo antes de la validación Pydantic --------------


async def _read_json_body_no_raise(request: Request) -> Any:
    try:
        return await request.json()
    except Exception:  # noqa: BLE001 - FastAPI reportará el error de JSON
        return None


def _collect_composition_catalog_issues(
    catalog: Catalog,
    composition: Any,
) -> list[str]:
    """Detecta problemas de catálogo que Pydantic rechazaría con otro código."""
    if not isinstance(composition, Mapping):
        return []
    issues: list[str] = []
    style_pack = composition.get("stylePack")
    if isinstance(style_pack, str) and style_pack not in catalog.style_packs:
        issues.append(
            f"scene.composition.stylePack: Style Pack inexistente '{style_pack}'"
        )

    color_fields: list[tuple[str, str]] = []
    character_color = composition.get("characterColorToken")
    if isinstance(character_color, str):
        color_fields.append(
            ("scene.composition.characterColorToken", character_color)
        )
    card = composition.get("card")
    if isinstance(card, Mapping) and isinstance(card.get("color"), str):
        color_fields.append(("scene.composition.card.color", str(card["color"])))
    props = composition.get("props")
    if isinstance(props, list):
        for index, prop in enumerate(props):
            if isinstance(prop, Mapping) and isinstance(prop.get("color"), str):
                color_fields.append(
                    (f"scene.composition.props[{index}].color", str(prop["color"]))
                )

    for context, token in color_fields:
        if token.startswith("#"):
            issues.append(
                f"{context}: color literal hexadecimal no permitido ('{token}'); "
                "usa un token del Style Pack activo"
            )
    return issues


async def precheck_scene_catalog_body(
    request: Request,
    _token: str = Depends(require_session_token),
) -> None:
    """Emite ``CATALOG_VALIDATION_ERROR`` por Style Pack o colores ``#hex``."""
    body = await _read_json_body_no_raise(request)
    if not isinstance(body, Mapping):
        return
    composition = body.get("composition")
    if composition is None:
        return
    catalog = load_catalog(request)
    issues = _collect_composition_catalog_issues(catalog, composition)
    if issues:
        raise CatalogValidationError(issues)


# -- Endpoints --------------------------------------------------------------


@router.get("/projects/{project_id}/scenes", response_model=SceneListResponse)
async def list_scenes(
    project_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> SceneListResponse:
    """Lista las escenas del storyboard ordenadas por ``order``."""
    repo = get_project_repo(request)
    project = require_project(repo, project_id)
    storyboard = project.storyboard()
    items: list[Scene] = []
    if storyboard is not None:
        items = sorted(storyboard.scenes, key=lambda scene: scene.order)
    return SceneListResponse(
        schema_version=SCHEMA_VERSION,
        project_id=project_id,
        items=items,
    )


@router.patch(
    "/projects/{project_id}/scenes/{scene_id}",
    response_model=Scene,
)
async def update_scene(
    project_id: str,
    scene_id: str,
    request: Request,
    payload: UpdateSceneRequest,
    _token: str = Depends(require_session_token),
    _precheck: None = Depends(precheck_scene_catalog_body),
) -> Scene:
    """Edita una escena, valida su composición y persiste de forma atómica."""
    repo = get_project_repo(request)
    project = require_project(repo, project_id)
    storyboard = project.storyboard()
    target_exists = storyboard is not None and any(
        scene.id == scene_id for scene in storyboard.scenes
    )
    if storyboard is None or not target_exists:
        raise APIError(
            404,
            "NOT_FOUND",
            "Escena no encontrada.",
            f"project_id={project_id}; scene_id={scene_id}",
        )

    updated_storyboard = storyboard.model_copy(deep=True)
    scene = next(
        item for item in updated_storyboard.scenes if item.id == scene_id
    )
    old_narration = scene.narration

    if payload.narration is not None:
        scene.narration = payload.narration
    if payload.onScreenText is not None:
        scene.onScreenText = payload.onScreenText
    if payload.durationSec is not None:
        scene.durationSec = float(payload.durationSec)
    if payload.composition is not None:
        scene.composition = payload.composition.model_copy(deep=True)

    if scene.narration != old_narration:
        invalidate_scene_artifacts(scene)

    catalog = load_catalog(request)
    CatalogValidator(catalog).validate_scene(scene)

    try:
        validated_storyboard = Storyboard.model_validate(
            updated_storyboard.model_dump(mode="json")
        )
    except Exception as exc:  # noqa: BLE001 - Pydantic ValidationError
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "La escena no cumple el esquema esperado.",
            str(exc),
        ) from exc

    updated_scene = next(
        item for item in validated_storyboard.scenes if item.id == scene_id
    )
    old_storyboard_json = project.storyboard_json or storyboard.model_dump_json()
    workspace = project_workspace(request, project_id)
    persist_storyboard_update(
        repo=repo,
        project_id=project_id,
        workspace=workspace,
        new_storyboard_json=validated_storyboard.model_dump_json(),
        rollback_update={"storyboard_json": old_storyboard_json},
    )
    return updated_scene


@router.post(
    "/projects/{project_id}/scenes/{scene_id}/regenerate",
    status_code=202,
    response_model=Job,
)
async def regenerate_scene(
    project_id: str,
    scene_id: str,
    request: Request,
    payload: RegenerateSceneRequest | None = Body(default=None),
    _token: str = Depends(require_session_token),
) -> Job:
    """Encola un trabajo ``scene_regenerate`` para una sola escena."""
    repo = get_project_repo(request)
    project = require_project(repo, project_id)
    storyboard = project.storyboard()
    scene_exists = storyboard is not None and any(
        scene.id == scene_id for scene in storyboard.scenes
    )
    if storyboard is None or not scene_exists:
        raise APIError(
            404,
            "NOT_FOUND",
            "Escena no encontrada.",
            f"project_id={project_id}; scene_id={scene_id}",
        )

    job_repo = get_job_repo(request)
    if job_repo.has_active_job(project_id):
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto ya tiene un trabajo activo.",
            f"project_id={project_id}",
        )

    body = payload if payload is not None else RegenerateSceneRequest()
    job = job_repo.enqueue(
        project_id,
        JobType.scene_regenerate,
        scene_ids=[scene_id],
        payload={"steps": list(body.steps)},
    )
    emit_job_created(
        request,
        job_id=job.id,
        project_id=project_id,
        message="Trabajo de regeneración de escena encolado.",
        scene_id=scene_id,
    )
    await wake_job_worker(request)
    return job.to_pydantic()


__all__ = [
    "list_scenes",
    "precheck_scene_catalog_body",
    "regenerate_scene",
    "router",
    "update_scene",
]

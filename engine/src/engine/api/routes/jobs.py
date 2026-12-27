"""Endpoints REST de la cola persistente de trabajos (``/jobs``).

Implementa las operaciones del tag ``Jobs`` de ``contracts/openapi.yaml``:

- ``GET /jobs`` (filtros opcionales ``?project_id=`` y ``?status=``)
- ``POST /jobs`` (``202``, valida proyecto y prerrequisitos del ``JobType``)
- ``GET /jobs/{job_id}`` (``200``)
- ``POST /jobs/{job_id}/cancel`` (``200``)
- ``POST /jobs/{job_id}/retry`` (``202``)

Reglas clave:

- Encollar exige que el proyecto exista y que el tipo de trabajo cumpla sus
  prerrequisitos (storyboard previo para ``tts``/``transcribe``/``render`` y
  ``scene_regenerate``; ``scene_ids`` válidos para ``scene_regenerate``).
- ``409 CONFLICT`` si el proyecto ya tiene un trabajo ``pending``/``running``
  o ante transiciones inválidas (``cancel`` sobre terminales, ``retry`` sobre
  ``pending``/``running``/``done``).
- ``cancel`` sobre ``pending`` marca ``cancelled`` en BD y emite
  ``job.cancelled``. Sobre ``running`` solo señala cancelación cooperativa al
  ``JobWorker`` (que en T-015 hará la transición final a ``cancelled``) y
  también emite ``job.cancelled`` desde el router.
- ``retry`` desde ``failed``/``cancelled`` limpia error/OOM, incrementa
  ``attempt``, emite ``job.created`` y despierta al worker.
"""

from __future__ import annotations

import inspect
from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from engine.api.auth import require_session_token
from engine.api.errors import APIError
from engine.api.routes.events import get_event_bus
from engine.api.routes.projects import (
    emit_job_created,
    get_job_repo,
    get_project_repo,
    require_project,
    wake_job_worker,
)
from engine.api.schemas import CreateJobRequest, JobListResponse, SCHEMA_VERSION
from engine.core.models.event import EventType
from engine.core.models.job import Job, JobStatus, JobType
from engine.db.models import JobORM, ProjectORM

router = APIRouter(tags=["Jobs"])

# Tipos que exigen un storyboard ya generado en el proyecto.
_STORYBOARD_REQUIRED = (
    JobType.tts,
    JobType.transcribe,
    JobType.render,
    JobType.scene_regenerate,
)

# Estados terminales: no admiten ``cancel``.
_TERMINAL_STATUSES = (JobStatus.done, JobStatus.failed, JobStatus.cancelled)

# Estados que admiten ``retry`` (solo fallidos o cancelados).
_RETRIABLE_STATUSES = (JobStatus.failed, JobStatus.cancelled)

# Etiquetas legibles para el evento ``job.created``.
_JOB_TYPE_LABELS = {
    JobType.full_pipeline: "video completo",
    JobType.script: "guion",
    JobType.tts: "voz",
    JobType.transcribe: "transcripción",
    JobType.render: "render",
    JobType.scene_regenerate: "regeneración de escena",
}


# -- Helpers ---------------------------------------------------------------


def _not_found_job(job_id: str) -> APIError:
    return APIError(
        404,
        "NOT_FOUND",
        "Trabajo no encontrado.",
        f"job_id={job_id}",
    )


def _validate_prerequisites(
    project: ProjectORM,
    job_type: JobType,
    scene_ids: list[str] | None,
) -> None:
    """Valida storyboard y escenas previos según el ``JobType`` solicitado."""
    if job_type not in _STORYBOARD_REQUIRED:
        return

    storyboard = project.storyboard()
    if storyboard is None:
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto no tiene storyboard; genera primero el guion.",
            f"project_id={project.id}; type={job_type.value}",
        )

    if job_type is not JobType.scene_regenerate:
        return

    if not scene_ids:
        raise APIError(
            422,
            "VALIDATION_ERROR",
            "scene_ids es obligatorio para scene_regenerate.",
            f"project_id={project.id}",
        )
    existing = {scene.id for scene in storyboard.scenes}
    for scene_id in scene_ids:
        if scene_id not in existing:
            raise APIError(
                404,
                "NOT_FOUND",
                "Escena no encontrada.",
                f"project_id={project.id}; scene_id={scene_id}",
            )


def emit_job_cancelled(
    request: Request,
    *,
    job: JobORM,
    message: str = "Trabajo cancelado.",
) -> None:
    """Emite ``job.cancelled`` conforme a ``contracts/event.schema.json``."""
    bus = get_event_bus(request.app)
    bus.emit(
        EventType.job_cancelled,
        message,
        job_id=job.id,
        project_id=job.project_id,
        phase=job.phase,
    )


async def signal_job_cancel(request: Request, job_id: str) -> bool:
    """Señala cancelación cooperativa al ``JobWorker`` si está inyectado.

    Devuelve ``True`` si se invocó un método de cancelación en el worker;
    ``False`` si no hay worker o no expone dicho método.
    """
    worker = getattr(request.app.state, "job_worker", None)
    if worker is None:
        return False
    cancel = getattr(worker, "request_cancel", None) or getattr(worker, "cancel", None)
    if not callable(cancel):
        return False
    result = cancel(job_id)
    if inspect.isawaitable(result):
        await result
    return True


# -- Endpoints --------------------------------------------------------------


@router.get("/jobs", response_model=JobListResponse)
async def list_jobs(
    request: Request,
    project_id: str | None = Query(default=None),
    status: JobStatus | None = Query(default=None),
    _token: str = Depends(require_session_token),
) -> JobListResponse:
    """Lista los trabajos de la cola con filtros opcionales."""
    repo = get_job_repo(request)
    jobs = repo.list(project_id=project_id, status=status)
    return JobListResponse(
        schema_version=SCHEMA_VERSION,
        items=[job.to_pydantic() for job in jobs],
    )


@router.post("/jobs", status_code=202, response_model=Job)
async def create_job(
    request: Request,
    payload: CreateJobRequest,
    _token: str = Depends(require_session_token),
) -> Job:
    """Encola un trabajo validando proyecto, prerrequisitos y trabajo activo."""
    project_repo = get_project_repo(request)
    project = require_project(project_repo, payload.project_id)

    job_repo = get_job_repo(request)
    if job_repo.has_active_job(payload.project_id):
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto ya tiene un trabajo activo.",
            f"project_id={payload.project_id}",
        )

    _validate_prerequisites(project, payload.type, payload.scene_ids)

    enqueue_payload: dict[str, Any] | None = None
    if payload.type is JobType.scene_regenerate:
        enqueue_payload = {"steps": ["tts", "transcribe", "render"]}

    job = job_repo.enqueue(
        payload.project_id,
        payload.type,
        scene_ids=payload.scene_ids,
        payload=enqueue_payload,
    )
    label = _JOB_TYPE_LABELS.get(payload.type, payload.type.value)
    emit_job_created(
        request,
        job_id=job.id,
        project_id=payload.project_id,
        message=f"Trabajo de {label} encolado.",
    )
    await wake_job_worker(request)
    return job.to_pydantic()


@router.get("/jobs/{job_id}", response_model=Job)
async def get_job(
    job_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Job:
    """Detalle de un trabajo conforme a ``job.schema.json``."""
    repo = get_job_repo(request)
    job = repo.get(job_id)
    if job is None:
        raise _not_found_job(job_id)
    return job.to_pydantic()


@router.post("/jobs/{job_id}/cancel", response_model=Job)
async def cancel_job(
    job_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Job:
    """Cancela un trabajo ``pending`` o ``running``.

    - ``pending``: se marca ``cancelled`` en BD de inmediato.
    - ``running``: se señala cancelación cooperativa al ``JobWorker``; la
      transición final a ``cancelled`` en BD la efectúa el worker (T-015).
    """
    repo = get_job_repo(request)
    job = repo.get(job_id)
    if job is None:
        raise _not_found_job(job_id)

    status = JobStatus(job.status)
    if status in _TERMINAL_STATUSES:
        raise APIError(
            409,
            "CONFLICT",
            "No se puede cancelar un trabajo ya finalizado.",
            f"job_id={job_id}; status={status.value}",
        )

    if status is JobStatus.pending:
        cancelled = repo.mark_cancelled(job_id)
        if cancelled is None:
            cancelled = repo.get(job_id)
        if cancelled is None:
            raise _not_found_job(job_id)
        emit_job_cancelled(request, job=cancelled)
        return cancelled.to_pydantic()

    # status is running
    await signal_job_cancel(request, job_id)
    emit_job_cancelled(request, job=job)
    return job.to_pydantic()


@router.post("/jobs/{job_id}/retry", status_code=202, response_model=Job)
async def retry_job(
    job_id: str,
    request: Request,
    _token: str = Depends(require_session_token),
) -> Job:
    """Reintenta un trabajo ``failed`` o ``cancelled`` limpiando errores previos."""
    repo = get_job_repo(request)
    job = repo.get(job_id)
    if job is None:
        raise _not_found_job(job_id)

    status = JobStatus(job.status)
    if status not in _RETRIABLE_STATUSES:
        raise APIError(
            409,
            "CONFLICT",
            "Solo se puede reintentar un trabajo fallido o cancelado.",
            f"job_id={job_id}; status={status.value}",
        )
    if repo.has_active_job(job.project_id):
        raise APIError(
            409,
            "CONFLICT",
            "El proyecto ya tiene un trabajo activo.",
            f"project_id={job.project_id}",
        )

    retried = repo.retry_job(job_id)
    if retried is None:
        retried = repo.get(job_id)
    if retried is None:
        raise _not_found_job(job_id)

    label = _JOB_TYPE_LABELS.get(JobType(retried.type), retried.type)
    emit_job_created(
        request,
        job_id=retried.id,
        project_id=retried.project_id,
        message=f"Trabajo de {label} reintentado.",
    )
    await wake_job_worker(request)
    return retried.to_pydantic()


__all__ = [
    "cancel_job",
    "create_job",
    "emit_job_cancelled",
    "get_job",
    "list_jobs",
    "retry_job",
    "router",
    "signal_job_cancel",
]

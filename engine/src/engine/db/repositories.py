"""Repositorios atómicos para proyectos y la cola persistente de trabajos.

Cada operación abre una sesión corta y confirma su propia unidad de trabajo.
Las operaciones sensibles a concurrencia (``claim_next_pending``,
``recover_interrupted_jobs``, ``requeue_on_shutdown``, ``mark_cancelled`` y
``retry_job``) usan ``BEGIN IMMEDIATE`` para serializar escritores en SQLite.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from engine.core.models.job import (
    FallbackProfile,
    JobArtifacts,
    JobError,
    JobPhase,
    JobStatus,
    JobType,
    SceneId,
)
from engine.db.models import JobORM, ProjectORM, dump_json, utc_now_iso

_UNSET: Any = object()
_ACTIVE_STATUSES = (JobStatus.pending.value, JobStatus.running.value)


def _as_json_text(value: Any) -> str | None:
    """Acepta modelos Pydantic/mappings o texto JSON ya serializado."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return dump_json(value)


def _enum_value(value: Any) -> Any:
    return value.value if hasattr(value, "value") else value


def _scene_id_value(scene_id: SceneId | str) -> str:
    return scene_id.root if isinstance(scene_id, SceneId) else str(scene_id)


def _begin_immediate(session: Session) -> None:
    """Toma el lock de escritura de SQLite antes de leer/modificar la cola."""
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


class ProjectRepository:
    """Acceso a la tabla ``projects``."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create(
        self,
        *,
        project_id: str | None = None,
        title: str,
        topic: str,
        status: str = "draft",
        config_json: str | dict[str, Any] | None = None,
        storyboard_json: str | None = None,
        output_video_path: str | None = None,
        cover_image_path: str | None = None,
    ) -> ProjectORM:
        now = utc_now_iso()
        config_text = _as_json_text(config_json) if config_json is not None else "{}"
        project = ProjectORM(
            id=project_id or uuid.uuid4().hex,
            title=title,
            topic=topic,
            status=_enum_value(status),
            config_json=config_text or "{}",
            storyboard_json=storyboard_json,
            output_video_path=output_video_path,
            cover_image_path=cover_image_path,
            created_at=now,
            updated_at=now,
        )
        with self._session_factory() as session:
            session.add(project)
            session.commit()
        return project

    def get(self, project_id: str) -> ProjectORM | None:
        with self._session_factory() as session:
            return session.get(ProjectORM, project_id)

    def list(self) -> list[ProjectORM]:
        with self._session_factory() as session:
            stmt = select(ProjectORM).order_by(ProjectORM.created_at.asc(), ProjectORM.id.asc())
            return list(session.scalars(stmt).all())

    def update(
        self,
        project_id: str,
        *,
        title: str | None = None,
        topic: str | None = None,
        status: Any | None = None,
        config_json: str | dict[str, Any] | None = _UNSET,
        storyboard_json: str | None = _UNSET,
        output_video_path: str | None = _UNSET,
        cover_image_path: str | None = _UNSET,
    ) -> ProjectORM | None:
        with self._session_factory() as session:
            project = session.get(ProjectORM, project_id)
            if project is None:
                return None
            if title is not None:
                project.title = title
            if topic is not None:
                project.topic = topic
            if status is not None:
                project.status = _enum_value(status)
            if config_json is not _UNSET:
                project.config_json = _as_json_text(config_json) or "{}"
            if storyboard_json is not _UNSET:
                project.storyboard_json = storyboard_json
            if output_video_path is not _UNSET:
                project.output_video_path = output_video_path
            if cover_image_path is not _UNSET:
                project.cover_image_path = cover_image_path
            project.updated_at = utc_now_iso()
            session.commit()
            return project

    def delete(self, project_id: str) -> bool:
        with self._session_factory() as session:
            project = session.get(ProjectORM, project_id)
            if project is None:
                return False
            session.delete(project)
            session.commit()
            return True


class JobRepository:
    """Acceso a la tabla ``jobs`` y a la cola FIFO persistente."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def enqueue(
        self,
        project_id: str,
        job_type: JobType | str,
        *,
        job_id: str | None = None,
        scene_ids: Sequence[SceneId | str] | None = None,
        payload: Mapping[str, Any] | None = None,
        max_oom_retries: int = 1,
    ) -> JobORM:
        now = utc_now_iso()
        scene_ids_json = (
            dump_json([_scene_id_value(scene_id) for scene_id in scene_ids])
            if scene_ids is not None
            else None
        )
        job = JobORM(
            id=job_id or uuid.uuid4().hex,
            project_id=project_id,
            type=_enum_value(job_type),
            status=JobStatus.pending.value,
            phase=JobPhase.queued.value,
            progress=0.0,
            scene_ids_json=scene_ids_json,
            payload_json=dump_json(dict(payload)) if payload is not None else None,
            attempt=1,
            max_oom_retries=int(max_oom_retries),
            oom_retried=0,
            oom_fallback_profile_json=None,
            artifacts_json=None,
            error_json=None,
            created_at=now,
            updated_at=now,
            started_at=None,
            finished_at=None,
        )
        with self._session_factory() as session:
            session.add(job)
            session.commit()
        return job

    def get(self, job_id: str) -> JobORM | None:
        with self._session_factory() as session:
            return session.get(JobORM, job_id)

    def get_payload(self, job_id: str) -> dict[str, Any] | None:
        job = self.get(job_id)
        return job.payload() if job is not None else None

    def list(
        self,
        *,
        project_id: str | None = None,
        status: JobStatus | str | None = None,
        limit: int | None = None,
    ) -> list[JobORM]:
        stmt = select(JobORM)
        if project_id is not None:
            stmt = stmt.where(JobORM.project_id == project_id)
        if status is not None:
            stmt = stmt.where(JobORM.status == _enum_value(status))
        stmt = stmt.order_by(JobORM.created_at.asc(), JobORM.id.asc())
        if limit is not None:
            stmt = stmt.limit(int(limit))
        with self._session_factory() as session:
            return list(session.scalars(stmt).all())

    def has_active_job(self, project_id: str) -> bool:
        with self._session_factory() as session:
            stmt = (
                select(JobORM.id)
                .where(
                    JobORM.project_id == project_id,
                    JobORM.status.in_(_ACTIVE_STATUSES),
                )
                .limit(1)
            )
            return session.execute(stmt).first() is not None

    def claim_next_pending(self) -> JobORM | None:
        """Reclama atómicamente el trabajo ``pending`` más antiguo (FIFO)."""
        with self._session_factory() as session:
            _begin_immediate(session)
            stmt = (
                select(JobORM)
                .where(JobORM.status == JobStatus.pending.value)
                .order_by(JobORM.created_at.asc(), JobORM.id.asc())
                .limit(1)
            )
            job = session.scalars(stmt).first()
            if job is None:
                session.rollback()
                return None
            now = utc_now_iso()
            job.status = JobStatus.running.value
            job.started_at = now
            job.updated_at = now
            session.commit()
            return job

    def recover_interrupted_jobs(self) -> int:
        """Devuelve ``running`` huérfanos a ``pending`` preservando checkpoints."""
        with self._session_factory() as session:
            _begin_immediate(session)
            stmt = select(JobORM).where(JobORM.status == JobStatus.running.value)
            jobs = list(session.scalars(stmt).all())
            now = utc_now_iso()
            for job in jobs:
                job.status = JobStatus.pending.value
                job.attempt = int(job.attempt) + 1
                job.started_at = None
                job.updated_at = now
                # Se preservan phase, progress, artifacts_json y payload_json.
            session.commit()
            return len(jobs)

    def requeue_on_shutdown(self, job_id: str) -> JobORM | None:
        """Devuelve a ``pending`` un trabajo ``running`` interrumpido por apagado."""
        with self._session_factory() as session:
            _begin_immediate(session)
            job = session.get(JobORM, job_id)
            if job is None or job.status != JobStatus.running.value:
                session.rollback()
                return None
            job.status = JobStatus.pending.value
            job.started_at = None
            job.updated_at = utc_now_iso()
            session.commit()
            return job

    def update_checkpoint(
        self,
        job_id: str,
        *,
        phase: JobPhase | str | None = None,
        progress: float | None = None,
        artifacts: JobArtifacts | Mapping[str, Any] | str | None = None,
        storyboard_json: str | None = None,
        project_id: str | None = None,
    ) -> JobORM | None:
        """Persiste el checkpoint del trabajo y opcionalmente el storyboard."""
        with self._session_factory() as session:
            job = session.get(JobORM, job_id)
            if job is None:
                return None
            now = utc_now_iso()
            if phase is not None:
                job.phase = _enum_value(phase)
            if progress is not None:
                job.progress = float(progress)
            if artifacts is not None:
                job.artifacts_json = _as_json_text(artifacts)
            job.updated_at = now
            if storyboard_json is not None:
                target_project_id = project_id or job.project_id
                project = session.get(ProjectORM, target_project_id)
                if project is not None:
                    project.storyboard_json = storyboard_json
                    project.updated_at = now
            session.commit()
            return job

    def mark_done(
        self,
        job_id: str,
        *,
        artifacts: JobArtifacts | Mapping[str, Any] | str | None = None,
        output_video_path: str | None = None,
        project_id: str | None = None,
    ) -> JobORM | None:
        with self._session_factory() as session:
            job = session.get(JobORM, job_id)
            if job is None:
                return None
            now = utc_now_iso()
            job.status = JobStatus.done.value
            job.phase = JobPhase.completed.value
            job.progress = 1.0
            job.finished_at = now
            job.updated_at = now
            if artifacts is not None:
                job.artifacts_json = _as_json_text(artifacts)
            video_path = output_video_path
            if video_path is None and job.artifacts_json:
                parsed = json.loads(job.artifacts_json)
                if isinstance(parsed, dict):
                    video_path = parsed.get("output_video_path")
            if video_path is not None:
                target_project_id = project_id or job.project_id
                project = session.get(ProjectORM, target_project_id)
                if project is not None:
                    project.output_video_path = video_path
                    project.updated_at = now
            session.commit()
            return job

    def mark_failed(
        self,
        job_id: str,
        error: JobError | Mapping[str, Any] | str,
        *,
        oom_retried: bool = False,
        oom_fallback_profile: FallbackProfile | Mapping[str, Any] | str | None = None,
    ) -> JobORM | None:
        with self._session_factory() as session:
            job = session.get(JobORM, job_id)
            if job is None:
                return None
            now = utc_now_iso()
            job.status = JobStatus.failed.value
            job.error_json = _as_json_text(error)
            job.oom_retried = 1 if oom_retried else 0
            job.oom_fallback_profile_json = _as_json_text(oom_fallback_profile)
            job.finished_at = now
            job.updated_at = now
            session.commit()
            return job

    def mark_cancelled(self, job_id: str) -> JobORM | None:
        with self._session_factory() as session:
            _begin_immediate(session)
            job = session.get(JobORM, job_id)
            if job is None or job.status not in _ACTIVE_STATUSES:
                session.rollback()
                return None
            now = utc_now_iso()
            job.status = JobStatus.cancelled.value
            job.finished_at = now
            job.updated_at = now
            session.commit()
            return job

    def retry_job(self, job_id: str) -> JobORM | None:
        """Reencola un trabajo ``failed`` o ``cancelled`` limpiando el error."""
        with self._session_factory() as session:
            _begin_immediate(session)
            job = session.get(JobORM, job_id)
            if job is None or job.status not in (
                JobStatus.failed.value,
                JobStatus.cancelled.value,
            ):
                session.rollback()
                return None
            now = utc_now_iso()
            job.status = JobStatus.pending.value
            job.phase = JobPhase.queued.value
            job.progress = 0.0
            job.attempt = int(job.attempt) + 1
            job.error_json = None
            job.oom_retried = 0
            job.oom_fallback_profile_json = None
            job.started_at = None
            job.finished_at = None
            job.updated_at = now
            session.commit()
            return job


__all__ = ["JobRepository", "ProjectRepository"]

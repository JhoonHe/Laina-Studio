"""Modelos ORM SQLAlchemy 2 para ``projects`` y ``jobs``.

Los modelos ORM convierten sin pérdida hacia/desde los modelos Pydantic v2
generados en ``engine/core/models/`` (``contracts/job.schema.json`` y
``contracts/storyboard.schema.json``). ``payload_json`` es interno y nunca se
expone en el contrato público ``Job``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import REAL, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from engine.core.models.job import (
    FallbackProfile,
    Job,
    JobArtifacts,
    JobError,
    JobPhase,
    JobStatus,
    JobType,
    SceneId,
)
from engine.core.models.storyboard import Storyboard


def utc_now_iso() -> str:
    """Timestamp ISO-8601 en UTC con microsegundos (ordenable lexicográficamente)."""
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def dump_json(value: Any) -> str | None:
    """Serializa un modelo Pydantic, mapping o secuencia a JSON compacto."""
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    elif isinstance(value, (list, tuple)):
        value = [item.root if isinstance(item, SceneId) else item for item in value]
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def parse_json(value: str | None) -> Any:
    if value is None:
        return None
    return json.loads(value)


class Base(DeclarativeBase):
    """Base declarativa de los modelos ORM de Laina Studio."""


class ProjectORM(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="draft")
    config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    storyboard_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    output_video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)

    def config_dict(self) -> dict[str, Any]:
        """Parámetros globales del proyecto persistidos en ``config_json``."""
        parsed = parse_json(self.config_json)
        return parsed if isinstance(parsed, dict) else {}

    def storyboard(self) -> Storyboard | None:
        """Storyboard validado o ``None`` si el proyecto aún no tiene guion."""
        if not self.storyboard_json:
            return None
        return Storyboard.model_validate_json(self.storyboard_json)


class JobORM(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("idx_jobs_status_created", "status", "created_at"),
        Index("idx_jobs_project_status", "project_id", "status"),
    )

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        Text, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
    )
    type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, default=JobStatus.pending.value)
    phase: Mapped[str] = mapped_column(Text, nullable=False, default=JobPhase.queued.value)
    progress: Mapped[float] = mapped_column(REAL, nullable=False, default=0.0)
    scene_ids_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_oom_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    oom_retried: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    oom_fallback_profile_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    artifacts_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[str | None] = mapped_column(Text, nullable=True)

    def payload(self) -> dict[str, Any] | None:
        """Parámetros internos de encolado (nunca expuestos en ``Job``)."""
        parsed = parse_json(self.payload_json)
        return parsed if isinstance(parsed, dict) else None

    def to_pydantic(self) -> Job:
        """Convierte la fila ORM al modelo Pydantic del contrato público."""
        scene_ids: list[SceneId] | None = None
        if self.scene_ids_json is not None:
            raw_ids = json.loads(self.scene_ids_json)
            scene_ids = [SceneId(root=str(scene_id)) for scene_id in raw_ids]

        fallback_profile = (
            FallbackProfile.model_validate_json(self.oom_fallback_profile_json)
            if self.oom_fallback_profile_json
            else None
        )
        artifacts = (
            JobArtifacts.model_validate_json(self.artifacts_json)
            if self.artifacts_json
            else None
        )
        error = JobError.model_validate_json(self.error_json) if self.error_json else None

        return Job(
            schema_version="1.0.0",
            id=self.id,
            project_id=self.project_id,
            type=JobType(self.type),
            status=JobStatus(self.status),
            phase=JobPhase(self.phase),
            progress=float(self.progress),
            scene_ids=scene_ids,
            attempt=int(self.attempt),
            max_oom_retries=int(self.max_oom_retries),
            oom_retried=bool(self.oom_retried),
            oom_fallback_profile=fallback_profile,
            artifacts=artifacts,
            error=error,
            created_at=self.created_at,
            updated_at=self.updated_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
        )

    @classmethod
    def from_pydantic(cls, job: Job, *, payload: dict[str, Any] | None = None) -> JobORM:
        """Construye una fila ORM a partir del modelo Pydantic ``Job``."""
        scene_ids_json = (
            dump_json([scene_id.root for scene_id in job.scene_ids])
            if job.scene_ids is not None
            else None
        )
        return cls(
            id=job.id,
            project_id=job.project_id,
            type=job.type.value,
            status=job.status.value,
            phase=job.phase.value,
            progress=float(job.progress),
            scene_ids_json=scene_ids_json,
            payload_json=dump_json(payload) if payload is not None else None,
            attempt=job.attempt,
            max_oom_retries=job.max_oom_retries,
            oom_retried=1 if job.oom_retried else 0,
            oom_fallback_profile_json=dump_json(job.oom_fallback_profile),
            artifacts_json=dump_json(job.artifacts),
            error_json=dump_json(job.error),
            created_at=job.created_at.isoformat(timespec="microseconds"),
            updated_at=job.updated_at.isoformat(timespec="microseconds"),
            started_at=(
                job.started_at.isoformat(timespec="microseconds")
                if job.started_at is not None
                else None
            ),
            finished_at=(
                job.finished_at.isoformat(timespec="microseconds")
                if job.finished_at is not None
                else None
            ),
        )


__all__ = [
    "Base",
    "JobORM",
    "ProjectORM",
    "dump_json",
    "parse_json",
    "utc_now_iso",
]

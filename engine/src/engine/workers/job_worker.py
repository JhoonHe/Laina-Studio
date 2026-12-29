"""Worker persistente en segundo plano con recuperación tras reinicio.

``JobWorker`` consume la cola SQLite de forma **estrictamente secuencial**
(``max_workers = 1``) para que nunca se solapen dos cargas pesadas de GPU en la
RTX 3060 Ti (8 GB VRAM). Responsabilidades:

- **Activación:** un ``asyncio.Event`` disparado por ``wake()`` al encolar o
  reintentar un trabajo, más polling de respaldo cada ``poll_interval_sec``.
- **Recuperación:** ``start()`` invoca ``recover_interrupted_jobs()`` y despierta
  para retomar los trabajos interrumpidos o pendientes, reutilizando los
  checkpoints (storyboard, WAVs por ``contentHash`` y captions).
- **Cancelación vs apagado:** distingue ``_shutting_down`` de ``_cancelled_job_ids``.
  Ante una cancelación explícita marca ``cancelled`` y emite ``job.cancelled``;
  ante un apagado ordenado ejecuta ``requeue_on_shutdown()`` devolviendo el
  trabajo a ``pending`` para reanudarlo desde el último checkpoint.
- **Visibilidad de GPU:** expone ``gpu_busy`` (``True`` solo en ``transcribe`` y
  ``render``), leído por ``GET /health``.
- **Eventos:** republica los eventos del ``Pipeline`` en el ``EventBus`` con
  ``seq`` global y contexto ``job_id``/``project_id``.
"""

from __future__ import annotations

import asyncio
import json
from contextlib import suppress
from pathlib import Path
from typing import Any

from engine.api.events import EventBus
from engine.config import Settings
from engine.core.errors import JobCancelledError, LainaError
from engine.core.models.event import Event, EventPhase, EventType
from engine.core.models.job import (
    JobArtifacts,
    JobError,
    JobPhase,
    JobType,
)
from engine.core.models.storyboard import Storyboard
from engine.core.pipeline import PipelineError
from engine.db.models import JobORM
from engine.db.repositories import JobRepository, ProjectRepository

_RENDER_JOB_TYPES = (JobType.full_pipeline, JobType.render, JobType.scene_regenerate)
_REGENERATE_STEPS = ("tts", "transcribe", "render")


class JobWorker:
    """Consumidor único y secuencial de la cola persistente de trabajos."""

    def __init__(
        self,
        *,
        job_repo: JobRepository,
        project_repo: ProjectRepository,
        bus: EventBus,
        provider_factory: Any,
        settings: Settings | None = None,
        data_dir: Path | str | None = None,
        poll_interval_sec: float = 2.0,
        grace_timeout_sec: float = 5.0,
    ) -> None:
        self._job_repo = job_repo
        self._project_repo = project_repo
        self._bus = bus
        self._provider_factory = provider_factory

        cfg = settings if settings is not None else Settings()
        resolved_data_dir = data_dir if data_dir is not None else cfg.laina_data_dir
        self._data_dir = Path(resolved_data_dir)

        self._poll_interval_sec = float(poll_interval_sec)
        self._grace_timeout_sec = float(grace_timeout_sec)

        self._wake_event = asyncio.Event()
        self._shutting_down = False
        self._cancelled_job_ids: set[str] = set()
        self._current_job_id: str | None = None
        self._task: asyncio.Task[None] | None = None

        # Visible para ``GET /health`` (leído sin bloqueo, misma hebra del loop).
        self.gpu_busy = False

    # -- API pública ----------------------------------------------------

    def wake(self) -> None:
        """Despierta el bucle para reclamar trabajo pendiente de inmediato."""
        self._wake_event.set()

    def request_cancel(self, job_id: str) -> None:
        """Señala cancelación cooperativa de un trabajo en curso."""
        self._cancelled_job_ids.add(job_id)
        self._wake_event.set()

    async def start(self) -> None:
        """Recupera trabajos huérfanos y arranca el bucle de consumo."""
        await asyncio.to_thread(self._job_repo.recover_interrupted_jobs)
        self._wake_event.set()
        self._task = asyncio.create_task(self._run_loop(), name="job-worker-loop")

    async def stop(self, grace_timeout_sec: float | None = None) -> None:
        """Detiene el worker de forma ordenada, devolviendo a ``pending`` el
        trabajo en curso (cooperativamente) antes de cerrar."""
        self._shutting_down = True
        self._wake_event.set()
        if self._task is None or self._task.done():
            return
        timeout = (
            self._grace_timeout_sec
            if grace_timeout_sec is None
            else float(grace_timeout_sec)
        )
        try:
            await asyncio.wait_for(self._task, timeout=timeout)
        except (asyncio.TimeoutError, TimeoutError):
            # No se pudo interrumpir cooperativamente: se cancela la corrutina;
            # el trabajo queda ``running`` y lo recupera ``recover_interrupted_jobs``.
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        except asyncio.CancelledError:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    # -- Bucle de consumo -----------------------------------------------

    async def _run_loop(self) -> None:
        while not self._shutting_down:
            job = await asyncio.to_thread(self._job_repo.claim_next_pending)
            if job is None:
                self._wake_event.clear()
                try:
                    await asyncio.wait_for(
                        self._wake_event.wait(), timeout=self._poll_interval_sec
                    )
                except (asyncio.TimeoutError, TimeoutError):
                    pass
                continue

            self._current_job_id = job.id
            try:
                await self._run_job(job)
            finally:
                self._current_job_id = None
                self.gpu_busy = False
                self._cancelled_job_ids.discard(job.id)

    # -- Ejecución de un trabajo ----------------------------------------

    async def _run_job(self, job: JobORM) -> None:
        job_id = job.id
        project_id = job.project_id
        project = self._project_repo.get(project_id)
        if project is None:
            self._job_repo.mark_failed(
                job_id,
                JobError(
                    code="INTERNAL_ERROR",
                    message="Proyecto no encontrado.",
                    phase=JobPhase.queued,
                    retriable=False,
                ),
            )
            return

        job_type = JobType(job.type)
        storyboard = project.storyboard()
        topic = project.topic
        payload = job.payload() or {}
        scene_ids = self._parse_scene_ids(job)
        phases, force_scene_steps = self._resolve_phases(job_type, storyboard, payload)

        workspace = self._workspace_for(project_id)
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "audio").mkdir(parents=True, exist_ok=True)
        (workspace / "output").mkdir(parents=True, exist_ok=True)
        output_path = workspace / "output" / "video.mp4"
        renders = job_type in _RENDER_JOB_TYPES

        def cancel_check() -> bool:
            return self._shutting_down or job_id in self._cancelled_job_ids

        def on_event(event: Event) -> None:
            self._handle_pipeline_event(event, job_id, project_id)

        def on_checkpoint(
            storyboard: Storyboard, phase: JobPhase, progress: float
        ) -> None:
            self._checkpoint_job(
                job_id, project_id, job_type, storyboard, phase, progress
            )

        pipeline = self._provider_factory.build_pipeline(
            workspace=workspace,
            storyboard=storyboard,
            on_event=on_event,
            cancel_check=cancel_check,
            on_checkpoint=on_checkpoint,
            job_id=job_id,
            project_id=project_id,
        )

        try:
            result = await pipeline.run_phases(
                phases,
                topic=topic,
                storyboard=storyboard,
                scene_ids=scene_ids,
                output_path=output_path,
                force_scene_steps=force_scene_steps,
            )
            video_path = (
                self._validated_relative_video_path(result.output_video_path, workspace)
                if JobPhase.render in phases
                else None
            )
        except JobCancelledError:
            if self._shutting_down:
                # Apagado ordenado: devolver a pending conservando checkpoints.
                self._job_repo.requeue_on_shutdown(job_id)
            else:
                self._job_repo.mark_cancelled(job_id)
                self._bus.emit(
                    EventType.job_cancelled,
                    "Trabajo cancelado.",
                    job_id=job_id,
                    project_id=project_id,
                    phase=job.phase,
                )
                self._project_repo.update(
                    project_id,
                    status=("ready" if storyboard is not None else "draft"),
                )
            return
        except LainaError as exc:
            error = JobError(
                code=exc.code,
                message=exc.message,
                phase=self._error_phase(pipeline, job),
                retriable=True,
                details=exc.details,
            )
            self._job_repo.mark_failed(
                job_id,
                error,
                oom_retried=pipeline.oom_retried,
                oom_fallback_profile=pipeline.oom_fallback_profile,
            )
            self._project_repo.update(project_id, status="failed")
            return

        artifacts = self._build_artifacts(result.storyboard, video_path)
        self._job_repo.mark_done(
            job_id, artifacts=artifacts, output_video_path=video_path
        )
        self._set_project_status_after_done(job_type, project_id)

    # -- Helpers --------------------------------------------------------

    def _handle_pipeline_event(
        self, event: Event, job_id: str, project_id: str
    ) -> None:
        if event.type is EventType.job_phase_changed:
            self.gpu_busy = event.phase in (EventPhase.transcribe, EventPhase.render)
        elif event.type in (EventType.job_completed, EventType.job_failed):
            self.gpu_busy = False
        self._bus.publish_from_pipeline(event, job_id=job_id, project_id=project_id)

    def _checkpoint_job(
        self,
        job_id: str,
        project_id: str,
        job_type: JobType,
        storyboard: Storyboard,
        phase: JobPhase,
        progress: float,
    ) -> None:
        artifacts = self._build_artifacts(storyboard)
        self._job_repo.update_checkpoint(
            job_id,
            phase=phase,
            progress=progress,
            artifacts=artifacts,
            storyboard_json=storyboard.model_dump_json(),
            project_id=project_id,
        )
        if phase is JobPhase.render and job_type in _RENDER_JOB_TYPES:
            self._project_repo.update(project_id, status="rendering")

    def _error_phase(self, pipeline: Any, job: JobORM) -> JobPhase:
        phase = pipeline.current_phase
        if phase is not None:
            return phase
        return JobPhase(job.phase)

    def _set_project_status_after_done(
        self, job_type: JobType, project_id: str
    ) -> None:
        if job_type in _RENDER_JOB_TYPES:
            self._project_repo.update(project_id, status="done")
        else:
            self._project_repo.update(project_id, status="ready")

    def _build_artifacts(
        self, storyboard: Storyboard, output_video_path: str | None = None
    ) -> JobArtifacts:
        audio_paths = [
            scene.audio.path for scene in storyboard.scenes if scene.audio is not None
        ]
        return JobArtifacts(
            storyboard_path="storyboard.json",
            audio_paths=audio_paths,
            captions_path=None,
            output_video_path=output_video_path,
        )

    def _relative_video_path(self, output_video_path: str, workspace: Path) -> str | None:
        if not output_video_path:
            return None
        try:
            return (
                Path(output_video_path)
                .resolve()
                .relative_to(workspace.resolve())
                .as_posix()
            )
        except ValueError:
            return str(output_video_path)

    def _validated_relative_video_path(self, output_video_path: str, workspace: Path) -> str:
        """Valida que el render haya producido un ``.mp4`` útil antes de publicarlo.

        Exige una ruta no vacía con extensión ``.mp4``, que exista como archivo,
        que no esté vacío (0 bytes) y que quede dentro de ``<workspace>/output/``.
        Devuelve la ruta relativa al workspace (la misma forma que se persiste en
        ``Project.output_video_path``).
        """
        if not output_video_path:
            raise PipelineError(
                "El render no produjo ningún archivo de video.",
                code="RENDER_NO_OUTPUT",
            )
        path = Path(output_video_path)
        if path.suffix.lower() != ".mp4":
            raise PipelineError(
                "El render no produjo un archivo MP4 válido.",
                code="RENDER_INVALID_OUTPUT",
            )
        try:
            resolved = path.resolve()
            resolved_workspace = workspace.resolve()
            resolved_output = (workspace / "output").resolve()
        except OSError:
            raise PipelineError(
                "No se pudo resolver la ruta del video renderizado.",
                code="RENDER_NO_OUTPUT",
            )
        if resolved == resolved_workspace or resolved_workspace not in resolved.parents:
            raise PipelineError(
                "El video renderizado queda fuera del workspace del proyecto.",
                code="RENDER_INVALID_OUTPUT",
            )
        if resolved_output not in resolved.parents:
            raise PipelineError(
                "El video renderizado queda fuera del directorio de salida.",
                code="RENDER_INVALID_OUTPUT",
            )
        if not resolved.is_file():
            raise PipelineError(
                "El archivo de video renderizado no existe.",
                code="RENDER_NO_OUTPUT",
            )
        try:
            if resolved.stat().st_size == 0:
                raise PipelineError(
                    "El archivo de video renderizado está vacío (0 bytes).",
                    code="RENDER_EMPTY_OUTPUT",
                )
        except OSError as exc:
            raise PipelineError(
                f"No se pudo leer el video renderizado: {exc}",
                code="RENDER_NO_OUTPUT",
            )
        return self._relative_video_path(output_video_path, workspace) or output_video_path

    def _workspace_for(self, project_id: str) -> Path:
        return self._data_dir / "projects" / project_id

    @staticmethod
    def _parse_scene_ids(job: JobORM) -> list[str] | None:
        if not job.scene_ids_json:
            return None
        try:
            parsed = json.loads(job.scene_ids_json)
        except (json.JSONDecodeError, TypeError):
            return None
        return [str(item) for item in parsed] if isinstance(parsed, list) else None

    @staticmethod
    def _resolve_phases(
        job_type: JobType,
        storyboard: Storyboard | None,
        payload: dict[str, Any],
    ) -> tuple[list[JobPhase], list[str] | None]:
        """Mapea ``JobType`` a las fases del ``Pipeline`` (ver phase-2 §6.3)."""
        if job_type is JobType.full_pipeline:
            phases = [JobPhase.tts, JobPhase.transcribe, JobPhase.render]
            if storyboard is None:
                phases.insert(0, JobPhase.script)
            return phases, None
        if job_type is JobType.script:
            return [JobPhase.script], None
        if job_type is JobType.tts:
            return [JobPhase.tts], None
        if job_type is JobType.transcribe:
            return [JobPhase.transcribe], None
        if job_type is JobType.render:
            return [JobPhase.render], None
        if job_type is JobType.scene_regenerate:
            steps = list(payload.get("steps") or _REGENERATE_STEPS)
            phases = [
                JobPhase(step) for step in steps if step in _REGENERATE_STEPS
            ]
            return phases, steps
        raise PipelineError(
            f"Tipo de trabajo no soportado: {job_type}.",
            code="PIPELINE_INVALID_INPUT",
        )


__all__ = ["JobWorker"]

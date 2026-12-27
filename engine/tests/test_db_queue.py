"""Pruebas de la capa de persistencia SQLite (WAL), SQLAlchemy 2 y Alembic.

Cubren las migraciones programáticas, los PRAGMAs de SQLite, la conversión
sin pérdida entre los modelos ORM y los modelos Pydantic generados y las
operaciones atómicas de la cola de trabajos.
"""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect, text

from engine.config import Settings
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
from engine.db import (
    Base,
    JobORM,
    JobRepository,
    ProjectRepository,
    checkpoint_wal,
    create_db_engine,
    create_session_factory,
    get_db_url,
    run_migrations,
)
from engine.db.models import utc_now_iso
from engine.db.session import MEMORY_DB_URL, sqlite_url_for_path
from engine.providers.script_mock import MockScriptProvider


# -- utilidades y fixtures ----------------------------------------------


def make_storyboard() -> Storyboard:
    return asyncio.run(MockScriptProvider().generate(topic="Cómo ahorrar energía en casa"))


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    url = get_db_url(tmp_path)
    run_migrations(url)
    return url


@pytest.fixture()
def engine(db_url: str):
    db_engine = create_db_engine(db_url)
    try:
        yield db_engine
    finally:
        checkpoint_wal(db_engine)
        db_engine.dispose()


@pytest.fixture()
def session_factory(engine):
    return create_session_factory(engine)


@pytest.fixture()
def projects(session_factory) -> ProjectRepository:
    return ProjectRepository(session_factory)


@pytest.fixture()
def jobs(session_factory) -> JobRepository:
    return JobRepository(session_factory)


@pytest.fixture()
def project(projects: ProjectRepository):
    return projects.create(
        project_id="proj-1",
        title="Ahorro de energía",
        topic="Cómo ahorrar energía en casa",
        config_json={
            "stylePack": "editorial",
            "targetDurationSec": 45,
            "fps": 30,
            "voice": {"provider": "kokoro", "voiceId": "em_santa", "speed": 1.0},
        },
    )


# -- configuración ------------------------------------------------------


def test_config_accepts_ephemeral_port_zero() -> None:
    settings = Settings(laina_engine_port=0)
    assert settings.laina_engine_port == 0
    assert Settings(laina_engine_port=8765).laina_engine_port == 8765
    with pytest.raises(ValidationError):
        Settings(laina_engine_port=65536)


def test_db_url_lives_under_data_dir(tmp_path: Path) -> None:
    url = get_db_url(tmp_path)
    assert url == sqlite_url_for_path(tmp_path / "laina.sqlite3")
    assert url.startswith("sqlite:///")
    assert url.endswith("/laina.sqlite3")


# -- migraciones y PRAGMAs ----------------------------------------------


def test_migrations_apply_from_scratch_without_cwd_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "workspace"
    data_dir.mkdir()
    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    url = get_db_url(data_dir)
    run_migrations(url)
    # Es idempotente: una segunda ejecución no falla.
    run_migrations(url)

    db_engine = create_db_engine(url)
    try:
        inspector = inspect(db_engine)
        tables = set(inspector.get_table_names())
        assert {"projects", "jobs", "alembic_version"} <= tables
        project_columns = {col["name"] for col in inspector.get_columns("projects")}
        assert project_columns == {
            "id",
            "title",
            "topic",
            "status",
            "config_json",
            "storyboard_json",
            "output_video_path",
            "created_at",
            "updated_at",
        }
        job_columns = {col["name"] for col in inspector.get_columns("jobs")}
        assert job_columns == {
            "id",
            "project_id",
            "type",
            "status",
            "phase",
            "progress",
            "scene_ids_json",
            "payload_json",
            "attempt",
            "max_oom_retries",
            "oom_retried",
            "oom_fallback_profile_json",
            "artifacts_json",
            "error_json",
            "created_at",
            "updated_at",
            "started_at",
            "finished_at",
        }
        index_names = {idx["name"] for idx in inspector.get_indexes("jobs")}
        assert {"idx_jobs_status_created", "idx_jobs_project_status"} <= index_names
        with db_engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0001_initial_schema"
    finally:
        db_engine.dispose()


def test_sqlite_pragmas_enabled_on_every_connection(engine) -> None:
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 1  # NORMAL
        assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one() == 5000


def test_checkpoint_wal_and_dispose_release_windows_handles(
    tmp_path: Path, projects: ProjectRepository
) -> None:
    url = get_db_url(tmp_path)
    run_migrations(url)
    db_engine = create_db_engine(url)
    factory = create_session_factory(db_engine)
    repo = ProjectRepository(factory)
    repo.create(project_id="p-1", title="Titulo", topic="Tema largo")

    checkpoint_wal(db_engine)
    db_engine.dispose()

    # En Windows, sin dispose() los handles -wal/-shm impiden borrar el archivo.
    db_file = tmp_path / "laina.sqlite3"
    assert db_file.exists()
    wal_file = tmp_path / "laina.sqlite3-wal"
    if wal_file.exists():
        wal_file.unlink()
    db_file.unlink()
    assert not db_file.exists()


def test_in_memory_sqlite_supported() -> None:
    mem_engine = create_db_engine(MEMORY_DB_URL)
    try:
        Base.metadata.create_all(mem_engine)
        factory = create_session_factory(mem_engine)
        projects = ProjectRepository(factory)
        jobs = JobRepository(factory)
        projects.create(project_id="mem-1", title="Memoria", topic="Tema en memoria")
        job = jobs.enqueue("mem-1", JobType.script)
        assert jobs.get(job.id) is not None
        # En memoria checkpoint_wal es un no-op seguro.
        checkpoint_wal(mem_engine)
    finally:
        mem_engine.dispose()


# -- ProjectRepository --------------------------------------------------


def test_project_crud_and_config_json(projects: ProjectRepository, project) -> None:
    assert project.id == "proj-1"
    assert project.status == "draft"
    assert project.config_dict()["stylePack"] == "editorial"
    assert project.storyboard() is None

    fetched = projects.get("proj-1")
    assert fetched is not None
    assert fetched.title == "Ahorro de energía"

    updated = projects.update(
        "proj-1",
        title="Nuevo título",
        status="ready",
        config_json={"stylePack": "neobrutalism", "fps": 60},
    )
    assert updated is not None
    assert updated.title == "Nuevo título"
    assert updated.status == "ready"
    assert updated.config_dict() == {"stylePack": "neobrutalism", "fps": 60}

    listed = projects.list()
    assert [p.id for p in listed] == ["proj-1"]

    assert projects.update("missing", title="x") is None
    assert projects.get("missing") is None
    assert projects.delete("proj-1") is True
    assert projects.delete("proj-1") is False
    assert projects.list() == []


def test_project_storyboard_roundtrip(projects: ProjectRepository, project) -> None:
    storyboard = make_storyboard()
    updated = projects.update("proj-1", storyboard_json=storyboard.model_dump_json())
    assert updated is not None
    restored = projects.get("proj-1").storyboard()  # type: ignore[union-attr]
    assert restored is not None
    assert restored.model_dump(mode="json") == storyboard.model_dump(mode="json")


# -- JobRepository: encolado y conversión -------------------------------


def test_enqueue_and_pydantic_conversion_without_payload_leak(
    jobs: JobRepository, project
) -> None:
    job = jobs.enqueue(
        "proj-1",
        JobType.scene_regenerate,
        job_id="job-1",
        scene_ids=[SceneId(root="escena-01"), "escena-02"],
        payload={"steps": ["tts", "transcribe"], "instructions": "tono cercano"},
        max_oom_retries=1,
    )
    assert job.id == "job-1"
    assert job.status == "pending"
    assert job.phase == "queued"
    assert job.progress == 0.0
    assert job.attempt == 1
    assert job.oom_retried == 0
    assert job.started_at is None
    assert job.finished_at is None

    schema = job.to_pydantic()
    assert isinstance(schema, Job)
    dumped = schema.model_dump(mode="json")
    assert "payload_json" not in dumped
    assert "payload" not in dumped
    assert dumped["schema_version"] == "1.0.0"
    assert dumped["scene_ids"] == ["escena-01", "escena-02"]
    assert schema.scene_ids == [SceneId(root="escena-01"), SceneId(root="escena-02")]
    assert schema.type is JobType.scene_regenerate
    assert schema.status is JobStatus.pending
    assert dumped["oom_retried"] is False
    # El modelo Pydantic rechaza campos extra (additionalProperties: false).
    with pytest.raises(ValidationError):
        Job.model_validate({**dumped, "payload_json": "{}"})

    # payload_json es interno, sobrevive y se consulta aparte.
    assert jobs.get_payload("job-1") == {
        "steps": ["tts", "transcribe"],
        "instructions": "tono cercano",
    }
    assert jobs.get("job-1").payload_json is not None
    assert jobs.get("missing") is None
    assert jobs.get_payload("missing") is None


def test_has_active_job_and_listing_filters(jobs: JobRepository, project, session_factory) -> None:
    assert jobs.has_active_job("proj-1") is False

    first = jobs.enqueue("proj-1", JobType.script, job_id="job-a")
    assert jobs.has_active_job("proj-1") is True

    other_project = ProjectRepository(session_factory).create(
        project_id="proj-2", title="Otro", topic="Otro tema distinto"
    )
    assert other_project.id == "proj-2"
    assert jobs.has_active_job("proj-2") is False

    jobs.mark_done(first.id)
    assert jobs.has_active_job("proj-1") is False

    second = jobs.enqueue("proj-1", JobType.render, job_id="job-b")
    jobs.mark_cancelled(second.id)
    jobs.enqueue("proj-2", JobType.tts, job_id="job-c")

    all_jobs = jobs.list()
    assert {j.id for j in all_jobs} == {"job-a", "job-b", "job-c"}
    assert [j.id for j in jobs.list(project_id="proj-2")] == ["job-c"]
    assert {j.id for j in jobs.list(status=JobStatus.cancelled)} == {"job-b"}
    assert [j.id for j in jobs.list(status="done")] == ["job-a"]


def test_delete_project_cascades_jobs(projects: ProjectRepository, jobs: JobRepository, project) -> None:
    job = jobs.enqueue("proj-1", JobType.full_pipeline, job_id="job-cascade")
    assert jobs.get(job.id) is not None
    assert projects.delete("proj-1") is True
    assert jobs.get("job-cascade") is None


# -- claim, recuperación y apagado --------------------------------------


def test_claim_next_pending_is_fifo_and_sets_running(jobs: JobRepository, project, session_factory) -> None:
    assert jobs.claim_next_pending() is None

    jobs.enqueue("proj-1", JobType.script, job_id="job-old")
    jobs.enqueue("proj-1", JobType.tts, job_id="job-new")
    with session_factory() as session:
        session.execute(
            text("UPDATE jobs SET created_at = :ts WHERE id = :id"),
            {"ts": "2026-01-01T00:00:01.000000+00:00", "id": "job-old"},
        )
        session.execute(
            text("UPDATE jobs SET created_at = :ts WHERE id = :id"),
            {"ts": "2026-01-01T00:00:02.000000+00:00", "id": "job-new"},
        )
        session.commit()

    claimed = jobs.claim_next_pending()
    assert claimed is not None
    assert claimed.id == "job-old"
    assert claimed.status == "running"
    assert claimed.started_at is not None
    assert claimed.finished_at is None
    claimed_schema = claimed.to_pydantic()
    assert claimed_schema.status is JobStatus.running
    assert claimed_schema.started_at is not None

    second = jobs.claim_next_pending()
    assert second is not None and second.id == "job-new"
    assert jobs.claim_next_pending() is None


def test_claim_next_pending_is_atomic_under_concurrency(db_url: str, project) -> None:
    setup_engine = create_db_engine(db_url)
    setup_factory = create_session_factory(setup_engine)
    setup_repo = JobRepository(setup_factory)
    job_ids = [f"job-{index}" for index in range(8)]
    for job_id in job_ids:
        setup_repo.enqueue("proj-1", JobType.tts, job_id=job_id)
    setup_engine.dispose()

    claimed_ids: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()
    barrier = threading.Barrier(4)

    def worker() -> None:
        local_engine = create_db_engine(db_url)
        try:
            repo = JobRepository(create_session_factory(local_engine))
            barrier.wait(timeout=5)
            while True:
                job = repo.claim_next_pending()
                if job is None:
                    break
                with lock:
                    claimed_ids.append(job.id)
        except BaseException as exc:  # pragma: no cover - diagnóstico
            with lock:
                errors.append(exc)
        finally:
            local_engine.dispose()

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not errors
    assert sorted(claimed_ids) == sorted(job_ids)
    assert len(claimed_ids) == len(set(claimed_ids)) == len(job_ids)


def test_recover_interrupted_jobs_preserves_checkpoints(jobs: JobRepository, project, projects) -> None:
    storyboard = make_storyboard()
    interrupted = jobs.enqueue(
        "proj-1",
        JobType.full_pipeline,
        job_id="job-running",
        payload={"steps": ["tts"]},
    )
    jobs.enqueue("proj-1", JobType.script, job_id="job-pending")
    finished = jobs.enqueue("proj-1", JobType.render, job_id="job-done")
    jobs.mark_done(finished.id)

    claimed = jobs.claim_next_pending()  # FIFO: job-running (mismo created_at, orden por id)
    assert claimed is not None
    running_id = claimed.id
    artifacts = JobArtifacts(storyboard_path="storyboard.json", audio_paths=["audio/escena-01.wav"])
    jobs.update_checkpoint(
        running_id,
        phase=JobPhase.tts,
        progress=0.5,
        artifacts=artifacts,
        storyboard_json=storyboard.model_dump_json(),
    )

    recovered = jobs.recover_interrupted_jobs()
    assert recovered == 1

    row = jobs.get(running_id)
    assert row is not None
    assert row.status == "pending"
    assert row.attempt == 2
    assert row.started_at is None
    assert row.phase == "tts"
    assert row.progress == pytest.approx(0.5)
    assert row.artifacts_json is not None
    assert row.payload_json is not None
    assert running_id == "job-running"
    assert row.payload() == {"steps": ["tts"]}
    assert jobs.get("job-pending").attempt == 1  # type: ignore[union-attr]
    assert jobs.get("job-done").status == "done"  # type: ignore[union-attr]

    schema = row.to_pydantic()
    assert schema.artifacts == artifacts
    assert schema.phase is JobPhase.tts
    # El storyboard quedó persistido en el proyecto durante el checkpoint.
    persisted_storyboard = projects.get("proj-1").storyboard()  # type: ignore[union-attr]
    assert persisted_storyboard is not None
    assert persisted_storyboard.model_dump(mode="json") == storyboard.model_dump(mode="json")

    # Una segunda recuperación no encuentra nada running.
    assert jobs.recover_interrupted_jobs() == 0


def test_requeue_on_shutdown_preserves_progress(jobs: JobRepository, project) -> None:
    job = jobs.enqueue("proj-1", JobType.transcribe, job_id="job-shutdown")
    jobs.claim_next_pending()
    artifacts = JobArtifacts(audio_paths=["audio/a.wav"])
    jobs.update_checkpoint(
        "job-shutdown", phase=JobPhase.transcribe, progress=0.75, artifacts=artifacts
    )

    requeued = jobs.requeue_on_shutdown("job-shutdown")
    assert requeued is not None
    assert requeued.status == "pending"
    assert requeued.phase == "transcribe"
    assert requeued.progress == pytest.approx(0.75)
    assert requeued.artifacts_json is not None
    assert requeued.started_at is None
    assert requeued.attempt == 1
    assert requeued.finished_at is None

    # No es running: no cambia nada.
    assert jobs.requeue_on_shutdown("job-shutdown") is None
    assert jobs.requeue_on_shutdown("missing") is None


# -- checkpoints, cierre y errores --------------------------------------


def test_update_checkpoint_updates_job_and_project_storyboard(
    jobs: JobRepository, projects: ProjectRepository, project
) -> None:
    job = jobs.enqueue("proj-1", JobType.script, job_id="job-checkpoint")
    storyboard = make_storyboard()
    artifacts = JobArtifacts(
        storyboard_path="storyboard.json",
        audio_paths=[],
        captions_path=None,
        output_video_path=None,
    )
    updated = jobs.update_checkpoint(
        job.id,
        phase=JobPhase.script,
        progress=0.33,
        artifacts=artifacts,
        storyboard_json=storyboard.model_dump_json(),
    )
    assert updated is not None
    assert updated.phase == "script"
    assert updated.progress == pytest.approx(0.33)
    assert updated.updated_at >= job.updated_at
    assert updated.to_pydantic().artifacts == artifacts

    stored_project = projects.get("proj-1")
    assert stored_project is not None
    assert stored_project.storyboard() is not None
    assert stored_project.storyboard().model_dump(mode="json") == storyboard.model_dump(mode="json")  # type: ignore[union-attr]
    assert jobs.update_checkpoint("missing", progress=0.1) is None


def test_mark_done_updates_job_and_project_output(jobs: JobRepository, projects: ProjectRepository, project) -> None:
    job = jobs.enqueue("proj-1", JobType.render, job_id="job-done")
    artifacts = JobArtifacts(
        storyboard_path="storyboard.json",
        audio_paths=["audio/a.wav"],
        captions_path="captions.json",
        output_video_path="output/video.mp4",
    )
    done = jobs.mark_done(job.id, artifacts=artifacts, output_video_path="output/video.mp4")
    assert done is not None
    assert done.status == "done"
    assert done.phase == "completed"
    assert done.progress == 1.0
    assert done.finished_at is not None
    assert done.to_pydantic().artifacts == artifacts
    assert done.to_pydantic().status is JobStatus.done
    assert done.to_pydantic().phase is JobPhase.completed

    stored_project = projects.get("proj-1")
    assert stored_project is not None
    assert stored_project.output_video_path == "output/video.mp4"
    assert jobs.mark_done("missing") is None


def test_mark_failed_persists_error_and_oom_fallback(jobs: JobRepository, project) -> None:
    job = jobs.enqueue("proj-1", JobType.transcribe, job_id="job-failed")
    error = JobError(
        code="OOM_ERROR",
        message="Memoria CUDA agotada durante la transcripción.",
        phase=JobPhase.transcribe,
        retriable=True,
        details="CUDA out of memory",
    )
    profile = FallbackProfile(
        phase=JobPhase.transcribe,
        reason="CUDA OOM: perfil ligero",
        whisper_model="small",
        whisper_compute_type="int8",
        whisper_device="cpu",
        render_hardware_acceleration="disable",
        render_concurrency=1,
    )
    failed = jobs.mark_failed(
        job.id, error, oom_retried=True, oom_fallback_profile=profile
    )
    assert failed is not None
    assert failed.status == "failed"
    assert failed.finished_at is not None
    schema = failed.to_pydantic()
    assert schema.status is JobStatus.failed
    assert schema.error == error
    assert schema.oom_retried is True
    assert schema.oom_fallback_profile == profile
    assert jobs.mark_failed("missing", error) is None


def test_mark_cancelled_only_from_active_states(jobs: JobRepository, project) -> None:
    pending_job = jobs.enqueue("proj-1", JobType.script, job_id="job-pending")
    cancelled = jobs.mark_cancelled(pending_job.id)
    assert cancelled is not None
    assert cancelled.status == "cancelled"
    assert cancelled.finished_at is not None
    schema = cancelled.to_pydantic()
    assert schema.status is JobStatus.cancelled
    assert schema.finished_at is not None

    # Un trabajo terminal no se puede cancelar.
    assert jobs.mark_cancelled(pending_job.id) is None
    assert jobs.get(pending_job.id).status == "cancelled"  # type: ignore[union-attr]

    running_job = jobs.enqueue("proj-1", JobType.tts, job_id="job-running")
    jobs.claim_next_pending()
    assert jobs.mark_cancelled(running_job.id) is not None
    assert jobs.mark_cancelled("missing") is None


def test_retry_job_resets_error_and_increments_attempt(jobs: JobRepository, project) -> None:
    job = jobs.enqueue(
        "proj-1",
        JobType.render,
        job_id="job-retry",
        payload={"steps": ["render"]},
    )
    assert jobs.retry_job(job.id) is None  # pending no es reintentable

    claimed = jobs.claim_next_pending()
    assert claimed is not None and claimed.id == job.id
    artifacts = JobArtifacts(output_video_path="output/video.mp4")
    jobs.update_checkpoint(job.id, phase=JobPhase.render, progress=0.6, artifacts=artifacts)
    error = JobError(
        code="RENDER_ERROR",
        message="Fallo de render",
        phase=JobPhase.render,
        retriable=True,
    )
    profile = FallbackProfile(
        phase=JobPhase.render, reason="NVENC no disponible", render_hardware_acceleration="disable"
    )
    jobs.mark_failed(job.id, error, oom_retried=True, oom_fallback_profile=profile)

    retried = jobs.retry_job(job.id)
    assert retried is not None
    assert retried.status == "pending"
    assert retried.phase == "queued"
    assert retried.progress == 0.0
    assert retried.attempt == 2
    assert retried.error_json is None
    assert retried.oom_retried == 0
    assert retried.oom_fallback_profile_json is None
    assert retried.started_at is None
    assert retried.finished_at is None
    # Preserva payload interno y artefactos para reanudación incremental.
    assert retried.payload() == {"steps": ["render"]}
    assert retried.to_pydantic().artifacts == artifacts
    assert retried.to_pydantic().error is None
    assert retried.to_pydantic().oom_retried is False

    # retry también funciona desde cancelled.
    jobs.mark_cancelled(job.id)
    retried_again = jobs.retry_job(job.id)
    assert retried_again is not None
    assert retried_again.attempt == 3
    assert retried_again.status == "pending"

    # Un trabajo done no es reintentable.
    jobs.claim_next_pending()
    jobs.mark_done(job.id)
    assert jobs.retry_job(job.id) is None
    assert jobs.retry_job("missing") is None


def test_retry_job_is_atomic_under_concurrency(db_url: str, project) -> None:
    engine = create_db_engine(db_url)
    jobs = JobRepository(create_session_factory(engine))
    job = jobs.enqueue("proj-1", JobType.script, job_id="job-race")
    critique = JobError(
        code="SCRIPT_ERROR", message="Fallo", phase=JobPhase.script, retriable=True
    )
    jobs.mark_failed(job.id, critique)
    engine.dispose()

    results: list[str] = []
    errors: list[BaseException] = []
    lock = threading.Lock()
    barrier = threading.Barrier(3)

    def worker() -> None:
        local_engine = create_db_engine(db_url)
        try:
            repo = JobRepository(create_session_factory(local_engine))
            barrier.wait(timeout=5)
            retried = repo.retry_job("job-race")
            with lock:
                results.append("ok" if retried is not None else "noop")
        except BaseException as exc:  # pragma: no cover - diagnóstico
            with lock:
                errors.append(exc)
        finally:
            local_engine.dispose()

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not errors
    assert results.count("ok") == 1
    assert results.count("noop") == 2

    check_engine = create_db_engine(db_url)
    try:
        final = JobRepository(create_session_factory(check_engine)).get("job-race")
        assert final is not None
        assert final.attempt == 2
        assert final.status == "pending"
    finally:
        check_engine.dispose()


def test_orm_pydantic_roundtrip_all_fields(session_factory, project) -> None:
    now = datetime(2026, 12, 26, 10, 30, 0, 123456, tzinfo=timezone.utc)
    started = datetime(2026, 12, 26, 10, 30, 5, 0, tzinfo=timezone.utc)
    finished = datetime(2026, 12, 26, 10, 31, 0, 0, tzinfo=timezone.utc)
    original = Job(
        schema_version="1.0.0",
        id="job-roundtrip",
        project_id="proj-1",
        type=JobType.scene_regenerate,
        status=JobStatus.failed,
        phase=JobPhase.render,
        progress=0.75,
        scene_ids=[SceneId(root="escena-01"), SceneId(root="escena-02")],
        attempt=2,
        max_oom_retries=1,
        oom_retried=True,
        oom_fallback_profile=FallbackProfile(
            phase=JobPhase.transcribe,
            reason="OOM",
            whisper_model="medium",
            whisper_compute_type="int8",
            whisper_device="cuda",
            render_hardware_acceleration="disable",
            render_concurrency=1,
        ),
        artifacts=JobArtifacts(
            storyboard_path="storyboard.json",
            audio_paths=["audio/escena-01.wav", "audio/escena-02.wav"],
            captions_path="captions.json",
            output_video_path="output/video.mp4",
        ),
        error=JobError(
            code="OOM_ERROR",
            message="Sin memoria",
            phase=JobPhase.render,
            retriable=True,
            details="detalle técnico",
        ),
        created_at=now,
        updated_at=now,
        started_at=started,
        finished_at=finished,
    )

    row = JobORM.from_pydantic(original, payload={"steps": ["tts", "transcribe", "render"]})
    with session_factory() as session:
        session.add(row)
        session.commit()

    jobs = JobRepository(session_factory)
    stored = jobs.get("job-roundtrip")
    assert stored is not None
    restored = stored.to_pydantic()
    assert restored.model_dump(mode="json") == original.model_dump(mode="json")
    assert jobs.get_payload("job-roundtrip") == {"steps": ["tts", "transcribe", "render"]}
    assert stored.oom_retried == 1
    assert utc_now_iso() > "2020-01-01"


def test_conversion_handles_minimal_nullable_fields(jobs: JobRepository, project) -> None:
    job = jobs.enqueue("proj-1", JobType.script, job_id="job-minimal")
    schema = job.to_pydantic()
    assert schema.scene_ids is None
    assert schema.oom_fallback_profile is None
    assert schema.artifacts is None
    assert schema.error is None
    assert schema.started_at is None
    assert schema.finished_at is None
    dumped: dict[str, Any] = schema.model_dump(mode="json")
    assert dumped["created_at"].endswith("+00:00") or dumped["created_at"].endswith("Z")

"""Pruebas de los endpoints REST de la cola persistente de trabajos (T-014)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from engine.api.app import create_app
from engine.api.auth import UNAUTHORIZED_CODE
from engine.api.events import EventBus
from engine.api.schemas import ErrorResponse, JobListResponse
from engine.config import Settings, clear_settings_cache
from engine.core.models.job import Job, JobStatus, JobType
from engine.core.models.storyboard import Storyboard
from engine.providers.script_mock import MockScriptProvider

TOKEN = "token-t014-trabajos"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
TOPIC = "Cómo ahorrar energía en casa"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        laina_data_dir=tmp_path / "data",
        laina_models_dir=tmp_path / "models",
        hf_home=tmp_path / "hf-cache",
        laina_engine_port=0,
        laina_session_token=TOKEN,
    )


def make_app(tmp_path: Path, **kwargs: Any):
    settings = kwargs.pop("settings", None) or make_settings(tmp_path)
    kwargs.setdefault("job_worker", FakeWorker())
    return create_app(settings=settings, **kwargs)


class FakeWorker:
    """Worker falso con ``wake`` y ``request_cancel`` observables.

    Tambien se inyecta por defecto en ``make_app`` para que ninguna prueba de
    los endpoints REST arranque un ``JobWorker`` real en segundo plano.
    """

    gpu_busy = False

    def __init__(self) -> None:
        self.wake_calls = 0
        self.cancelled_ids: list[str] = []

    def wake(self) -> None:
        self.wake_calls += 1

    def request_cancel(self, job_id: str) -> None:
        self.cancelled_ids.append(job_id)


def make_storyboard(topic: str = TOPIC) -> Storyboard:
    return asyncio.run(MockScriptProvider().generate(topic=topic))


def create_project(client: TestClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"topic": TOPIC}
    payload.update(overrides)
    response = client.post("/projects", json=payload, headers=HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


def seed_storyboard(app: Any, project_id: str, storyboard: Storyboard) -> None:
    app.state.project_repo.update(
        project_id,
        storyboard_json=storyboard.model_dump_json(),
    )


def make_bus_and_worker() -> tuple[EventBus, list[Any], FakeWorker]:
    bus = EventBus()
    emitted: list[Any] = []
    original_emit = bus.emit

    def spy_emit(*args: Any, **kwargs: Any):
        event = original_emit(*args, **kwargs)
        emitted.append(event)
        return event

    bus.emit = spy_emit  # type: ignore[method-assign]
    return bus, emitted, FakeWorker()


# -- Listado con filtros ----------------------------------------------------


def test_list_jobs_filters_by_project_and_status(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        denied = client.get("/jobs")
        assert denied.status_code == 401
        assert ErrorResponse.model_validate(denied.json()).code == UNAUTHORIZED_CODE

        project_a = create_project(client)
        project_b = create_project(client)
        repo = app.state.job_repo

        job_a1 = repo.enqueue(project_a["id"], JobType.script)
        job_a2 = repo.enqueue(project_a["id"], JobType.tts)
        job_b1 = repo.enqueue(project_b["id"], JobType.render)
        repo.mark_cancelled(job_a2.id)

        listing = client.get("/jobs", headers=HEADERS)
        assert listing.status_code == 200
        parsed = JobListResponse.model_validate(listing.json())
        assert parsed.schema_version == "1.0.0"
        assert {item.id for item in parsed.items} == {job_a1.id, job_a2.id, job_b1.id}

        by_project = client.get(f"/jobs?project_id={project_a['id']}", headers=HEADERS)
        assert by_project.status_code == 200
        ids = {item.id for item in JobListResponse.model_validate(by_project.json()).items}
        assert ids == {job_a1.id, job_a2.id}

        by_status = client.get("/jobs?status=pending", headers=HEADERS)
        assert by_status.status_code == 200
        ids = {item.id for item in JobListResponse.model_validate(by_status.json()).items}
        assert ids == {job_a1.id, job_b1.id}

        combined = client.get(
            f"/jobs?project_id={project_a['id']}&status=cancelled", headers=HEADERS
        )
        assert combined.status_code == 200
        ids = {item.id for item in JobListResponse.model_validate(combined.json()).items}
        assert ids == {job_a2.id}


# -- Detalle -----------------------------------------------------------------


def test_get_job_detail_and_not_found(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        job = app.state.job_repo.enqueue(project["id"], JobType.script)

        fetched = client.get(f"/jobs/{job.id}", headers=HEADERS)
        assert fetched.status_code == 200
        body = Job.model_validate(fetched.json())
        assert body.id == job.id
        assert body.project_id == project["id"]
        assert body.type is JobType.script
        assert body.status is JobStatus.pending
        assert "payload_json" not in fetched.json()

        assert client.get("/jobs/no-existe", headers=HEADERS).status_code == 404


# -- Encolado (POST /jobs) ---------------------------------------------------


def test_create_job_enqueues_emits_event_and_wakes_worker(tmp_path: Path) -> None:
    bus, emitted, worker = make_bus_and_worker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]

        assert client.post(
            "/jobs",
            json={"project_id": "no-existe", "type": "script"},
            headers=HEADERS,
        ).status_code == 404

        response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "script"},
            headers=HEADERS,
        )
        assert response.status_code == 202, response.text
        job = Job.model_validate(response.json())
        assert job.type is JobType.script
        assert job.status is JobStatus.pending
        assert job.phase.value == "queued"
        assert job.progress == 0.0
        assert job.project_id == project_id
        assert job.attempt == 1

        assert worker.wake_calls == 1
        assert len(emitted) == 1
        assert emitted[0].type.value == "job.created"
        assert emitted[0].job_id == job.id
        assert emitted[0].project_id == project_id

        # Trabajo pendiente activo → 409 CONFLICT.
        conflict = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "script"},
            headers=HEADERS,
        )
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"
        assert worker.wake_calls == 1
        assert len(emitted) == 1

        # Payload inválido → 422 VALIDATION_ERROR.
        invalid = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "no-existe"},
            headers=HEADERS,
        )
        assert invalid.status_code == 422
        assert ErrorResponse.model_validate(invalid.json()).code == "VALIDATION_ERROR"

        unauth = client.post("/jobs", json={"project_id": project_id, "type": "script"})
        assert unauth.status_code == 401


def test_create_job_validates_storyboard_prerequisites(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]

        # Sin storyboard: script y full_pipeline sí se encolan.
        for job_type in ("script", "full_pipeline"):
            response = client.post(
                "/jobs",
                json={"project_id": project_id, "type": job_type},
                headers=HEADERS,
            )
            assert response.status_code == 202, response.text
            app.state.job_repo.mark_cancelled(response.json()["id"])

        # Sin storyboard: tts/transcribe/render exigen storyboard previo → 409.
        for job_type in ("tts", "transcribe", "render"):
            response = client.post(
                "/jobs",
                json={"project_id": project_id, "type": job_type},
                headers=HEADERS,
            )
            assert response.status_code == 409, response.text
            assert ErrorResponse.model_validate(response.json()).code == "CONFLICT"

        seed_storyboard(app, project_id, make_storyboard())

        # Con storyboard, tts/transcribe/render se encolan.
        for job_type in ("tts", "transcribe", "render"):
            response = client.post(
                "/jobs",
                json={"project_id": project_id, "type": job_type},
                headers=HEADERS,
            )
            assert response.status_code == 202, response.text
            app.state.job_repo.mark_cancelled(response.json()["id"])


def test_create_job_validates_scene_regenerate_prerequisites(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]

        # Sin storyboard → 409.
        response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "scene_regenerate", "scene_ids": ["scene-01"]},
            headers=HEADERS,
        )
        assert response.status_code == 409

        seed_storyboard(app, project_id, make_storyboard())

        # scene_ids obligatorio → 422.
        response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "scene_regenerate"},
            headers=HEADERS,
        )
        assert response.status_code == 422
        assert ErrorResponse.model_validate(response.json()).code == "VALIDATION_ERROR"

        # Escena inexistente → 404.
        response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "scene_regenerate", "scene_ids": ["no-existe"]},
            headers=HEADERS,
        )
        assert response.status_code == 404
        assert ErrorResponse.model_validate(response.json()).code == "NOT_FOUND"

        # Escena válida → 202 con steps por defecto.
        response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "scene_regenerate", "scene_ids": ["scene-02"]},
            headers=HEADERS,
        )
        assert response.status_code == 202, response.text
        job = Job.model_validate(response.json())
        assert job.scene_ids is not None
        assert [scene_id.root for scene_id in job.scene_ids] == ["scene-02"]
        stored = app.state.job_repo.get(job.id)
        assert stored is not None
        assert stored.payload() == {"steps": ["tts", "transcribe", "render"]}


# -- Cancelación --------------------------------------------------------------


def test_cancel_pending_job_marks_cancelled_and_emits(tmp_path: Path) -> None:
    bus, emitted, worker = make_bus_and_worker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(client)
        job = app.state.job_repo.enqueue(project["id"], JobType.script)

        response = client.post(f"/jobs/{job.id}/cancel", headers=HEADERS)
        assert response.status_code == 200, response.text
        body = Job.model_validate(response.json())
        assert body.status is JobStatus.cancelled

        stored = app.state.job_repo.get(job.id)
        assert stored is not None
        assert stored.status == JobStatus.cancelled.value
        assert stored.finished_at is not None

        assert worker.cancelled_ids == []
        assert len(emitted) == 1
        assert emitted[0].type.value == "job.cancelled"
        assert emitted[0].job_id == job.id

        # Cancelar de nuevo (terminal) → 409.
        conflict = client.post(f"/jobs/{job.id}/cancel", headers=HEADERS)
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"

        assert client.post("/jobs/no-existe/cancel", headers=HEADERS).status_code == 404


def test_cancel_running_job_signals_worker_and_emits(tmp_path: Path) -> None:
    bus, emitted, worker = make_bus_and_worker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(client)
        job = app.state.job_repo.enqueue(project["id"], JobType.render)
        claimed = app.state.job_repo.claim_next_pending()
        assert claimed is not None and claimed.status == JobStatus.running.value

        response = client.post(f"/jobs/{job.id}/cancel", headers=HEADERS)
        assert response.status_code == 200, response.text
        body = Job.model_validate(response.json())
        assert body.status is JobStatus.running

        # El worker recibe la señal cooperativa; la BD sigue en running.
        assert worker.cancelled_ids == [job.id]
        stored = app.state.job_repo.get(job.id)
        assert stored is not None
        assert stored.status == JobStatus.running.value

        assert len(emitted) == 1
        assert emitted[0].type.value == "job.cancelled"
        assert emitted[0].job_id == job.id


def test_cancel_terminal_job_conflicts(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        repo = app.state.job_repo

        for mark, terminal in (
            (lambda j: repo.mark_done(j.id), "done"),
            (
                lambda j: repo.mark_failed(
                    j.id, {"code": "X", "message": "X", "phase": "render", "retriable": True}
                ),
                "failed",
            ),
            (lambda j: repo.mark_cancelled(j.id), "cancelled"),
        ):
            job = repo.enqueue(project["id"], JobType.render)
            mark(job)
            response = client.post(f"/jobs/{job.id}/cancel", headers=HEADERS)
            assert response.status_code == 409, f"expected 409 for {terminal}"
            assert ErrorResponse.model_validate(response.json()).code == "CONFLICT"


# -- Reintento -----------------------------------------------------------------


def test_retry_from_failed_clears_error_and_increments_attempt(tmp_path: Path) -> None:
    bus, emitted, worker = make_bus_and_worker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(client)
        repo = app.state.job_repo
        job = repo.enqueue(project["id"], JobType.render)
        repo.mark_failed(
            job.id,
            {"code": "OOM_ERROR", "message": "Sin memoria", "phase": "render", "retriable": True},
            oom_retried=True,
            oom_fallback_profile={"phase": "render", "reason": "OOM"},
        )

        failed = repo.get(job.id)
        assert failed is not None and failed.attempt == 1
        assert failed.error_json is not None
        assert failed.oom_retried == 1

        response = client.post(f"/jobs/{job.id}/retry", headers=HEADERS)
        assert response.status_code == 202, response.text
        body = Job.model_validate(response.json())
        assert body.status is JobStatus.pending
        assert body.phase.value == "queued"
        assert body.attempt == 2
        assert body.error is None
        assert body.oom_retried is False
        assert body.oom_fallback_profile is None

        stored = repo.get(job.id)
        assert stored is not None
        assert stored.error_json is None
        assert stored.oom_retried == 0
        assert stored.oom_fallback_profile_json is None
        assert stored.finished_at is None
        assert stored.started_at is None

        assert worker.wake_calls == 1
        assert len(emitted) == 1
        assert emitted[0].type.value == "job.created"


def test_retry_from_cancelled_and_invalid_transitions(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        repo = app.state.job_repo

        # cancelled → 202.
        cancelled = repo.enqueue(project["id"], JobType.tts)
        repo.mark_cancelled(cancelled.id)
        response = client.post(f"/jobs/{cancelled.id}/retry", headers=HEADERS)
        assert response.status_code == 202
        assert Job.model_validate(response.json()).status is JobStatus.pending
        repo.mark_cancelled(cancelled.id)

        # pending → 409.
        pending = repo.enqueue(project["id"], JobType.script)
        assert client.post(f"/jobs/{pending.id}/retry", headers=HEADERS).status_code == 409
        repo.mark_cancelled(pending.id)

        # running → 409.
        running = repo.enqueue(project["id"], JobType.render)
        repo.claim_next_pending()
        assert client.post(f"/jobs/{running.id}/retry", headers=HEADERS).status_code == 409
        repo.mark_cancelled(running.id)

        # done → 409.
        done = repo.enqueue(project["id"], JobType.render)
        repo.mark_done(done.id)
        response = client.post(f"/jobs/{done.id}/retry", headers=HEADERS)
        assert response.status_code == 409
        assert ErrorResponse.model_validate(response.json()).code == "CONFLICT"

        assert client.post("/jobs/no-existe/retry", headers=HEADERS).status_code == 404


def test_retry_conflicts_when_project_has_another_active_job(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        repo = app.state.job_repo

        failed = repo.enqueue(project["id"], JobType.render)
        repo.mark_failed(
            failed.id,
            {"code": "X", "message": "X", "phase": "render", "retriable": True},
        )

        # Otro trabajo pendiente del mismo proyecto → 409.
        active = repo.enqueue(project["id"], JobType.script)
        response = client.post(f"/jobs/{failed.id}/retry", headers=HEADERS)
        assert response.status_code == 409
        assert ErrorResponse.model_validate(response.json()).code == "CONFLICT"

        # Sin trabajo activo → 202.
        repo.mark_cancelled(active.id)
        response = client.post(f"/jobs/{failed.id}/retry", headers=HEADERS)
        assert response.status_code == 202

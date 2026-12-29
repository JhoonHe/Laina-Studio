"""Pruebas del ``JobWorker`` persistente y recuperable (T-015).

Se usan proveedores falsos inyectados mediante una fábrica determinista (sin GPU
ni red) para validar, de forma aislada:

- Consumo secuencial de la cola (``max_workers = 1``) y ``gpu_busy`` solo en
  ``transcribe``/``render``.
- Recuperación de trabajos ``running`` huérfanos tras reinicio, reutilizando
  checkpoints (storyboard persistido y caché incremental).
- Distinción entre cancelación explícita (``cancelled`` + ``job.cancelled``) y
  apagado ordenado (``requeue_on_shutdown`` → ``pending``).
- Propagación de fallos OOM con ``FallbackProfile`` y ``oom_retried``.
- Emisión de eventos conformes a ``contracts/event.schema.json`` en el
  ``EventBus``.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from engine.api.events import EventBus
from engine.core.errors import LainaError
from engine.core.hashing import hash_audio
from engine.core.models.event import Event
from engine.core.models.job import (
    FallbackProfile,
    JobArtifacts,
    JobPhase,
    JobType,
)
from engine.core.models.storyboard import CaptionWord, SceneAudio, Storyboard
from engine.core.pipeline import Pipeline
from engine.db import (
    Base,
    JobRepository,
    ProjectRepository,
    checkpoint_wal,
    create_db_engine,
    create_session_factory,
    get_db_url,
)
from engine.providers.script_mock import MockScriptProvider
from engine.workers.job_worker import JobWorker

TOPIC = "Cómo ahorrar energía en casa"
TERMINAL = {"job.completed", "job.failed", "job.cancelled"}

GOOD_WORDS = [
    CaptionWord(word="hola", startSec=0.0, endSec=0.35, confidence=0.99),
    CaptionWord(word="mundo", startSec=0.4, endSec=0.75, confidence=0.98),
]


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def make_storyboard() -> Storyboard:
    return run(MockScriptProvider().generate(topic=TOPIC))


def make_audio(scene_id: str, duration_sec: float = 2.0) -> SceneAudio:
    return SceneAudio(
        path=f"audio/{scene_id}.wav",
        sampleRate=24_000,
        durationSec=duration_sec,
        contentHash=hash_audio(
            narration=scene_id, provider="kokoro", voice_id="em_santa", speed=1.0
        ),
    )


# -- fixtures -----------------------------------------------------------


@pytest.fixture()
def db(tmp_path: Path) -> dict[str, Any]:
    engine = create_db_engine(get_db_url(tmp_path))
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    try:
        yield {
            "engine": engine,
            "project_repo": ProjectRepository(factory),
            "job_repo": JobRepository(factory),
        }
    finally:
        checkpoint_wal(engine)
        engine.dispose()


def seed_project(projects: ProjectRepository, project_id: str = "proj-1") -> Storyboard:
    storyboard = make_storyboard()
    projects.create(
        project_id=project_id,
        title="Ahorro de energía",
        topic=TOPIC,
        storyboard_json=storyboard.model_dump_json(),
    )
    return storyboard


def seed_project_with_audio(
    projects: ProjectRepository, project_id: str = "proj-1"
) -> Storyboard:
    storyboard = make_storyboard()
    for scene in storyboard.scenes:
        scene.audio = make_audio(scene.id)
        scene.actualDurationSec = scene.audio.durationSec
    projects.create(
        project_id=project_id,
        title="Ahorro de energía",
        topic=TOPIC,
        storyboard_json=storyboard.model_dump_json(),
    )
    return storyboard


# -- proveedores falsos -------------------------------------------------


class FakeScriptProvider:
    def __init__(self, storyboard: Storyboard) -> None:
        self._storyboard = storyboard

    async def generate(self, *, topic: str) -> Storyboard:
        return self._storyboard.model_copy(deep=True)


class FakeTTSProvider:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def synthesize(self, *, scene: Any, voice: Any, output_dir: Path) -> SceneAudio:
        self.calls.append(scene.id)
        return make_audio(scene.id)


class FakeTranscriber:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def transcribe(self, *, audio: SceneAudio) -> list[CaptionWord]:
        self.calls.append(audio.path)
        return list(GOOD_WORDS)


class FakeRenderer:
    def __init__(self) -> None:
        self.calls = 0
        self.active = 0
        self.max_active = 0

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        self.calls += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.005)
        self.active -= 1
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"mp4-placeholder")
        return str(output_path)


class BlockingTTSProvider:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def synthesize(self, *, scene: Any, voice: Any, output_dir: Path) -> SceneAudio:
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await self.release.wait()
        return make_audio(scene.id)


class BlockingRenderer:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        self.started.set()
        await self.release.wait()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"mp4-placeholder")
        return str(output_path)


class OOMRenderer:
    def __init__(self) -> None:
        self.last_fallback_profile: dict[str, Any] = {
            "phase": "render",
            "reason": "NVENC no disponible",
            "render_hardware_acceleration": "disable",
            "render_concurrency": 1,
        }

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        raise LainaError("CUDA out of memory", code="OOM_ERROR")


class MissingOutputRenderer:
    """Devuelve una ruta sin escribir ningún archivo."""

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        return str(output_path)


class EmptyOutputRenderer:
    """Escribe un archivo MP4 de 0 bytes."""

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"")
        return str(output_path)


class FakeFactory:
    """Fábrica determinista que inyecta los proveedores falsos al ``Pipeline``."""

    def __init__(
        self,
        *,
        script: Any = None,
        tts: Any = None,
        transcriber: Any = None,
        renderer: Any = None,
    ) -> None:
        self._script = script
        self._tts = tts
        self._transcriber = transcriber
        self._renderer = renderer

    def build_pipeline(
        self,
        *,
        workspace: Path,
        storyboard: Storyboard | None = None,
        on_event: Any = None,
        cancel_check: Any = None,
        on_checkpoint: Any = None,
        job_id: str | None = None,
        project_id: str | None = None,
        **_: Any,
    ) -> Pipeline:
        fallback_storyboard = storyboard if storyboard is not None else make_storyboard()
        return Pipeline(
            script_provider=self._script or FakeScriptProvider(fallback_storyboard),
            tts_provider=self._tts or FakeTTSProvider(),
            transcriber=self._transcriber or FakeTranscriber(),
            renderer=self._renderer or FakeRenderer(),
            workspace=workspace,
            validator=None,
            on_event=on_event,
            cancel_check=cancel_check,
            on_checkpoint=on_checkpoint,
            job_id=job_id,
            project_id=project_id,
        )


def build_worker(
    db: dict[str, Any],
    tmp_path: Path,
    *,
    bus: EventBus | None = None,
    factory: Any = None,
) -> tuple[JobWorker, EventBus]:
    resolved_bus = bus if bus is not None else EventBus()
    worker = JobWorker(
        job_repo=db["job_repo"],
        project_repo=db["project_repo"],
        bus=resolved_bus,
        provider_factory=factory if factory is not None else FakeFactory(),
        data_dir=tmp_path / "data",
    )
    return worker, resolved_bus


async def wait_for_terminal(queue: asyncio.Queue[Event], timeout: float = 5.0) -> Event:
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=timeout)
        if event.type.value in TERMINAL:
            return event


# -- ejecución secuencial y eventos -------------------------------------


def test_worker_runs_tts_job_and_marks_done(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.tts)

    async def scenario() -> tuple[Event, list[Event]]:
        worker, bus = build_worker(db, tmp_path)
        collected: list[Event] = []
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            terminal = await wait_for_terminal(queue)
            # Vaciar la cola para validar todos los eventos emitidos.
            while not queue.empty():
                collected.append(queue.get_nowait())
            await worker.stop()
        return terminal, collected

    terminal, _ = run(scenario())

    assert terminal.type.value == "job.completed"
    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "done"
    assert stored.phase == "completed"
    assert stored.progress == 1.0
    assert projects.get("proj-1").status == "ready"  # type: ignore[union-attr]
    persisted = projects.get("proj-1").storyboard()  # type: ignore[union-attr]
    assert persisted is not None
    assert all(scene.audio is not None for scene in persisted.scenes)


def test_worker_emits_valid_contract_events(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.tts)

    async def scenario() -> list[Event]:
        worker, bus = build_worker(db, tmp_path)
        collected: list[Event] = []
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            while True:
                event = await asyncio.wait_for(queue.get(), timeout=5.0)
                collected.append(event)
                if event.type.value in TERMINAL:
                    break
            await worker.stop()
        return collected

    events = run(scenario())
    assert events, "el worker debe emitir eventos"
    types = [e.type.value for e in events]
    assert "job.started" in types
    assert "job.completed" in types
    for event in events:
        Event.model_validate(event.model_dump(mode="json"))
        assert event.job_id == job.id
        assert event.project_id == "proj-1"


def test_worker_processes_jobs_sequentially(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    renderer = FakeRenderer()
    first = jobs.enqueue("proj-1", JobType.render, job_id="job-1")
    second = jobs.enqueue("proj-1", JobType.render, job_id="job-2")

    async def scenario() -> None:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(renderer=renderer))
        await worker.start()
        deadline = 5.0
        async with bus.subscribe() as queue:
            done: set[str] = set()
            while len(done) < 2:
                event = await asyncio.wait_for(queue.get(), timeout=deadline)
                if event.type.value == "job.completed":
                    done.add(event.job_id)
        await worker.stop()

    run(scenario())

    assert renderer.calls == 2
    # max_workers = 1: los dos renders nunca se solapan.
    assert renderer.max_active == 1
    assert jobs.get("job-1").status == "done"  # type: ignore[union-attr]
    assert jobs.get("job-2").status == "done"  # type: ignore[union-attr]
    assert first.id != second.id


# -- gpu_busy -----------------------------------------------------------


def test_worker_sets_gpu_busy_during_render(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.render)
    renderer = BlockingRenderer()

    async def scenario() -> bool:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(renderer=renderer))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            await renderer.started.wait()
            observed = worker.gpu_busy
            renderer.release.set()
            await wait_for_terminal(queue)
            after = worker.gpu_busy
            await worker.stop()
        return observed and not after

    assert run(scenario()) is True


# -- recuperación tras reinicio -----------------------------------------


def test_worker_recovers_running_job_reusing_checkpoints(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project_with_audio(projects)
    job = jobs.enqueue("proj-1", JobType.transcribe)

    # Simula un cierre abrupto: el trabajo quedó ``running`` con un checkpoint.
    claimed = jobs.claim_next_pending()
    assert claimed is not None and claimed.status == "running"
    jobs.update_checkpoint(
        job.id,
        phase=JobPhase.transcribe,
        progress=0.5,
        artifacts=JobArtifacts(storyboard_path="storyboard.json", audio_paths=[]),
        storyboard_json=projects.get("proj-1").storyboard_json,  # type: ignore[union-attr]
    )

    transcriber = FakeTranscriber()

    async def scenario() -> None:
        worker, bus = build_worker(
            db, tmp_path, factory=FakeFactory(transcriber=transcriber)
        )
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            await wait_for_terminal(queue)
            await worker.stop()

    run(scenario())

    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "done"
    # recover_interrupted_jobs() incrementa el intento del trabajo huérfano.
    assert stored.attempt == 2
    # El checkpoint preservado (storyboard con audio) se reutilizó.
    assert transcriber.calls


# -- cancelación vs apagado ---------------------------------------------


def test_worker_cancel_running_job_marks_cancelled(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.tts)
    tts = BlockingTTSProvider()

    async def scenario() -> Event:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(tts=tts))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            await tts.started.wait()
            worker.request_cancel(job.id)
            tts.release.set()
            terminal = await wait_for_terminal(queue)
            await worker.stop()
        return terminal

    terminal = run(scenario())
    assert terminal.type.value == "job.cancelled"
    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "cancelled"
    assert stored.finished_at is not None
    # Proyecto con storyboard previo → ``ready``.
    assert projects.get("proj-1").status == "ready"  # type: ignore[union-attr]


def test_worker_shutdown_requeues_running_job(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.tts)
    tts = BlockingTTSProvider()

    async def scenario() -> None:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(tts=tts))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            await tts.started.wait()
            stop_task = asyncio.create_task(worker.stop(grace_timeout_sec=5.0))
            await asyncio.sleep(0)  # deja que stop() fije _shutting_down
            tts.release.set()
            await stop_task

    run(scenario())

    stored = jobs.get(job.id)
    assert stored is not None
    # Apagado ordenado: el trabajo vuelve a ``pending``, no a ``cancelled``.
    assert stored.status == "pending"
    assert stored.finished_at is None
    assert stored.attempt == 1


# -- propagación de OOM -------------------------------------------------


def test_worker_propagates_oom_with_fallback_profile(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.render)
    renderer = OOMRenderer()

    async def scenario() -> Event:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(renderer=renderer))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            terminal = await wait_for_terminal(queue)
            await worker.stop()
        return terminal

    terminal = run(scenario())
    assert terminal.type.value == "job.failed"

    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "failed"
    assert stored.oom_retried == 1
    schema = stored.to_pydantic()
    assert schema.error is not None
    assert schema.error.code == "OOM_ERROR"
    assert schema.oom_retried is True
    assert schema.oom_fallback_profile is not None
    assert schema.oom_fallback_profile == FallbackProfile(
        phase=JobPhase.render,
        reason="NVENC no disponible",
        render_hardware_acceleration="disable",
        render_concurrency=1,
    )
    assert projects.get("proj-1").status == "failed"  # type: ignore[union-attr]


# -- validación del MP4 de salida ---------------------------------------


def test_worker_fails_when_render_produces_no_file(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.render)
    renderer = MissingOutputRenderer()

    async def scenario() -> Event:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(renderer=renderer))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            terminal = await wait_for_terminal(queue)
            await worker.stop()
        return terminal

    terminal = run(scenario())
    # El pipeline emite `job.completed` antes de devolver el resultado; la
    # validación posterior del worker marca el trabajo como fallido.
    assert terminal.type.value == "job.completed"

    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "failed"
    schema = stored.to_pydantic()
    assert schema.error is not None
    assert schema.error.code == "RENDER_NO_OUTPUT"
    assert projects.get("proj-1").status == "failed"  # type: ignore[union-attr]


def test_worker_fails_when_render_produces_empty_file(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project(projects)
    job = jobs.enqueue("proj-1", JobType.render)
    renderer = EmptyOutputRenderer()

    async def scenario() -> Event:
        worker, bus = build_worker(db, tmp_path, factory=FakeFactory(renderer=renderer))
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            terminal = await wait_for_terminal(queue)
            await worker.stop()
        return terminal

    terminal = run(scenario())
    assert terminal.type.value == "job.completed"

    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "failed"
    schema = stored.to_pydantic()
    assert schema.error is not None
    assert schema.error.code == "RENDER_EMPTY_OUTPUT"
    assert projects.get("proj-1").status == "failed"  # type: ignore[union-attr]


def test_worker_scene_regenerate_without_render_does_not_require_mp4(
    db: dict[str, Any], tmp_path: Path
) -> None:
    projects = db["project_repo"]
    jobs = db["job_repo"]
    seed_project_with_audio(projects)
    job = jobs.enqueue(
        "proj-1",
        JobType.scene_regenerate,
        scene_ids=["scene-01"],
        payload={"steps": ["tts", "transcribe"]},
    )

    async def scenario() -> Event:
        worker, bus = build_worker(db, tmp_path)
        async with bus.subscribe(job_id=job.id) as queue:
            await worker.start()
            terminal = await wait_for_terminal(queue)
            await worker.stop()
        return terminal

    terminal = run(scenario())
    # Regenerar solo voz + subtítulos (sin render) debe completar, no fallar
    # exigiendo un MP4 inexistente.
    assert terminal.type.value == "job.completed"
    stored = jobs.get(job.id)
    assert stored is not None
    assert stored.status == "done"
    assert projects.get("proj-1").status == "done"  # type: ignore[union-attr]

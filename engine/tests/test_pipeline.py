"""Pruebas del orquestador ``Pipeline`` y del CLI ``engine.cli`` (sin GPU ni red).

Se usan proveedores falsos que implementan los protocolos de
``engine/core/interfaces.py`` para validar, de forma determinista:

- La secuencia estricta de fases (guion → voz → transcripción → render) sin
  solapar tareas de GPU.
- La emisión de eventos conformes a ``contracts/event.schema.json``.
- La persistencia del storyboard y la caché incremental de subtítulos.
- La propagación del fallo de OOM con su evento ``job.oom_retry``.
- El cableado del CLI (parseo de argumentos y carga de storyboard).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from engine.cli import build_arg_parser, load_storyboard
from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import CatalogValidationError, JobCancelledError, LainaError
from engine.core.hashing import hash_audio
from engine.core.models.event import Event
from engine.core.models.job import JobPhase
from engine.core.models.storyboard import CaptionWord, SceneAudio, Storyboard
from engine.core.pipeline import Pipeline, PipelineError
from engine.providers.renderer_remotion import RemotionRenderer
from engine.providers.script_mock import MockScriptProvider
from engine.providers.transcriber_whisper import FasterWhisperTranscriber

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"
TOPIC = "Cómo ahorrar energía en casa"

GOOD_WORDS = [
    CaptionWord(word="hola", startSec=0.0, endSec=0.35, confidence=0.99),
    CaptionWord(word="mundo", startSec=0.4, endSec=0.75, confidence=0.98),
]


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def storyboard() -> Storyboard:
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


# -- proveedores falsos ------------------------------------------------


class RecordingScriptProvider:
    def __init__(self, storyboard: Storyboard, log: list[str]) -> None:
        self._storyboard = storyboard
        self.log = log

    async def generate(self, *, topic: str) -> Storyboard:
        self.log.append("script")
        return self._storyboard.model_copy(deep=True)


class RecordingTTSProvider:
    def __init__(self, log: list[str]) -> None:
        self.log = log

    async def synthesize(self, *, scene: Any, voice: Any, output_dir: Path) -> SceneAudio:
        self.log.append(f"tts:{scene.id}")
        return make_audio(scene.id)


class RecordingTranscriber:
    def __init__(self, log: list[str], captions: list[CaptionWord] | None = None) -> None:
        self.log = log
        self._captions = captions

    async def transcribe(self, *, audio: SceneAudio) -> list[CaptionWord]:
        self.log.append(f"transcribe:{audio.path}")
        return list(self._captions) if self._captions is not None else list(GOOD_WORDS)


class RecordingRenderer:
    def __init__(self, log: list[str], *, fail: LainaError | None = None) -> None:
        self.log = log
        self._fail = fail

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        self.log.append("render")
        if self._fail is not None:
            raise self._fail
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"mp4-placeholder")
        return str(output_path)


def build_pipeline(
    *,
    storyboard: Storyboard,
    log: list[str],
    workspace: Path,
    on_event: Any = None,
    vram_sampler: Any = None,
    renderer_fail: LainaError | None = None,
) -> Pipeline:
    return Pipeline(
        script_provider=RecordingScriptProvider(storyboard, log),
        tts_provider=RecordingTTSProvider(log),
        transcriber=RecordingTranscriber(log),
        renderer=RecordingRenderer(log, fail=renderer_fail),
        workspace=workspace,
        on_event=on_event,
        vram_sampler=vram_sampler,
    )


# -- secuencia de fases ------------------------------------------------


def test_pipeline_runs_phases_in_strict_order(storyboard: Storyboard, tmp_path: Path) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)

    result = run(
        pipeline.run(topic=TOPIC, output_path=tmp_path / "out" / "video.mp4")
    )

    assert log[0] == "script"
    assert log[-1] == "render"

    tts_indices = [i for i, item in enumerate(log) if item.startswith("tts:")]
    transcribe_indices = [i for i, item in enumerate(log) if item.startswith("transcribe:")]
    render_index = log.index("render")

    # Voz (CPU) antes de transcripción (CUDA) antes de render (NVENC): nunca se
    # solapan dos cargas de GPU.
    assert tts_indices and transcribe_indices
    assert max(tts_indices) < min(transcribe_indices)
    assert max(transcribe_indices) < render_index

    # Cada escena quedó con audio y subtítulos (y su duración real medida).
    assert len(result.storyboard.scenes) == len(storyboard.scenes)
    for scene in result.storyboard.scenes:
        assert scene.audio is not None
        assert scene.actualDurationSec == scene.audio.durationSec
        assert scene.captions

    assert result.output_video_path == str(tmp_path / "out" / "video.mp4")
    assert (tmp_path / "out" / "video.mp4").is_file()


def test_pipeline_from_storyboard_skips_script_generation(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)

    run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert "script" not in log
    assert log[0].startswith("tts:")


# -- rutas de audio ----------------------------------------------------


class RelativePathTTSProvider:
    """Imita a Kokoro: escribe en ``output_dir`` y devuelve ruta relativa a él."""

    def __init__(self, log: list[str], *, absolute: bool = False) -> None:
        self.log = log
        self._absolute = absolute

    async def synthesize(
        self, *, scene: Any, voice: Any, output_dir: Path
    ) -> SceneAudio:
        self.log.append(f"tts:{scene.id}")
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"{scene.id}.wav"
        target.write_bytes(b"RIFF-placeholder")
        return SceneAudio(
            path=str(target) if self._absolute else target.name,
            sampleRate=24_000,
            durationSec=1.5,
            contentHash=hash_audio(
                narration=scene.narration,
                provider="kokoro",
                voice_id="em_santa",
                speed=1.0,
            ),
        )


@pytest.mark.parametrize("absolute", [False, True])
def test_pipeline_normalizes_audio_path_and_transcriber_resolves_existing_file(
    storyboard: Storyboard, tmp_path: Path, absolute: bool
) -> None:
    log: list[str] = []
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return {"captions": [word.model_dump() for word in GOOD_WORDS]}

    pipeline = Pipeline(
        script_provider=RecordingScriptProvider(storyboard, log),
        tts_provider=RelativePathTTSProvider(log, absolute=absolute),
        transcriber=FasterWhisperTranscriber(
            audio_root=tmp_path, worker_runner=fake_runner
        ),
        renderer=RecordingRenderer(log),
        workspace=tmp_path,
    )

    result = run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "output" / "video.mp4"))

    assert len(requests) == len(result.storyboard.scenes)
    for scene, request in zip(result.storyboard.scenes, requests, strict=True):
        assert scene.audio is not None
        assert scene.audio.path == f"audio/{scene.id}.wav"
        assert "\\" not in scene.audio.path
        disk_path = (tmp_path / scene.audio.path).resolve()
        assert disk_path.is_file()
        assert Path(request["audio_path"]).resolve() == disk_path
        assert Path(request["audio_path"]).is_absolute()


def test_renderer_receives_workspace_as_audio_base_dir(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    renderer = RemotionRenderer(audio_base_dir=tmp_path, runner=lambda _req: {"ok": True})
    request = renderer._build_request(  # noqa: SLF001
        storyboard,
        tmp_path / "output" / "video.mp4",
        {"hardware_acceleration": "if-possible", "concurrency": 4},
    )
    assert request["audioBaseDir"] == str(tmp_path.resolve())


# -- persistencia y caché incremental ----------------------------------


def test_pipeline_persists_storyboard_json(storyboard: Storyboard, tmp_path: Path) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)
    run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    saved = tmp_path / "storyboard.json"
    assert saved.is_file()
    reloaded = Storyboard.model_validate_json(saved.read_text(encoding="utf-8"))
    assert reloaded.id == storyboard.id
    for scene in reloaded.scenes:
        assert scene.audio is not None
        assert scene.captions


def test_pipeline_skips_transcribe_for_scenes_with_existing_captions(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    # Pre-marca todas las escenas como ya transcritas (caché incremental).
    prepared = storyboard.model_copy(deep=True)
    for scene in prepared.scenes:
        scene.audio = make_audio(scene.id)
        scene.captions = list(GOOD_WORDS)

    pipeline = build_pipeline(storyboard=prepared, log=log, workspace=tmp_path)
    run(pipeline.run(storyboard=prepared, output_path=tmp_path / "video.mp4"))

    assert not any(item.startswith("transcribe:") for item in log)
    assert any(item.startswith("tts:") for item in log)


# -- eventos -----------------------------------------------------------


def test_pipeline_emits_events_in_contract_order(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    events: list[Event] = []
    log: list[str] = []
    pipeline = build_pipeline(
        storyboard=storyboard, log=log, workspace=tmp_path, on_event=events.append
    )

    run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert events, "el pipeline debe emitir eventos"
    assert events[0].type.value == "job.started"
    assert events[-1].type.value == "job.completed"

    phase_changes = [e.phase.value for e in events if e.type.value == "job.phase_changed"]
    assert phase_changes == ["script", "tts", "transcribe", "render"]

    types = [e.type.value for e in events]
    assert "job.progress" in types
    assert "job.scene_completed" in types

    # Cada evento es válido contra el contrato generado (round-trip JSON).
    for event in events:
        Event.model_validate(event.model_dump(mode="json"))


# -- errores y OOM -----------------------------------------------------


def test_pipeline_rejects_missing_topic_and_storyboard(tmp_path: Path) -> None:
    log: list[str] = []
    pipeline = build_pipeline(
        storyboard=run(MockScriptProvider().generate(topic=TOPIC)),
        log=log,
        workspace=tmp_path,
    )
    with pytest.raises(PipelineError) as exc:
        run(pipeline.run())
    assert exc.value.code == "PIPELINE_INVALID_INPUT"


def test_pipeline_rejects_ambiguous_topic_and_storyboard(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)
    with pytest.raises(PipelineError):
        run(pipeline.run(topic=TOPIC, storyboard=storyboard))


def test_pipeline_reports_oom_and_reraises(storyboard: Storyboard, tmp_path: Path) -> None:
    events: list[Event] = []
    log: list[str] = []
    oom = LainaError("CUDA out of memory", code="OOM_ERROR")
    pipeline = build_pipeline(
        storyboard=storyboard,
        log=log,
        workspace=tmp_path,
        on_event=events.append,
        renderer_fail=oom,
    )

    with pytest.raises(LainaError) as exc:
        run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert exc.value.code == "OOM_ERROR"
    types = [e.type.value for e in events]
    assert "job.oom_retry" in types
    assert events[-1].type.value == "job.failed"
    assert events[-1].payload is not None
    assert events[-1].payload.error_code == "OOM_ERROR"

    # La fase de render que falló no debe emitir "Fase completada".
    render_completed = [
        e
        for e in events
        if e.type.value == "job.progress"
        and e.phase is not None
        and e.phase.value == "render"
    ]
    assert render_completed == []


def test_pipeline_validates_storyboard_against_catalog(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    tampered = storyboard.model_copy(deep=True)
    tampered.scenes[0].composition.template = "plantilla-inexistente"

    validator = CatalogValidator.from_catalog_file(CATALOG_PATH)
    pipeline = Pipeline(
        script_provider=RecordingScriptProvider(storyboard, log),
        tts_provider=RecordingTTSProvider(log),
        transcriber=RecordingTranscriber(log),
        renderer=RecordingRenderer(log),
        workspace=tmp_path,
        validator=validator,
    )

    with pytest.raises(CatalogValidationError):
        run(pipeline.run(storyboard=tampered, output_path=tmp_path / "video.mp4"))


# -- run_phases (ejecución parcial y cancelación cooperativa) ----------


def test_run_phases_only_runs_requested_phases(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)

    result = run(pipeline.run_phases([JobPhase.tts], storyboard=storyboard))

    assert any(item.startswith("tts:") for item in log)
    assert not any(item.startswith("transcribe:") for item in log)
    assert "render" not in log
    assert result.output_video_path == ""


def test_run_phases_regenerates_only_listed_scene(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    prepared = storyboard.model_copy(deep=True)
    for scene in prepared.scenes:
        scene.audio = make_audio(scene.id)
        scene.captions = list(GOOD_WORDS)

    pipeline = build_pipeline(storyboard=prepared, log=log, workspace=tmp_path)

    result = run(
        pipeline.run_phases(
            [JobPhase.tts, JobPhase.transcribe, JobPhase.render],
            storyboard=prepared,
            scene_ids=["scene-02"],
            force_scene_steps=["tts", "transcribe"],
            output_path=tmp_path / "out" / "video.mp4",
        )
    )

    # Solo la escena listada se re-sintetiza y re-transcribe; el resto conserva
    # su caché (audio y captions) intactos.
    assert [item for item in log if item.startswith("tts:")] == ["tts:scene-02"]
    assert [item for item in log if item.startswith("transcribe:")] == [
        "transcribe:audio/scene-02.wav"
    ]
    for scene in result.storyboard.scenes:
        assert scene.audio is not None
        assert scene.captions
    assert result.output_video_path == str(tmp_path / "out" / "video.mp4")


def test_run_phases_cancels_cooperatively_without_job_failed(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    events: list[Event] = []
    pipeline = Pipeline(
        script_provider=RecordingScriptProvider(storyboard, log),
        tts_provider=RecordingTTSProvider(log),
        transcriber=RecordingTranscriber(log),
        renderer=RecordingRenderer(log),
        workspace=tmp_path,
        on_event=events.append,
        cancel_check=lambda: True,
    )

    with pytest.raises(JobCancelledError) as exc:
        run(pipeline.run_phases([JobPhase.tts], storyboard=storyboard))

    assert exc.value.code == "JOB_CANCELLED"
    # La cancelación no debe emitir ``job.failed``.
    assert not any(e.type.value == "job.failed" for e in events)


def test_run_phases_requires_storyboard_without_script(
    storyboard: Storyboard, tmp_path: Path
) -> None:
    log: list[str] = []
    pipeline = build_pipeline(storyboard=storyboard, log=log, workspace=tmp_path)

    with pytest.raises(PipelineError) as exc:
        run(pipeline.run_phases([JobPhase.tts]))
    assert exc.value.code == "PIPELINE_INVALID_INPUT"


# -- VRAM --------------------------------------------------------------


def test_pipeline_tracks_peak_vram(storyboard: Storyboard, tmp_path: Path) -> None:
    samples = [100.0, 250.0, 175.0]
    iterator = iter(samples)
    log: list[str] = []

    pipeline = build_pipeline(
        storyboard=storyboard,
        log=log,
        workspace=tmp_path,
        vram_sampler=lambda: next(iterator, None),
    )

    result = run(pipeline.run(storyboard=storyboard, output_path=tmp_path / "video.mp4"))
    assert result.peak_vram_mb == 250.0


# -- CLI ---------------------------------------------------------------


def test_cli_parser_render_defaults() -> None:
    args = build_arg_parser().parse_args(["render", "--topic", "Tema de prueba"])
    assert args.command == "render"
    assert args.topic == "Tema de prueba"
    assert args.storyboard is None
    assert args.repeat == 1
    assert args.sample_vram is False


def test_cli_parser_render_storyboard_and_repeat() -> None:
    args = build_arg_parser().parse_args(
        ["render", "--storyboard", "demo.json", "--repeat", "3"]
    )
    assert args.storyboard == "demo.json"
    assert args.repeat == 3


def test_cli_load_storyboard_roundtrip(storyboard: Storyboard, tmp_path: Path) -> None:
    path = tmp_path / "demo.json"
    path.write_text(storyboard.model_dump_json(), encoding="utf-8")

    loaded = load_storyboard(path)
    assert isinstance(loaded, Storyboard)
    assert loaded.id == storyboard.id
    assert loaded == storyboard

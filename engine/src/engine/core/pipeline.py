"""Orquestador del pipeline por fases del motor.

Ejecuta estrictamente en secuencia las fases::

    guion (script) → voz (tts, CPU) → transcripción (subproceso CUDA) → render (Remotion/NVENC)

sin solapar nunca dos tareas pesadas de GPU y con caché incremental por escena
(audio y subtítulos). Depende **exclusivamente** de los protocolos de
``engine/core/interfaces.py``; las implementaciones concretas se inyectan desde
el composition root (``engine/cli.py`` o, en el futuro, ``engine/api/``).

Reglas implementadas aquí:

- **Secuencia estricta:** cada fase se espera a que termine la anterior. La voz
  corre en CPU (nunca reserva VRAM), la transcripción se delega en un subproceso
  efímero que termina al acabar y el render usa NVENC; no coexisten dos cargas
  de GPU.
- **Caché incremental:** el storyboard (con audio y subtítulos) se persiste en
  ``<workspace>/storyboard.json`` tras cada fase; al re-ejecutar, el proveedor de
  voz reutiliza el WAV por ``contentHash`` y la transcripción omite escenas que
  ya tienen subtítulos.
- **Eventos:** emite ``job.started``, ``job.phase_changed``, ``job.progress``,
  ``job.scene_completed``, ``job.oom_retry``, ``job.completed`` y ``job.failed``
  conformes a ``contracts/event.schema.json`` a través del callback ``on_event``.
- **OOM:** el reintento único con perfil ligero lo realizan los proveedores
  (``max_oom_retries = 1``); el orquestador detecta el fallo final de VRAM,
  registra ``oom_retried`` y el perfil de fallback del renderer, y emite
  ``job.oom_retry`` antes de fallar con código ``OOM_ERROR``.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import LainaError
from engine.core.interfaces import Renderer, ScriptProvider, TTSProvider, Transcriber
from engine.core.models.event import Event, EventPayload, EventPhase, EventType
from engine.core.models.job import FallbackProfile, JobPhase
from engine.core.models.storyboard import SceneAudio, Storyboard

# Peso de progreso global de cada fase sobre el rango [0, 1].
PHASE_PROGRESS: dict[JobPhase, tuple[float, float]] = {
    JobPhase.script: (0.0, 0.25),
    JobPhase.tts: (0.25, 0.5),
    JobPhase.transcribe: (0.5, 0.75),
    JobPhase.render: (0.75, 1.0),
}

STORYBOARD_FILENAME = "storyboard.json"

# Muestreador opcional de VRAM (MB usados) para el informe de Fase 1.
VramSampler = Callable[[], float | None]


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


class PipelineError(LainaError):
    """Error de dominio del orquestador."""

    code = "PIPELINE_ERROR"


@dataclass
class PipelineResult:
    """Resumen de una ejecución completa del pipeline."""

    storyboard: Storyboard
    output_video_path: str
    timings: dict[str, float] = field(default_factory=dict)
    oom_retried: bool = False
    oom_fallback_profile: FallbackProfile | None = None
    peak_vram_mb: float | None = None


class Pipeline:
    """Orquesta las cuatro fases de forma estrictamente secuencial."""

    def __init__(
        self,
        *,
        script_provider: ScriptProvider,
        tts_provider: TTSProvider,
        transcriber: Transcriber,
        renderer: Renderer,
        workspace: Path,
        validator: CatalogValidator | None = None,
        on_event: Callable[[Event], None] | None = None,
        vram_sampler: VramSampler | None = None,
    ) -> None:
        self._script_provider = script_provider
        self._tts_provider = tts_provider
        self._transcriber = transcriber
        self._renderer = renderer
        self._workspace = Path(workspace).expanduser().resolve()
        self._validator = validator
        self._on_event = on_event
        self._vram_sampler = vram_sampler

        self._seq = 0
        self._timings: dict[str, float] = {}
        self._peak_vram_mb: float | None = None
        self._oom_retried = False
        self._oom_fallback_profile: FallbackProfile | None = None

    # -- API pública ----------------------------------------------------

    async def run(
        self,
        *,
        topic: str | None = None,
        storyboard: Storyboard | None = None,
        output_path: Path | None = None,
    ) -> PipelineResult:
        """Ejecuta el pipeline completo y devuelve su resumen.

        Se debe indicar exactamente uno de ``topic`` (genera el guion) o
        ``storyboard`` (reutiliza un guion existente, que igualmente se valida
        contra el catálogo).
        """
        if (topic is None) == (storyboard is None):
            raise PipelineError(
                "Indica exactamente uno de `topic` o `storyboard`.",
                code="PIPELINE_INVALID_INPUT",
            )

        self._emit(
            EventType.job_started,
            "Pipeline iniciado.",
            phase=JobPhase.queued,
        )
        started = time.perf_counter()

        try:
            if storyboard is None:
                assert topic is not None  # garantizado por la validación anterior
                storyboard = await self._run_script(topic)
            else:
                storyboard = await self._validate_storyboard(storyboard)

            storyboard = await self._run_tts(storyboard)
            storyboard = await self._run_transcribe(storyboard)
            output = await self._run_render(storyboard, output_path)

            self._timings["total"] = time.perf_counter() - started
            self._emit(
                EventType.job_completed,
                "Video generado correctamente.",
                phase=JobPhase.completed,
                progress=1.0,
                payload=EventPayload(output_video_path=output),
            )
            return PipelineResult(
                storyboard=storyboard,
                output_video_path=output,
                timings=dict(self._timings),
                oom_retried=self._oom_retried,
                oom_fallback_profile=self._oom_fallback_profile,
                peak_vram_mb=self._peak_vram_mb,
            )
        except LainaError as exc:
            self._handle_failure(exc)
            raise

    # -- Fases ----------------------------------------------------------

    async def _run_script(self, topic: str) -> Storyboard:
        async with self._phase(JobPhase.script):
            storyboard = await self._script_provider.generate(topic=topic)
            self._validate_storyboard_inline(storyboard)
            self._persist_storyboard(storyboard)
        return storyboard

    async def _validate_storyboard(self, storyboard: Storyboard) -> Storyboard:
        async with self._phase(JobPhase.script):
            self._validate_storyboard_inline(storyboard)
            self._persist_storyboard(storyboard)
        return storyboard

    async def _run_tts(self, storyboard: Storyboard) -> Storyboard:
        voice = storyboard.voice
        audio_dir = self._workspace / "audio"
        async with self._phase(JobPhase.tts):
            total = max(1, len(storyboard.scenes))
            for index, scene in enumerate(storyboard.scenes):
                audio = await self._tts_provider.synthesize(
                    scene=scene,
                    voice=voice,
                    output_dir=audio_dir,
                )
                audio = self._normalize_audio_path(audio)
                scene.audio = audio
                scene.actualDurationSec = audio.durationSec
                self._emit_scene(JobPhase.tts, scene, index, total)
        self._persist_storyboard(storyboard)
        return storyboard

    async def _run_transcribe(self, storyboard: Storyboard) -> Storyboard:
        async with self._phase(JobPhase.transcribe):
            total = max(1, len(storyboard.scenes))
            for index, scene in enumerate(storyboard.scenes):
                if scene.audio is None:
                    raise PipelineError(
                        f"La escena '{scene.id}' no tiene audio; ejecuta la fase de voz.",
                        code="TRANSCRIBE_MISSING_AUDIO",
                    )
                if scene.captions:
                    # Caché incremental: ya transcrita, no se rehace.
                    continue
                captions = await self._transcriber.transcribe(audio=scene.audio)
                scene.captions = captions
                self._emit_scene(JobPhase.transcribe, scene, index, total)
        self._persist_storyboard(storyboard)
        return storyboard

    def _normalize_audio_path(self, audio: SceneAudio) -> SceneAudio:
        """Deja ``SceneAudio.path`` relativo al workspace, con ``audio/`` incluido.

        Los proveedores TTS devuelven la ruta relativa a su ``output_dir``
        (``<workspace>/audio``), por lo que sin esta normalización el transcriptor
        o el renderer perdían la subcarpeta ``audio/``. El resultado usa siempre
        separadores ``/`` y es idempotente si la ruta ya es relativa al workspace.
        """
        raw = str(audio.path)
        candidate = Path(raw)
        if candidate.is_absolute():
            try:
                relative = candidate.resolve().relative_to(self._workspace)
            except ValueError:
                return audio.model_copy(update={"path": candidate.resolve().as_posix()})
            relative_path = relative.as_posix()
            return audio.model_copy(update={"path": relative_path})

        normalized = PurePosixPath(raw.replace("\\", "/"))
        parts = [part for part in normalized.parts if part not in ("", ".")]
        if not parts or ".." in parts:
            raise PipelineError(
                f"Ruta de audio inválida para la escena: '{audio.path}'.",
                code="PIPELINE_INVALID_AUDIO_PATH",
            )
        if parts[0] != "audio":
            parts = ["audio", *parts]
        return audio.model_copy(update={"path": "/".join(parts)})

    async def _run_render(
        self, storyboard: Storyboard, output_path: Path | None
    ) -> str:
        resolved_output = (
            Path(output_path) if output_path is not None else self._default_output_path()
        )
        resolved_output.parent.mkdir(parents=True, exist_ok=True)
        async with self._phase(JobPhase.render):
            output = await self._renderer.render(
                storyboard=storyboard, output_path=resolved_output
            )
        self._persist_storyboard(storyboard)
        return output

    # -- Soporte --------------------------------------------------------

    def _default_output_path(self) -> Path:
        return self._workspace / "output" / "video.mp4"

    def _validate_storyboard_inline(self, storyboard: Storyboard) -> None:
        if self._validator is not None:
            self._validator.validate_storyboard(storyboard)

    def _persist_storyboard(self, storyboard: Storyboard) -> None:
        self._workspace.mkdir(parents=True, exist_ok=True)
        target = self._workspace / STORYBOARD_FILENAME
        target.write_text(
            storyboard.model_dump_json(indent=2),
            encoding="utf-8",
        )

    @asynccontextmanager
    async def _phase(self, phase: JobPhase):
        self._emit(
            EventType.job_phase_changed,
            f"Fase iniciada: {phase.value}.",
            phase=phase,
        )
        start = time.perf_counter()
        completed = False
        try:
            yield
            completed = True
        finally:
            # El tiempo y la VRAM se registran siempre, incluso si la fase falla.
            self._timings[phase.value] = time.perf_counter() - start
            self._sample_vram()
        if completed:
            self._emit(
                EventType.job_progress,
                f"Fase completada: {phase.value}.",
                phase=phase,
                progress=PHASE_PROGRESS[phase][1],
            )

    def _emit_scene(
        self, phase: JobPhase, scene: Any, index: int, total: int
    ) -> None:
        progress = PHASE_PROGRESS[phase][0] + (
            PHASE_PROGRESS[phase][1] - PHASE_PROGRESS[phase][0]
        ) * ((index + 1) / total)
        self._emit(
            EventType.job_scene_completed,
            f"Escena '{scene.id}' completada.",
            phase=phase,
            progress=progress,
            scene_id=scene.id,
        )

    def _emit(
        self,
        type_: EventType,
        message: str,
        *,
        phase: JobPhase | None = None,
        progress: float | None = None,
        scene_id: str | None = None,
        payload: EventPayload | None = None,
    ) -> None:
        if self._on_event is None:
            return
        event = Event(
            schema_version="1.0.0",
            event_id=f"evt-{uuid.uuid4().hex[:16]}",
            seq=self._seq,
            timestamp=_now_utc(),
            type=type_,
            message=message,
            phase=EventPhase(phase.value) if phase is not None else None,
            progress=progress,
            scene_id=scene_id,
            payload=payload,
        )
        self._seq += 1
        self._on_event(event)

    def _sample_vram(self) -> None:
        if self._vram_sampler is None:
            return
        value = self._vram_sampler()
        if value is None:
            return
        if self._peak_vram_mb is None or value > self._peak_vram_mb:
            self._peak_vram_mb = value

    def _handle_failure(self, exc: LainaError) -> None:
        if exc.code == "OOM_ERROR":
            self._oom_retried = True
            self._oom_fallback_profile = self._detect_render_fallback()
            self._emit(
                EventType.job_oom_retry,
                "Fallo de GPU/VRAM; el reintento con perfil ligero se agotó.",
                payload=EventPayload(
                    error_code=exc.code,
                    error_message=exc.message,
                    fallback_profile=(
                        self._oom_fallback_profile.phase.value
                        if self._oom_fallback_profile is not None
                        else None
                    ),
                ),
            )
        self._emit(
            EventType.job_failed,
            exc.message,
            payload=EventPayload(error_code=exc.code, error_message=exc.message),
        )

    def _detect_render_fallback(self) -> FallbackProfile | None:
        profile = getattr(self._renderer, "last_fallback_profile", None)
        if isinstance(profile, dict):
            try:
                return FallbackProfile.model_validate(profile)
            except Exception:  # noqa: BLE001 - el perfil es informativo
                return None
        return None


__all__ = [
    "PHASE_PROGRESS",
    "STORYBOARD_FILENAME",
    "Pipeline",
    "PipelineError",
    "PipelineResult",
    "VramSampler",
]

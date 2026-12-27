"""Orquestador del pipeline por fases del motor.

Ejecuta estrictamente en secuencia las fases::

    guion (script) → voz (tts, CPU) → transcripción (subproceso CUDA) → render (Remotion/NVENC)

sin solapar nunca dos tareas pesadas de GPU y con caché incremental por escena
(audio y subtítulos). Depende **exclusivamente** de los protocolos de
``engine/core/interfaces.py``; las implementaciones concretas se inyectan desde
el composition root (``engine/cli.py`` o ``engine/api/dependencies.py``).

Reglas implementadas aquí:

- **Secuencia estricta:** cada fase se espera a que termine la anterior. La voz
  corre en CPU (nunca reserva VRAM), la transcripción se delega en un subproceso
  efímero que termina al acabar y el render usa NVENC; no coexisten dos cargas
  de GPU.
- **Caché incremental:** el storyboard (con audio y subtítulos) se persiste en
  ``<workspace>/storyboard.json`` de forma **atómica** (archivo temporal +
  ``os.replace``) tras cada escena de ``tts``/``transcribe`` y tras cada fase;
  al re-ejecutar, el proveedor de voz reutiliza el WAV por ``contentHash`` y la
  transcripción omite escenas que ya tienen subtítulos.
- **Ejecución parcial:** ``run_phases`` permite ejecutar un subconjunto de fases
  (p. ej. regeneración por escena) respetando la cancelación cooperativa y
  sincronizando ``on_checkpoint`` con SQLite.
- **Eventos:** emite ``job.started``, ``job.phase_changed``, ``job.progress``,
  ``job.scene_completed``, ``job.oom_retry``, ``job.completed`` y ``job.failed``
  conformes a ``contracts/event.schema.json`` a través del callback ``on_event``.
- **OOM:** el reintento único con perfil ligero lo realizan los proveedores
  (``max_oom_retries = 1``); el orquestador detecta el fallo final de VRAM,
  registra ``oom_retried`` y el perfil de fallback (del transcriptor o del
  renderer), y emite ``job.oom_retry`` antes de fallar con código ``OOM_ERROR``.
- **Cancelación cooperativa:** antes de cada fase y de cada escena de
  ``tts``/``transcribe`` se evalúa ``cancel_check()``; si devuelve ``True`` se
  lanza ``JobCancelledError`` (sin emitir ``job.failed``).
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import JobCancelledError, LainaError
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

# Orden canónico de las fases ejecutables del pipeline.
PIPELINE_PHASES: tuple[JobPhase, ...] = (
    JobPhase.script,
    JobPhase.tts,
    JobPhase.transcribe,
    JobPhase.render,
)
_PHASE_ORDER: dict[JobPhase, int] = {
    phase: index for index, phase in enumerate(PIPELINE_PHASES)
}

STORYBOARD_FILENAME = "storyboard.json"

# Muestreador opcional de VRAM (MB usados) para el informe de Fase 1.
VramSampler = Callable[[], float | None]

# Callback de checkpoint: el worker lo usa para sincronizar SQLite.
CheckpointCallback = Callable[[Storyboard, JobPhase, float], None]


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
        job_id: str | None = None,
        project_id: str | None = None,
        cancel_check: Callable[[], bool] | None = None,
        on_checkpoint: CheckpointCallback | None = None,
    ) -> None:
        self._script_provider = script_provider
        self._tts_provider = tts_provider
        self._transcriber = transcriber
        self._renderer = renderer
        self._workspace = Path(workspace).expanduser().resolve()
        self._validator = validator
        self._on_event = on_event
        self._vram_sampler = vram_sampler

        # Contexto opcional de trabajo (para eventos y sincronización con SQLite).
        self._job_id = job_id
        self._project_id = project_id
        self._cancel_check = cancel_check
        self._on_checkpoint = on_checkpoint

        self._seq = 0
        self._timings: dict[str, float] = {}
        self._peak_vram_mb: float | None = None
        self._oom_retried = False
        self._oom_fallback_profile: FallbackProfile | None = None
        self._current_phase: JobPhase | None = None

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
        contra el catálogo). Mantiene la firma pública original para ``cli.py``
        y ``test_pipeline.py``.
        """
        if (topic is None) == (storyboard is None):
            raise PipelineError(
                "Indica exactamente uno de `topic` o `storyboard`.",
                code="PIPELINE_INVALID_INPUT",
            )
        return await self.run_phases(
            PIPELINE_PHASES,
            topic=topic,
            storyboard=storyboard,
            output_path=output_path,
        )

    async def run_phases(
        self,
        phases: Sequence[JobPhase],
        *,
        topic: str | None = None,
        storyboard: Storyboard | None = None,
        scene_ids: Sequence[str] | None = None,
        output_path: Path | None = None,
        force_scene_steps: Sequence[str] | None = None,
    ) -> PipelineResult:
        """Ejecuta exclusivamente las fases solicitadas, en orden estricto.

        - ``script``: genera el guion a partir de ``topic`` o valida el
          ``storyboard`` proporcionado.
        - ``tts``/``transcribe``: procesan solo las escenas de ``scene_ids`` si
          se indica (regeneración parcial), dejando intacta la caché del resto.
        - ``render``: compone el MP4 en ``output_path``.
        - ``force_scene_steps``: pasos cuyos artefactos se invalidan en las
          escenas listadas antes de re-ejecutar (``tts`` limpia audio + captions,
          ``transcribe`` limpia captions).
        - Evalúa ``cancel_check()`` antes de cada fase y de cada escena; si
          devuelve ``True`` lanza ``JobCancelledError``.
        """
        requested = self._normalize_phases(phases)
        if JobPhase.script in requested:
            if topic is None and storyboard is None:
                raise PipelineError(
                    "La fase `script` requiere `topic` o `storyboard`.",
                    code="PIPELINE_INVALID_INPUT",
                )
        elif storyboard is None:
            raise PipelineError(
                "Las fases solicitadas requieren un `storyboard` existente.",
                code="PIPELINE_INVALID_INPUT",
            )

        current = storyboard
        if current is not None and scene_ids is not None:
            current = self._invalidate_scenes(current, scene_ids, force_scene_steps)

        self._emit(
            EventType.job_started,
            "Pipeline iniciado.",
            phase=JobPhase.queued,
        )
        started = time.perf_counter()
        output_video_path = ""

        try:
            for phase in requested:
                self._check_cancelled()
                if phase is JobPhase.script:
                    if topic is not None:
                        current = await self._run_script(topic)
                    else:
                        current = await self._validate_storyboard(current)
                elif phase is JobPhase.tts:
                    current = await self._run_tts(current, scene_ids)
                elif phase is JobPhase.transcribe:
                    current = await self._run_transcribe(current, scene_ids)
                elif phase is JobPhase.render:
                    output_video_path = await self._run_render(current, output_path)

            self._timings["total"] = time.perf_counter() - started
            self._emit(
                EventType.job_completed,
                "Video generado correctamente.",
                phase=JobPhase.completed,
                progress=1.0,
                payload=EventPayload(output_video_path=output_video_path or None),
            )
            return PipelineResult(
                storyboard=current,
                output_video_path=output_video_path,
                timings=dict(self._timings),
                oom_retried=self._oom_retried,
                oom_fallback_profile=self._oom_fallback_profile,
                peak_vram_mb=self._peak_vram_mb,
            )
        except JobCancelledError:
            # No emite ``job.failed``: la cancelación la resuelve el worker.
            raise
        except LainaError as exc:
            self._handle_failure(exc)
            raise

    # -- Estado observable para el worker --------------------------------

    @property
    def oom_retried(self) -> bool:
        """Indica si se agotó el reintento único con perfil ligero."""
        return self._oom_retried

    @property
    def oom_fallback_profile(self) -> FallbackProfile | None:
        """Perfil ligero aplicado tras un fallo de GPU/VRAM (o ``None``)."""
        return self._oom_fallback_profile

    @property
    def current_phase(self) -> JobPhase | None:
        """Última fase iniciada (útil para reportar el ``phase`` de un error)."""
        return self._current_phase

    # -- Fases ----------------------------------------------------------

    async def _run_script(self, topic: str) -> Storyboard:
        async with self._phase(JobPhase.script):
            storyboard = await self._script_provider.generate(topic=topic)
            self._validate_storyboard_inline(storyboard)
            self._checkpoint(
                storyboard, JobPhase.script, PHASE_PROGRESS[JobPhase.script][1]
            )
        return storyboard

    async def _validate_storyboard(self, storyboard: Storyboard) -> Storyboard:
        async with self._phase(JobPhase.script):
            self._validate_storyboard_inline(storyboard)
            self._checkpoint(
                storyboard, JobPhase.script, PHASE_PROGRESS[JobPhase.script][1]
            )
        return storyboard

    async def _run_tts(
        self, storyboard: Storyboard, scene_ids: Sequence[str] | None
    ) -> Storyboard:
        voice = storyboard.voice
        audio_dir = self._workspace / "audio"
        wanted = set(scene_ids) if scene_ids is not None else None
        async with self._phase(JobPhase.tts):
            total = max(1, len(storyboard.scenes))
            for index, scene in enumerate(storyboard.scenes):
                if wanted is not None and scene.id not in wanted:
                    continue
                self._check_cancelled()
                audio = await self._tts_provider.synthesize(
                    scene=scene,
                    voice=voice,
                    output_dir=audio_dir,
                )
                audio = self._normalize_audio_path(audio)
                scene.audio = audio
                scene.actualDurationSec = audio.durationSec
                self._emit_scene(JobPhase.tts, scene, index, total)
                self._checkpoint(
                    storyboard,
                    JobPhase.tts,
                    self._scene_progress(JobPhase.tts, index, total),
                )
        return storyboard

    async def _run_transcribe(
        self, storyboard: Storyboard, scene_ids: Sequence[str] | None
    ) -> Storyboard:
        wanted = set(scene_ids) if scene_ids is not None else None
        async with self._phase(JobPhase.transcribe):
            total = max(1, len(storyboard.scenes))
            for index, scene in enumerate(storyboard.scenes):
                if wanted is not None and scene.id not in wanted:
                    continue
                self._check_cancelled()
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
                self._checkpoint(
                    storyboard,
                    JobPhase.transcribe,
                    self._scene_progress(JobPhase.transcribe, index, total),
                )
        return storyboard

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
        self._checkpoint(
            storyboard, JobPhase.render, PHASE_PROGRESS[JobPhase.render][1]
        )
        return output

    # -- Soporte --------------------------------------------------------

    def _default_output_path(self) -> Path:
        return self._workspace / "output" / "video.mp4"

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

    def _normalize_phases(self, phases: Sequence[JobPhase]) -> list[JobPhase]:
        """Deduped, valida y ordena las fases según el orden canónico."""
        result: list[JobPhase] = []
        for phase in phases:
            resolved = phase if isinstance(phase, JobPhase) else JobPhase(str(phase))
            if resolved in _PHASE_ORDER and resolved not in result:
                result.append(resolved)
        result.sort(key=lambda item: _PHASE_ORDER[item])
        return result

    def _invalidate_scenes(
        self,
        storyboard: Storyboard,
        scene_ids: Sequence[str],
        force_scene_steps: Sequence[str] | None,
    ) -> Storyboard:
        """Limpia artefactos de las escenas listadas según ``force_scene_steps``."""
        steps = set(force_scene_steps or ())
        ids = set(scene_ids or ())
        if not ids:
            return storyboard
        for scene in storyboard.scenes:
            if scene.id not in ids:
                continue
            if "tts" in steps:
                scene.audio = None
                scene.actualDurationSec = None
                scene.captions = []
            elif "transcribe" in steps:
                scene.captions = []
        return storyboard

    def _scene_progress(self, phase: JobPhase, index: int, total: int) -> float:
        return PHASE_PROGRESS[phase][0] + (
            PHASE_PROGRESS[phase][1] - PHASE_PROGRESS[phase][0]
        ) * ((index + 1) / total)

    def _validate_storyboard_inline(self, storyboard: Storyboard) -> None:
        if self._validator is not None:
            self._validator.validate_storyboard(storyboard)

    def _checkpoint(
        self, storyboard: Storyboard, phase: JobPhase, progress: float
    ) -> None:
        """Persiste el storyboard de forma atómica y notifica al worker."""
        self._persist_storyboard(storyboard)
        if self._on_checkpoint is not None:
            self._on_checkpoint(storyboard, phase, progress)

    def _check_cancelled(self) -> None:
        if self._cancel_check is not None and self._cancel_check():
            raise JobCancelledError("Trabajo cancelado.")

    def _persist_storyboard(self, storyboard: Storyboard) -> None:
        self._workspace.mkdir(parents=True, exist_ok=True)
        target = self._workspace / STORYBOARD_FILENAME
        tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        tmp.write_text(
            storyboard.model_dump_json(indent=2),
            encoding="utf-8",
        )
        os.replace(tmp, target)

    @asynccontextmanager
    async def _phase(self, phase: JobPhase):
        self._current_phase = phase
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
        self._emit(
            EventType.job_scene_completed,
            f"Escena '{scene.id}' completada.",
            phase=phase,
            progress=self._scene_progress(phase, index, total),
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
            job_id=self._job_id,
            project_id=self._project_id,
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
            self._oom_fallback_profile = self._detect_fallback_profile()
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

    def _detect_fallback_profile(self) -> FallbackProfile | None:
        """Inspecciona ``last_fallback_profile`` del transcriptor y del renderer."""
        for provider in (self._transcriber, self._renderer):
            profile = getattr(provider, "last_fallback_profile", None)
            if profile is None:
                continue
            if isinstance(profile, FallbackProfile):
                return profile
            if isinstance(profile, dict):
                try:
                    return FallbackProfile.model_validate(profile)
                except Exception:  # noqa: BLE001 - el perfil es informativo
                    continue
        return None


__all__ = [
    "PHASE_PROGRESS",
    "PIPELINE_PHASES",
    "STORYBOARD_FILENAME",
    "CheckpointCallback",
    "Pipeline",
    "PipelineError",
    "PipelineResult",
    "VramSampler",
]

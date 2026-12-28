"""Proveedor TTS local con Kokoro ONNX ejecutado exclusivamente en CPU.

``KokoroTTSProvider`` implementa el protocolo ``TTSProvider`` de
``engine/core/interfaces.py``. Lee los nombres de archivo de modelo, el idioma
de fonemización y la voz seleccionada de ``presets/voices.json``, resuelve el
directorio de modelos desde ``LAINA_MODELS_DIR`` (vía ``Settings``) y nunca fija
rutas absolutas en código.

Reglas clave:

- **Solo CPU:** la sesión de ``onnxruntime`` se crea siempre con
  ``providers=["CPUExecutionProvider"]`` y se verifica que no quede activo
  ningún proveedor de GPU (la fase de voz no debe reservar VRAM).
- **WAV 24 kHz por escena:** se escribe un WAV PCM 16-bit mono a 24 000 Hz y se
  mide su duración exacta leyendo el archivo generado.
- **Caché incremental:** el nombre del archivo incluye el ``contentHash``
  calculado con ``engine.core.hashing.hash_audio``; si la escena o el WAV
  existente ya corresponden al mismo hash, se reutiliza sin volver a sintetizar.
"""

from __future__ import annotations

import asyncio
import json
import os
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.config import Settings
from engine.core.errors import LainaError
from engine.core.hashing import hash_audio
from engine.core.models.storyboard import Scene, SceneAudio, VoiceConfig
from engine.paths import resources_root

SAMPLE_RATE = 24_000
DEFAULT_MODEL_FILE = "kokoro-v1.0.onnx"
DEFAULT_VOICES_FILE = "voices-v1.0.bin"
DEFAULT_LANGUAGE = "es"
MIN_SCENE_AUDIO_SEC = 0.1
MAX_SCENE_AUDIO_SEC = 60.0


class TTSError(LainaError):
    """Error de dominio de los proveedores de síntesis de voz."""

    code = "TTS_ERROR"


class KokoroTTSError(TTSError):
    """Error específico del proveedor local Kokoro."""

    code = "TTS_KOKORO_ERROR"


class TTSSynthesisError(TTSError):
    """Error de dominio al generar o medir el audio de una escena."""

    code = "TTS_SYNTHESIS_ERROR"


def default_presets_path() -> Path:
    """Ruta de ``presets/voices.json`` dentro de la raíz de recursos."""
    return resources_root() / "presets" / "voices.json"


def provider_value(provider: object) -> str:
    """Devuelve el identificador de proveedor como texto (soporta StrEnum)."""
    value = getattr(provider, "value", None)
    return str(value) if value is not None else str(provider)


def compute_content_hash(*, scene: Scene, voice: VoiceConfig) -> str:
    """Hash SHA-256 de ``(narration, provider, voiceId, speed)`` para la escena."""
    return hash_audio(
        narration=scene.narration,
        provider=provider_value(voice.provider),
        voice_id=voice.voiceId,
        speed=voice.speed,
    )


def cache_filename(*, scene_id: str, content_hash: str) -> str:
    """Nombre determinista y seguro del WAV asociado a una escena y su hash."""
    return f"{scene_id}-{content_hash[:16]}.wav"


def measure_wav(path: Path) -> tuple[int, float]:
    """Mide frecuencia de muestreo y duración exacta de un WAV mono PCM."""
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            sample_rate = wav.getframerate()
            frames = wav.getnframes()
            sample_width = wav.getsampwidth()
    except (OSError, wave.Error, EOFError) as exc:
        raise TTSSynthesisError(
            f"No se pudo leer el WAV {path}: {exc}",
            code="TTS_INVALID_AUDIO",
        ) from exc

    if channels != 1:
        raise TTSSynthesisError(
            f"El WAV {path.name} debe ser mono (canales={channels}).",
            code="TTS_INVALID_AUDIO",
        )
    if sample_width != 2:
        raise TTSSynthesisError(
            f"El WAV {path.name} debe ser PCM 16-bit (sampwidth={sample_width}).",
            code="TTS_INVALID_AUDIO",
        )
    if sample_rate <= 0 or frames <= 0:
        raise TTSSynthesisError(
            f"El WAV {path.name} está vacío o tiene una frecuencia inválida "
            f"(sampleRate={sample_rate}, frames={frames}).",
            code="TTS_INVALID_AUDIO",
        )
    return int(sample_rate), float(frames) / float(sample_rate)


def write_wav_pcm16(path: Path, samples: Any, sample_rate: int = SAMPLE_RATE) -> None:
    """Escribe un WAV PCM 16-bit mono de forma atómica (archivo temporal + replace)."""
    import numpy as np

    arr = np.asarray(samples, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        raise TTSSynthesisError(
            "El motor TTS devolvió una señal de audio vacía.",
            code="TTS_INVALID_AUDIO",
        )
    arr = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=-1.0)
    arr = np.clip(arr, -1.0, 1.0)
    pcm = np.clip(np.rint(arr * 32767.0), -32768, 32767).astype("<i2")

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f"{path.name}.tmp")
    try:
        with wave.open(str(tmp_path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(int(sample_rate))
            wav.writeframes(pcm.tobytes())
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _relative_to_output(path: Path, output_dir: Path) -> str:
    try:
        return path.relative_to(output_dir).as_posix()
    except ValueError:
        try:
            return path.resolve().relative_to(output_dir.resolve()).as_posix()
        except ValueError:
            return path.as_posix()


def build_scene_audio(
    *,
    path: Path,
    output_dir: Path,
    content_hash: str,
    sample_rate: int,
    duration_sec: float,
    relative_path: str | None = None,
) -> SceneAudio:
    """Construye y valida ``SceneAudio`` contra el contrato del storyboard."""
    if int(sample_rate) != SAMPLE_RATE:
        raise TTSSynthesisError(
            f"El WAV {path.name} quedó a {sample_rate} Hz en lugar de "
            f"{SAMPLE_RATE} Hz.",
            code="TTS_INVALID_AUDIO",
        )
    if not MIN_SCENE_AUDIO_SEC <= duration_sec <= MAX_SCENE_AUDIO_SEC:
        raise TTSSynthesisError(
            f"El WAV {path.name} dura {duration_sec:.3f} s, fuera del rango "
            f"permitido de {MIN_SCENE_AUDIO_SEC:.1f}–{MAX_SCENE_AUDIO_SEC:.0f} s.",
            code="TTS_AUDIO_OUT_OF_RANGE",
        )
    resolved_relative = (
        relative_path if relative_path is not None else _relative_to_output(path, output_dir)
    )
    return SceneAudio(
        path=resolved_relative,
        sampleRate=int(sample_rate),
        durationSec=duration_sec,
        contentHash=content_hash,
    )


def find_cached_audio(
    *,
    scene: Scene,
    output_dir: Path,
    content_hash: str,
) -> SceneAudio | None:
    """Devuelve ``SceneAudio`` si ya existe un WAV válido para el mismo hash.

    Se consideran dos ubicaciones: la ruta registrada en ``scene.audio`` (solo
    si su ``contentHash`` coincide) y el nombre determinista
    ``<sceneId>-<hash16>.wav`` dentro de ``output_dir``.
    """
    candidates: list[tuple[Path, str | None]] = []

    existing = scene.audio
    if existing is not None and existing.contentHash == content_hash:
        existing_path = Path(existing.path)
        if existing_path.is_absolute():
            candidates.append((existing_path, existing.path))
        else:
            candidates.append((output_dir / existing_path, existing.path))

    deterministic = output_dir / cache_filename(
        scene_id=scene.id, content_hash=content_hash
    )
    candidates.append((deterministic, None))

    seen: set[Path] = set()
    for candidate, preferred_relative in candidates:
        try:
            key = candidate.resolve()
        except OSError:
            key = candidate
        if key in seen:
            continue
        seen.add(key)
        if not candidate.is_file():
            continue
        try:
            sample_rate, duration = measure_wav(candidate)
            return build_scene_audio(
                path=candidate,
                output_dir=output_dir,
                content_hash=content_hash,
                sample_rate=sample_rate,
                duration_sec=duration,
                relative_path=preferred_relative,
            )
        except TTSError:
            # Un WAV huérfano o corrupto no debe bloquear la regeneración.
            continue
    return None


def attach_audio_to_scene(scene: Scene, audio: SceneAudio) -> None:
    """Refleja el audio medido y ``actualDurationSec`` en la escena de entrada."""
    scene.audio = audio
    scene.actualDurationSec = audio.durationSec


def load_default_voice_config(presets_path: str | Path | None = None) -> VoiceConfig:
    """Lee la voz seleccionada en ``presets/voices.json`` (``selected``)."""
    path = Path(presets_path) if presets_path is not None else default_presets_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise KokoroTTSError(
            f"No se pudo leer la configuración de voces en {path}: {exc}",
            code="TTS_CONFIG_ERROR",
        ) from exc
    selected = data.get("selected") or {}
    try:
        return VoiceConfig.model_validate(
            {
                "provider": selected.get("provider", "kokoro"),
                "voiceId": selected.get("voiceId", "em_santa"),
                "speed": float(selected.get("speed", 1.0)),
            }
        )
    except Exception as exc:
        raise KokoroTTSError(
            f"La voz seleccionada en {path} no es válida: {exc}",
            code="TTS_CONFIG_ERROR",
        ) from exc


class KokoroTTSProvider:
    """Sintetiza locución en español con ``kokoro-onnx`` en CPU."""

    provider_id = "kokoro"

    def __init__(
        self,
        *,
        models_dir: str | Path | None = None,
        presets_path: str | Path | None = None,
        settings: Settings | None = None,
        model_file: str | None = None,
        voices_file: str | None = None,
        kokoro: Any | None = None,
        engine_factory: Callable[[Path, Path], Any] | None = None,
    ) -> None:
        cfg = settings if settings is not None else Settings()
        if models_dir is not None and str(models_dir).strip():
            self._models_dir = Path(models_dir)
        else:
            self._models_dir = cfg.effective_models_dir

        self._presets_path = (
            Path(presets_path) if presets_path is not None else default_presets_path()
        )
        presets = self._read_presets(self._presets_path)
        kokoro_cfg = presets.get("kokoro") or {}

        self._model_file = str(model_file or kokoro_cfg.get("model_file") or DEFAULT_MODEL_FILE)
        self._voices_file = str(voices_file or kokoro_cfg.get("voices_file") or DEFAULT_VOICES_FILE)
        self._language = str(kokoro_cfg.get("language") or DEFAULT_LANGUAGE)
        self._preset_sample_rate = int(kokoro_cfg.get("sample_rate") or SAMPLE_RATE)
        if self._preset_sample_rate != SAMPLE_RATE:
            raise KokoroTTSError(
                f"presets/voices.json exige {SAMPLE_RATE} Hz para Kokoro, no "
                f"{self._preset_sample_rate} Hz.",
                code="TTS_CONFIG_ERROR",
            )

        voice_blending = presets.get("voice_blending") or {}
        self._blending_profiles: dict[str, dict[str, Any]] = dict(
            voice_blending.get("profiles") or {}
        )
        self._default_voice = self._resolve_default_voice(presets)

        self._kokoro = kokoro
        self._engine_factory = engine_factory
        self._active_providers: list[str] | None = None

    @staticmethod
    def _read_presets(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise KokoroTTSError(
                f"No se pudo leer {path}: {exc}",
                code="TTS_CONFIG_ERROR",
            ) from exc
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _resolve_default_voice(presets: dict[str, Any]) -> VoiceConfig | None:
        selected = presets.get("selected")
        if not isinstance(selected, dict) or not selected.get("voiceId"):
            return None
        try:
            return VoiceConfig.model_validate(
                {
                    "provider": selected.get("provider", "kokoro"),
                    "voiceId": selected["voiceId"],
                    "speed": float(selected.get("speed", 1.0)),
                }
            )
        except Exception:
            return None

    @property
    def models_dir(self) -> Path:
        return self._models_dir

    @property
    def model_path(self) -> Path:
        return self._models_dir / self._model_file

    @property
    def voices_path(self) -> Path:
        return self._models_dir / self._voices_file

    @property
    def language(self) -> str:
        return self._language

    @property
    def default_voice(self) -> VoiceConfig | None:
        """Voz seleccionada cargada de ``presets/voices.json``."""
        return self._default_voice

    @property
    def active_providers(self) -> list[str] | None:
        """Proveedores ONNX activos de la sesión cargada (debe ser solo CPU)."""
        return list(self._active_providers) if self._active_providers is not None else None

    def _ensure_engine(self) -> Any:
        if self._kokoro is not None:
            return self._kokoro

        if self._engine_factory is not None:
            self._kokoro = self._engine_factory(self.model_path, self.voices_path)
            return self._kokoro

        missing = [
            path
            for path in (self.model_path, self.voices_path)
            if not path.is_file()
        ]
        if missing:
            names = ", ".join(path.name for path in missing)
            if not self._models_dir.is_dir():
                message = (
                    f"El directorio de modelos de Kokoro no existe: {self._models_dir}. "
                    f"Define LAINA_MODELS_DIR apuntando al directorio que contiene "
                    f"{self._model_file} y {self._voices_file}."
                )
            else:
                message = (
                    f"Faltan archivos de modelo de Kokoro en {self._models_dir}: {names}. "
                    f"Descárgalos o revisa LAINA_MODELS_DIR (se requieren "
                    f"{self._model_file} y {self._voices_file})."
                )
            raise KokoroTTSError(
                message,
                code="TTS_MODEL_MISSING",
                details=f"models_dir={self._models_dir}",
            )

        self._kokoro = self._load_engine_cpu(self.model_path, self.voices_path)
        return self._kokoro

    def _load_engine_cpu(self, model_path: Path, voices_path: Path) -> Any:
        """Carga Kokoro forzando una sesión ONNX limitada a CPU."""
        try:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro
        except ImportError as exc:
            raise KokoroTTSError(
                "Falta instalar las dependencias de Kokoro (kokoro-onnx / onnxruntime). "
                "Ejecuta `uv sync` en engine/.",
                code="TTS_CONFIG_ERROR",
            ) from exc

        available = ort.get_available_providers()
        if "CPUExecutionProvider" not in available:
            raise KokoroTTSError(
                "onnxruntime no expone CPUExecutionProvider "
                f"(proveedores disponibles: {available}).",
                code="TTS_CONFIG_ERROR",
            )

        try:
            # Forzamos CPU aunque exista onnxruntime-gpu: la fase de voz no debe
            # reservar VRAM (regla de arquitectura: voz en CPU).
            session = ort.InferenceSession(
                str(model_path),
                providers=["CPUExecutionProvider"],
            )
            active = list(session.get_providers())
            if active != ["CPUExecutionProvider"]:
                raise KokoroTTSError(
                    "La sesión ONNX de Kokoro no quedó limitada a CPU "
                    f"(proveedores activos: {active}).",
                    code="TTS_CONFIG_ERROR",
                )
            self._active_providers = active
            return Kokoro.from_session(session, str(voices_path))
        except TTSError:
            raise
        except Exception as exc:
            raise KokoroTTSError(
                f"No se pudo cargar el modelo de Kokoro ({model_path.name}): "
                f"{type(exc).__name__}: {exc}",
                code="TTS_MODEL_LOAD_ERROR",
            ) from exc

    def _resolve_voice_arg(self, engine: Any, voice_id: str) -> Any:
        profile = self._blending_profiles.get(voice_id)
        if isinstance(profile, dict):
            return self._blend_voice(engine, voice_id, profile)

        get_voices = getattr(engine, "get_voices", None)
        if callable(get_voices):
            try:
                available = set(get_voices())
            except Exception:
                available = None
            if available and voice_id not in available:
                raise KokoroTTSError(
                    f"La voz '{voice_id}' no está disponible en "
                    f"{self.voices_path.name}.",
                    code="TTS_VOICE_NOT_FOUND",
                )
        return voice_id

    @staticmethod
    def _blend_voice(engine: Any, voice_id: str, profile: dict[str, Any]) -> Any:
        import numpy as np

        components = profile.get("components") or []
        if not components:
            raise KokoroTTSError(
                f"El perfil de voz '{voice_id}' no define componentes.",
                code="TTS_CONFIG_ERROR",
            )
        total_weight = sum(float(comp.get("weight", 0.0)) for comp in components)
        if abs(total_weight - 1.0) > 0.01:
            raise KokoroTTSError(
                f"Los pesos del perfil de voz '{voice_id}' deben sumar 1.0 "
                f"(suman {total_weight:.3f}).",
                code="TTS_CONFIG_ERROR",
            )
        get_voice_style = getattr(engine, "get_voice_style", None)
        if not callable(get_voice_style):
            raise KokoroTTSError(
                "El motor Kokoro no soporta voice blending (get_voice_style).",
                code="TTS_CONFIG_ERROR",
            )
        blended = None
        for comp in components:
            name = str(comp["voice"])
            weight = float(comp["weight"])
            style = np.asarray(get_voice_style(name), dtype=np.float32)
            if blended is None:
                blended = style * weight
            else:
                if style.shape != blended.shape:
                    raise KokoroTTSError(
                        f"Forma incompatible al mezclar la voz '{name}'.",
                        code="TTS_CONFIG_ERROR",
                    )
                blended = blended + style * weight
        return blended

    async def synthesize(
        self,
        *,
        scene: Scene,
        voice: VoiceConfig,
        output_dir: Path,
    ) -> SceneAudio:
        """Sintetiza la escena en un WAV 24 kHz o reutiliza la caché por hash."""
        if provider_value(voice.provider) != self.provider_id:
            raise KokoroTTSError(
                "KokoroTTSProvider solo admite VoiceConfig.provider='kokoro' "
                f"(recibido '{provider_value(voice.provider)}').",
                code="TTS_PROVIDER_MISMATCH",
            )

        output_dir = Path(output_dir)
        content_hash = compute_content_hash(scene=scene, voice=voice)

        cached = find_cached_audio(
            scene=scene, output_dir=output_dir, content_hash=content_hash
        )
        if cached is not None:
            attach_audio_to_scene(scene, cached)
            return cached

        engine = self._ensure_engine()
        voice_arg = self._resolve_voice_arg(engine, voice.voiceId)

        try:
            audio, sample_rate = await asyncio.to_thread(
                engine.create,
                scene.narration,
                voice=voice_arg,
                speed=voice.speed,
                lang=self._language,
            )
        except TTSError:
            raise
        except Exception as exc:
            raise KokoroTTSError(
                f"Kokoro falló al sintetizar la escena '{scene.id}': "
                f"{type(exc).__name__}: {exc}",
                code="TTS_SYNTHESIS_ERROR",
            ) from exc

        if int(sample_rate) != SAMPLE_RATE:
            raise KokoroTTSError(
                f"Kokoro devolvió {sample_rate} Hz en lugar de {SAMPLE_RATE} Hz.",
                code="TTS_INVALID_AUDIO",
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / cache_filename(
            scene_id=scene.id, content_hash=content_hash
        )
        await asyncio.to_thread(write_wav_pcm16, target, audio, SAMPLE_RATE)
        measured_rate, duration = measure_wav(target)
        scene_audio = build_scene_audio(
            path=target,
            output_dir=output_dir,
            content_hash=content_hash,
            sample_rate=measured_rate,
            duration_sec=duration,
        )
        attach_audio_to_scene(scene, scene_audio)
        return scene_audio


__all__ = [
    "KokoroTTSError",
    "KokoroTTSProvider",
    "SAMPLE_RATE",
    "TTSError",
    "TTSSynthesisError",
    "attach_audio_to_scene",
    "build_scene_audio",
    "cache_filename",
    "compute_content_hash",
    "default_presets_path",
    "find_cached_audio",
    "load_default_voice_config",
    "measure_wav",
    "provider_value",
    "write_wav_pcm16",
]

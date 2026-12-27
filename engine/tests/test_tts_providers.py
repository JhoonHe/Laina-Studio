"""Pruebas de ``KokoroTTSProvider`` y ``EdgeTTSProvider`` (sin red ni GPU)."""

from __future__ import annotations

import asyncio
import io
import re
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf

from engine.core.hashing import hash_audio
from engine.core.models.storyboard import Scene, VoiceConfig
from engine.providers.script_mock import MockScriptProvider
from engine.providers.tts_edge import EdgeTTSProvider, speed_to_edge_rate
from engine.providers.tts_kokoro import (
    KokoroTTSError,
    KokoroTTSProvider,
    TTSError,
    measure_wav,
)

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def scene() -> Scene:
    storyboard = run(MockScriptProvider().generate(topic="Cómo ahorrar energía en casa"))
    return storyboard.scenes[0].model_copy(deep=True)


def kokoro_voice(voice_id: str = "em_santa", speed: float = 1.0) -> VoiceConfig:
    return VoiceConfig(provider="kokoro", voiceId=voice_id, speed=speed)


def edge_voice(voice_id: str = "es-CO-SalomeNeural", speed: float = 1.0) -> VoiceConfig:
    return VoiceConfig(provider="edge_tts", voiceId=voice_id, speed=speed)


class FakeKokoroEngine:
    """Motor Kokoro falso con señal determinista y contador de llamadas."""

    def __init__(self, *, seconds: float = 0.5, sample_rate: int = 24_000) -> None:
        self.seconds = seconds
        self.sample_rate = sample_rate
        self.calls: list[dict[str, Any]] = []

    def get_voices(self) -> list[str]:
        return ["ef_dora", "em_alex", "em_santa"]

    def get_voice_style(self, name: str) -> np.ndarray:
        return np.ones((4,), dtype=np.float32) * {"em_santa": 1.0, "em_alex": 2.0, "ef_dora": 3.0}[name]

    def create(self, text: str, *, voice: Any, speed: float, lang: str) -> tuple[np.ndarray, int]:
        self.calls.append(
            {
                "text": text,
                "voice": voice.copy() if isinstance(voice, np.ndarray) else voice,
                "speed": speed,
                "lang": lang,
            }
        )
        frames = int(round(self.sample_rate * self.seconds))
        t = np.arange(frames, dtype=np.float32) / float(self.sample_rate)
        samples = (0.1 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
        return samples, self.sample_rate


def make_wav_bytes(
    *, sample_rate: int = 24_000, seconds: float = 0.5, channels: int = 1
) -> bytes:
    frames = int(round(sample_rate * seconds))
    t = np.arange(frames, dtype=np.float32) / float(sample_rate)
    mono = (0.1 * np.sin(2.0 * np.pi * 330.0 * t)).astype(np.float32)
    data = np.column_stack([mono] * channels) if channels > 1 else mono
    buffer = io.BytesIO()
    sf.write(buffer, data, sample_rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


# -- KokoroTTSProvider -------------------------------------------------


def test_kokoro_generates_24khz_wav_and_measures_exact_duration(
    tmp_path: Path, scene: Scene
) -> None:
    engine = FakeKokoroEngine(seconds=1.25)
    provider = KokoroTTSProvider(kokoro=engine)

    audio = run(
        provider.synthesize(
            scene=scene,
            voice=kokoro_voice(),
            output_dir=tmp_path,
        )
    )

    wav_path = tmp_path / audio.path
    assert wav_path.is_file()
    assert audio.sampleRate == 24_000
    assert audio.durationSec == pytest.approx(1.25, abs=1e-9)
    assert scene.actualDurationSec == pytest.approx(1.25, abs=1e-9)
    assert scene.audio == audio
    assert SHA256_RE.match(audio.contentHash)
    assert audio.contentHash == hash_audio(
        narration=scene.narration,
        provider="kokoro",
        voice_id="em_santa",
        speed=1.0,
    )

    # El archivo es WAV PCM16 mono a 24 kHz y su medición coincide.
    with wave.open(str(wav_path), "rb") as wav:
        assert wav.getframerate() == 24_000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getnframes() == 30_000
    assert measure_wav(wav_path) == (24_000, pytest.approx(1.25, abs=1e-9))

    assert len(engine.calls) == 1
    assert engine.calls[0]["voice"] == "em_santa"
    assert engine.calls[0]["lang"] == "es"
    assert engine.calls[0]["text"] == scene.narration


def test_kokoro_cache_hit_reuses_wav_when_scene_hash_is_unchanged(
    tmp_path: Path, scene: Scene
) -> None:
    engine = FakeKokoroEngine(seconds=0.5)
    provider = KokoroTTSProvider(kokoro=engine)
    voice = kokoro_voice()

    first = run(provider.synthesize(scene=scene, voice=voice, output_dir=tmp_path))
    first_mtime = (tmp_path / first.path).stat().st_mtime_ns

    # Repetir exactamente la misma escena no vuelve a sintetizar.
    second = run(provider.synthesize(scene=scene, voice=voice, output_dir=tmp_path))
    assert len(engine.calls) == 1
    assert second == first
    assert (tmp_path / first.path).stat().st_mtime_ns == first_mtime

    # Incluso con una escena nueva sin scene.audio, se reutiliza por hash.
    fresh_scene = scene.model_copy(deep=True)
    fresh_scene.audio = None
    fresh_scene.actualDurationSec = None
    third = run(provider.synthesize(scene=fresh_scene, voice=voice, output_dir=tmp_path))
    assert len(engine.calls) == 1
    assert third == first

    # Cambiar la locución invalida la caché y genera otro WAV.
    changed_scene = scene.model_copy(deep=True)
    changed_scene.narration = "Una locución completamente distinta para la escena."
    changed = run(provider.synthesize(scene=changed_scene, voice=voice, output_dir=tmp_path))
    assert len(engine.calls) == 2
    assert changed.contentHash != first.contentHash
    assert changed.path != first.path
    assert (tmp_path / changed.path).is_file()


def test_kokoro_cache_keys_on_speed_and_voice(tmp_path: Path, scene: Scene) -> None:
    engine = FakeKokoroEngine(seconds=0.5)
    provider = KokoroTTSProvider(kokoro=engine)
    base = run(
        provider.synthesize(
            scene=scene.model_copy(deep=True),
            voice=kokoro_voice(speed=1.0),
            output_dir=tmp_path,
        )
    )
    faster = run(
        provider.synthesize(
            scene=scene.model_copy(deep=True),
            voice=kokoro_voice(speed=1.25),
            output_dir=tmp_path,
        )
    )
    other_voice = run(
        provider.synthesize(
            scene=scene.model_copy(deep=True),
            voice=kokoro_voice(voice_id="ef_dora"),
            output_dir=tmp_path,
        )
    )

    assert len(engine.calls) == 3
    assert len({base.contentHash, faster.contentHash, other_voice.contentHash}) == 3


def test_kokoro_fails_clearly_when_models_are_missing(
    tmp_path: Path, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAINA_MODELS_DIR", str(tmp_path / "modelos-vacios"))
    provider = KokoroTTSProvider()

    with pytest.raises(KokoroTTSError) as exc:
        run(
            provider.synthesize(
                scene=scene,
                voice=kokoro_voice(),
                output_dir=tmp_path / "out",
            )
        )

    message = str(exc.value)
    assert exc.value.code == "TTS_MODEL_MISSING"
    assert "LAINA_MODELS_DIR" in message
    assert "kokoro-v1.0.onnx" in message
    assert "voices-v1.0.bin" in message
    assert not (tmp_path / "out").exists()


def test_kokoro_fails_clearly_when_models_dir_does_not_exist(
    tmp_path: Path, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    missing_dir = tmp_path / "no-existe"
    monkeypatch.setenv("LAINA_MODELS_DIR", str(missing_dir))
    provider = KokoroTTSProvider()

    with pytest.raises(KokoroTTSError) as exc:
        run(
            provider.synthesize(
                scene=scene,
                voice=kokoro_voice(),
                output_dir=tmp_path / "out",
            )
        )

    assert exc.value.code == "TTS_MODEL_MISSING"
    assert str(missing_dir) in str(exc.value)
    assert "LAINA_MODELS_DIR" in str(exc.value)


def test_kokoro_loads_onnx_session_strictly_on_cpu(
    tmp_path: Path, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    import kokoro_onnx
    import onnxruntime as ort

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "kokoro-v1.0.onnx").write_bytes(b"onnx-placeholder")
    (models_dir / "voices-v1.0.bin").write_bytes(b"voices-placeholder")

    captured: dict[str, Any] = {}

    class FakeSession:
        def __init__(self, path: str, providers: list[str] | None = None) -> None:
            captured["path"] = path
            captured["providers"] = providers

        def get_providers(self) -> list[str]:
            return ["CPUExecutionProvider"]

    fake_engine = FakeKokoroEngine(seconds=0.5)

    monkeypatch.setattr(ort, "InferenceSession", FakeSession)
    monkeypatch.setattr(
        kokoro_onnx.Kokoro,
        "from_session",
        classmethod(lambda cls, session, voices_path: fake_engine),
    )

    provider = KokoroTTSProvider(models_dir=models_dir)
    audio = run(
        provider.synthesize(
            scene=scene,
            voice=kokoro_voice(),
            output_dir=tmp_path / "out",
        )
    )

    assert captured["providers"] == ["CPUExecutionProvider"]
    assert captured["path"].endswith("kokoro-v1.0.onnx")
    assert audio.sampleRate == 24_000
    assert len(fake_engine.calls) == 1


def test_kokoro_supports_voice_blending_profile_from_presets(
    tmp_path: Path, scene: Scene
) -> None:
    engine = FakeKokoroEngine(seconds=0.5)
    provider = KokoroTTSProvider(kokoro=engine)

    audio = run(
        provider.synthesize(
            scene=scene,
            voice=kokoro_voice(voice_id="em_santa_70_em_alex_30"),
            output_dir=tmp_path,
        )
    )

    assert audio.sampleRate == 24_000
    assert len(engine.calls) == 1
    voice_arg = engine.calls[0]["voice"]
    assert isinstance(voice_arg, np.ndarray)
    assert voice_arg.shape == (4,)
    assert voice_arg == pytest.approx(np.array([1.3, 1.3, 1.3, 1.3], dtype=np.float32))


def test_kokoro_rejects_unknown_voice(tmp_path: Path, scene: Scene) -> None:
    provider = KokoroTTSProvider(kokoro=FakeKokoroEngine())
    with pytest.raises(KokoroTTSError) as exc:
        run(
            provider.synthesize(
                scene=scene,
                voice=kokoro_voice(voice_id="voz-inexistente"),
                output_dir=tmp_path,
            )
        )
    assert exc.value.code == "TTS_VOICE_NOT_FOUND"


def test_kokoro_default_voice_comes_from_presets() -> None:
    provider = KokoroTTSProvider(kokoro=FakeKokoroEngine())
    assert provider.default_voice is not None
    assert provider.default_voice.provider.value == "kokoro"
    assert provider.default_voice.voiceId == "em_santa"
    assert provider.default_voice.speed == 1.0
    assert provider.language == "es"


def test_kokoro_rejects_wrong_provider_config(tmp_path: Path, scene: Scene) -> None:
    provider = KokoroTTSProvider(kokoro=FakeKokoroEngine())
    with pytest.raises(TTSError) as exc:
        run(
            provider.synthesize(
                scene=scene,
                voice=edge_voice(),
                output_dir=tmp_path,
            )
        )
    assert exc.value.code == "TTS_PROVIDER_MISMATCH"


# -- EdgeTTSProvider ---------------------------------------------------


def test_edge_converts_audio_to_24khz_mono_wav_and_measures_duration(
    tmp_path: Path, scene: Scene
) -> None:
    fetched: list[tuple[str, str, float]] = []

    def fake_fetcher(text: str, voice_id: str, speed: float) -> bytes:
        fetched.append((text, voice_id, speed))
        return make_wav_bytes(sample_rate=24_000, seconds=0.75, channels=1)

    provider = EdgeTTSProvider(audio_fetcher=fake_fetcher)
    audio = run(
        provider.synthesize(
            scene=scene,
            voice=edge_voice(speed=1.0),
            output_dir=tmp_path,
        )
    )

    assert fetched == [(scene.narration, "es-CO-SalomeNeural", 1.0)]
    assert audio.sampleRate == 24_000
    assert audio.durationSec == pytest.approx(0.75, abs=1e-6)
    assert scene.actualDurationSec == pytest.approx(0.75, abs=1e-6)
    assert audio.contentHash == hash_audio(
        narration=scene.narration,
        provider="edge_tts",
        voice_id="es-CO-SalomeNeural",
        speed=1.0,
    )
    assert SHA256_RE.match(audio.contentHash)

    wav_path = tmp_path / audio.path
    assert measure_wav(wav_path)[0] == 24_000
    with wave.open(str(wav_path), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 24_000
        assert wav.getsampwidth() == 2


def test_edge_resamples_and_downmixes_to_24khz_mono(tmp_path: Path, scene: Scene) -> None:
    provider = EdgeTTSProvider(
        audio_fetcher=lambda _t, _v, _s: make_wav_bytes(
            sample_rate=48_000, seconds=0.5, channels=2
        )
    )
    audio = run(
        provider.synthesize(
            scene=scene,
            voice=edge_voice(),
            output_dir=tmp_path,
        )
    )

    assert audio.sampleRate == 24_000
    assert audio.durationSec == pytest.approx(0.5, abs=1e-3)
    with wave.open(str(tmp_path / audio.path), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 24_000
        assert wav.getnframes() == 12_000


def test_edge_cache_hit_avoids_second_fetch(tmp_path: Path, scene: Scene) -> None:
    calls = {"count": 0}

    def fake_fetcher(_text: str, _voice_id: str, _speed: float) -> bytes:
        calls["count"] += 1
        return make_wav_bytes(sample_rate=24_000, seconds=0.5)

    provider = EdgeTTSProvider(audio_fetcher=fake_fetcher)
    voice = edge_voice()
    first = run(provider.synthesize(scene=scene, voice=voice, output_dir=tmp_path))
    second = run(provider.synthesize(scene=scene, voice=voice, output_dir=tmp_path))

    assert calls["count"] == 1
    assert second == first


def test_edge_speed_maps_to_rate_percentage() -> None:
    assert speed_to_edge_rate(1.0) == "+0%"
    assert speed_to_edge_rate(1.5) == "+50%"
    assert speed_to_edge_rate(0.5) == "-50%"
    assert speed_to_edge_rate(1.25) == "+25%"


def test_edge_rejects_corrupt_audio_with_clear_error(
    tmp_path: Path, scene: Scene
) -> None:
    provider = EdgeTTSProvider(audio_fetcher=lambda _t, _v, _s: b"no-es-audio")
    with pytest.raises(TTSError) as exc:
        run(
            provider.synthesize(
                scene=scene,
                voice=edge_voice(),
                output_dir=tmp_path,
            )
        )
    assert exc.value.code == "TTS_INVALID_AUDIO"


def test_edge_is_documented_as_optional_personal_use_only() -> None:
    doc = (EdgeTTSProvider.__doc__ or "").lower()
    assert "pruebas" in doc
    assert "uso personal" in doc or "personales" in doc
    assert EdgeTTSProvider.optional is True

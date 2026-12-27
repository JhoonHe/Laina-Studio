"""Pruebas de ``FasterWhisperTranscriber`` y ``whisper_worker`` (sin GPU).

No se requiere ``faster-whisper`` ni CUDA: el proveedor no importa la librería
en el proceso principal (la carga el subproceso worker), y el worker expone un
backend falso (``LAINA_WHISPER_FAKE``) para validar la invocación en un
subproceso real y la generación de timestamps palabra por palabra.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf

from engine.core.hashing import hash_audio
from engine.core.models.storyboard import CaptionWord, SceneAudio
from engine.providers.transcriber_whisper import (
    DEFAULT_COMPUTE_TYPE,
    DEFAULT_DEVICE,
    DEFAULT_MODEL,
    FasterWhisperTranscriber,
    TranscribeError,
    WhisperOOMError,
    WhisperTranscribeError,
    is_oom_error,
    resolve_audio_path,
)
from engine.workers import whisper_worker


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def make_wav(path: Path, *, seconds: float = 0.5, sample_rate: int = 24_000) -> None:
    frames = int(round(sample_rate * seconds))
    t = np.arange(frames, dtype=np.float32) / float(sample_rate)
    mono = (0.1 * np.sin(2.0 * np.pi * 330.0 * t)).astype(np.float32)
    sf.write(str(path), mono, sample_rate, format="WAV", subtype="PCM_16")


@pytest.fixture()
def scene_audio(tmp_path: Path) -> SceneAudio:
    wav = tmp_path / "scene-01.wav"
    make_wav(wav)
    return SceneAudio(
        path="scene-01.wav",
        sampleRate=24_000,
        durationSec=0.5,
        contentHash=hash_audio(
            narration="Hola mundo", provider="kokoro", voice_id="em_santa", speed=1.0
        ),
    )


def fake_captions_response(*words: dict[str, Any]) -> dict[str, Any]:
    return {"captions": list(words)}


def oom_response(message: str = "CUDA out of memory") -> dict[str, Any]:
    return {"error": {"code": "OOM_ERROR", "message": message, "oom": True}}


def generic_error_response(message: str = "fallo") -> dict[str, Any]:
    return {"error": {"code": "WHISPER_ERROR", "message": message, "oom": False}}


GOOD_WORDS = [
    {"word": "hola", "startSec": 0.0, "endSec": 0.35, "confidence": 0.99},
    {"word": "mundo", "startSec": 0.4, "endSec": 0.75, "confidence": 0.98},
]


# -- FasterWhisperTranscriber ------------------------------------------


def test_transcribe_invokes_worker_and_returns_valid_caption_words(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return fake_captions_response(*GOOD_WORDS)

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner
    )
    captions = run(provider.transcribe(audio=scene_audio))

    assert isinstance(captions, list)
    assert all(isinstance(c, CaptionWord) for c in captions)
    assert [c.word for c in captions] == ["hola", "mundo"]
    assert captions[0].startSec == 0.0
    assert captions[0].endSec == 0.35
    assert captions[0].confidence == 0.99
    assert captions[1].startSec >= captions[0].endSec

    assert len(requests) == 1
    request = requests[0]
    assert request["model"] == DEFAULT_MODEL
    assert request["compute_type"] == DEFAULT_COMPUTE_TYPE
    assert request["device"] == DEFAULT_DEVICE
    assert request["language"] == "es"
    # La ruta se resuelve a absoluta dentro del workspace (cero rutas fijas).
    assert Path(request["audio_path"]).is_absolute()
    assert Path(request["audio_path"]).name == "scene-01.wav"


def test_transcribe_runs_worker_in_a_real_subprocess(
    tmp_path: Path, scene_audio: SceneAudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sin runner inyectado, el proveedor lanza el worker real. El backend falso
    # solo se activa dentro del subproceso, demostrando el aislamiento.
    monkeypatch.setenv("LAINA_WHISPER_FAKE", "1")
    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, models_dir=tmp_path, hf_home=tmp_path
    )

    captions = run(provider.transcribe(audio=scene_audio))

    assert [c.word for c in captions] == ["hola", "mundo", "laina"]
    for caption in captions:
        assert caption.startSec >= 0.0
        assert caption.endSec >= caption.startSec
        assert caption.confidence is None or 0.0 <= caption.confidence <= 1.0


def test_oom_retries_once_with_lighter_profile(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        if len(requests) == 1:
            return oom_response()
        return fake_captions_response(*GOOD_WORDS)

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner
    )
    captions = run(provider.transcribe(audio=scene_audio))

    assert [c.word for c in captions] == ["hola", "mundo"]
    assert len(requests) == 2
    # Primer intento con el perfil por defecto...
    assert requests[0]["model"] == DEFAULT_MODEL
    assert requests[0]["compute_type"] == DEFAULT_COMPUTE_TYPE
    # ...y reintento único con perfil ligero (medium / int8 / cuda).
    assert requests[1]["model"] == "medium"
    assert requests[1]["compute_type"] == "int8"
    assert requests[1]["device"] == "cuda"


def test_oom_retries_at_most_once_then_fails(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return oom_response()

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner, max_oom_retries=1
    )

    with pytest.raises(WhisperOOMError) as exc:
        run(provider.transcribe(audio=scene_audio))

    assert exc.value.code == "OOM_ERROR"
    assert len(requests) == 2  # intento inicial + un único reintento


def test_oom_fallback_disabled_with_zero_retries(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return oom_response()

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner, max_oom_retries=0
    )

    with pytest.raises(WhisperOOMError):
        run(provider.transcribe(audio=scene_audio))
    assert len(requests) == 1


def test_non_oom_error_does_not_retry(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return generic_error_response("modelo no encontrado")

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner
    )

    with pytest.raises(WhisperTranscribeError) as exc:
        run(provider.transcribe(audio=scene_audio))

    assert exc.value.code == "WHISPER_ERROR"
    assert len(requests) == 1


def test_empty_captions_raises_clear_error(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    async def fake_runner(_request: dict[str, Any]) -> dict[str, Any]:
        return {"captions": []}

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner
    )
    with pytest.raises(WhisperTranscribeError) as exc:
        run(provider.transcribe(audio=scene_audio))
    assert exc.value.code == "TRANSCRIBE_EMPTY"


def test_invalid_caption_word_raises_contract_error(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    async def fake_runner(_request: dict[str, Any]) -> dict[str, Any]:
        # confidence fuera del rango [0,1] viola el contrato CaptionWord.
        return fake_captions_response(
            {"word": "hola", "startSec": 0.0, "endSec": 0.5, "confidence": 5.0}
        )

    provider = FasterWhisperTranscriber(
        audio_root=tmp_path, worker_runner=fake_runner
    )
    with pytest.raises(TranscribeError):
        run(provider.transcribe(audio=scene_audio))


# -- whisper_worker ----------------------------------------------------


def test_worker_main_writes_valid_response_in_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAINA_WHISPER_FAKE", "1")
    request_path = tmp_path / "request.json"
    response_path = tmp_path / "response.json"
    request_path.write_text(
        json.dumps({"audio_path": str(tmp_path / "x.wav")}), encoding="utf-8"
    )

    exit_code = whisper_worker.main([str(request_path), str(response_path)])

    assert exit_code == 0
    response = json.loads(response_path.read_text(encoding="utf-8"))
    assert "captions" in response
    assert len(response["captions"]) == 3
    first = response["captions"][0]
    assert set(first) == {"word", "startSec", "endSec", "confidence"}
    # Validación estricta contra el contrato generado.
    assert CaptionWord.model_validate(first)


def test_worker_reports_oom_error_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request_path = tmp_path / "request.json"
    response_path = tmp_path / "response.json"
    request_path.write_text(
        json.dumps({"audio_path": str(tmp_path / "x.wav")}), encoding="utf-8"
    )

    # Fuerza un fallo de tipo OOM en el worker (sin GPU) mediante un backend falso
    # que lanza un error de memoria.
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("CUDA out of memory")

    monkeypatch.setattr(whisper_worker, "_transcribe", boom)
    exit_code = whisper_worker.main([str(request_path), str(response_path)])

    assert exit_code == 1
    response = json.loads(response_path.read_text(encoding="utf-8"))
    assert response["error"]["code"] == "OOM_ERROR"
    assert response["error"]["oom"] is True


def test_register_cuda_dll_directories_is_safe_without_nvidia_packages() -> None:
    result = whisper_worker.register_cuda_dll_directories()
    assert isinstance(result, list)


def test_register_cuda_dll_directories_registers_bin_and_lib(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.name != "nt":
        pytest.skip("os.add_dll_directory solo existe en Windows")

    bin_dir = tmp_path / "bin"
    lib_dir = tmp_path / "lib"
    bin_dir.mkdir()
    lib_dir.mkdir()

    class FakeSpec:
        def __init__(self, location: str) -> None:
            self.submodule_search_locations = [location]

    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: FakeSpec(str(tmp_path))
        if name in ("nvidia.cublas", "nvidia.cudnn")
        else None,
    )

    registered = whisper_worker.register_cuda_dll_directories()
    assert str(bin_dir) in registered
    assert str(lib_dir) in registered


# -- helpers -----------------------------------------------------------


def test_is_oom_error() -> None:
    assert is_oom_error({"code": "OOM_ERROR", "oom": True})
    assert is_oom_error({"code": "WHISPER_ERROR", "oom": True})
    assert is_oom_error({"code": "OOM_ERROR", "oom": False})
    assert not is_oom_error({"code": "WHISPER_ERROR", "oom": False})
    assert not is_oom_error({})


def test_resolve_audio_path_absolute_and_relative(
    tmp_path: Path, scene_audio: SceneAudio
) -> None:
    resolved = resolve_audio_path(scene_audio, tmp_path)
    assert resolved.is_absolute()
    assert resolved.name == "scene-01.wav"

    absolute = SceneAudio(
        path=str(tmp_path / "abs.wav"),
        sampleRate=24_000,
        durationSec=0.5,
        contentHash=scene_audio.contentHash,
    )
    assert resolve_audio_path(absolute, tmp_path) == Path(absolute.path)

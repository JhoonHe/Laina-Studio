"""Transcripción con faster-whisper en un subproceso CUDA efímero.

``FasterWhisperTranscriber`` implementa el protocolo ``Transcriber`` de
``engine/core/interfaces.py``. **No** importa ``faster-whisper`` en este proceso:
lanza ``engine/workers/whisper_worker.py`` como subproceso efímero que carga el
modelo, escribe los subtítulos palabra por palabra y **termina**, liberando el
100 % de la VRAM en Windows.

- **Configuración por defecto:** ``large-v3-turbo`` / ``int8_float16`` /
  ``cuda`` / ``word_timestamps=True``.
- **Rutas de modelos:** ``LAINA_MODELS_DIR`` / ``HF_HOME`` vía ``Settings``.
- **Reintento único ante OOM:** ante un fallo de memoria de GPU se reintenta una
  sola vez con un perfil más ligero (``medium``/``small`` ``int8`` o ``cpu``
  ``int8``) y, si vuelve a fallar, se lanza ``WhisperOOMError`` con código
  ``OOM_ERROR``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from engine.config import Settings
from engine.core.errors import LainaError
from engine.core.models.storyboard import CaptionWord, SceneAudio

DEFAULT_MODEL = "large-v3-turbo"
DEFAULT_COMPUTE_TYPE = "int8_float16"
DEFAULT_DEVICE = "cuda"
DEFAULT_LANGUAGE = "es"
DEFAULT_MAX_OOM_RETRIES = 1
DEFAULT_WORKER_TIMEOUT_SEC = 1800.0

# Secuencia de perfiles ligeros aplicada al reintentar tras un OOM.
OOM_FALLBACK_PROFILES: tuple[dict[str, str], ...] = (
    {"model": "medium", "compute_type": "int8", "device": "cuda"},
    {"model": "small", "compute_type": "int8", "device": "cuda"},
    {"model": "small", "compute_type": "int8", "device": "cpu"},
)


class TranscribeError(LainaError):
    """Error de dominio de los proveedores de transcripción."""

    code = "TRANSCRIBE_ERROR"


class WhisperTranscribeError(TranscribeError):
    """Error de transcripción devuelto por el worker."""

    code = "TRANSCRIBE_ERROR"


class WhisperOOMError(TranscribeError):
    """Fallo de memoria de GPU que agotó el reintento único con perfil ligero."""

    code = "OOM_ERROR"


class WhisperWorkerError(TranscribeError):
    """El subproceso worker no pudo ejecutarse o devolvió una respuesta inválida."""

    code = "TRANSCRIBE_WORKER_ERROR"


# Un runner toma la petición (dict) y devuelve la respuesta (dict); puede ser
# síncrono o asíncrono para facilitar la inyección de dobles en pruebas.
WorkerRunner = Callable[[dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]]]


def resolve_audio_path(audio: SceneAudio, audio_root: Path | None) -> Path:
    """Resuelve la ruta del WAV de una escena contra la raíz del workspace."""
    path = Path(audio.path)
    if path.is_absolute():
        return path
    if audio_root is not None:
        return Path(audio_root) / path
    return path


def is_oom_error(error: dict[str, Any]) -> bool:
    """Indica si una respuesta de error del worker representa un OOM de GPU."""
    return bool(error.get("oom")) or error.get("code") == "OOM_ERROR"


def build_whisper_worker_command(
    request_path: str | Path, response_path: str | Path
) -> list[str]:
    """Construye la invocación del worker según el modo (frozen o desarrollo)."""
    if getattr(sys, "frozen", False):
        return [
            sys.executable,
            "--whisper-worker",
            str(request_path),
            str(response_path),
        ]
    return [
        sys.executable,
        "-m",
        "engine.workers.whisper_worker",
        str(request_path),
        str(response_path),
    ]


def worker_creation_flags() -> int:
    """``CREATE_NO_WINDOW`` en Windows para no abrir consola al lanzar el worker."""
    if os.name != "nt":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


class FasterWhisperTranscriber:
    """Genera subtítulos palabra por palabra invocando al worker en subproceso."""

    provider_id = "faster_whisper"

    def __init__(
        self,
        *,
        model: str = DEFAULT_MODEL,
        compute_type: str = DEFAULT_COMPUTE_TYPE,
        device: str = DEFAULT_DEVICE,
        language: str = DEFAULT_LANGUAGE,
        settings: Settings | None = None,
        audio_root: str | Path | None = None,
        models_dir: str | Path | None = None,
        hf_home: str | Path | None = None,
        max_oom_retries: int = DEFAULT_MAX_OOM_RETRIES,
        worker_runner: WorkerRunner | None = None,
        worker_timeout_sec: float = DEFAULT_WORKER_TIMEOUT_SEC,
    ) -> None:
        cfg = settings if settings is not None else Settings()

        self._model = model or DEFAULT_MODEL
        self._compute_type = compute_type or DEFAULT_COMPUTE_TYPE
        self._device = device or DEFAULT_DEVICE
        self._language = language or DEFAULT_LANGUAGE
        self._max_oom_retries = max_oom_retries

        if models_dir is not None and str(models_dir).strip():
            self._models_dir: Path | None = Path(models_dir)
        else:
            self._models_dir = cfg.effective_models_dir

        if hf_home is not None and str(hf_home).strip():
            self._hf_home: Path | None = Path(hf_home)
        else:
            self._hf_home = cfg.effective_hf_home

        if audio_root is not None and str(audio_root).strip():
            self._audio_root: Path | None = Path(audio_root)
        else:
            self._audio_root = cfg.laina_data_dir

        self._worker_timeout_sec = worker_timeout_sec
        self._runner: WorkerRunner = worker_runner or self._run_worker_subprocess

    async def transcribe(self, *, audio: SceneAudio) -> list[CaptionWord]:
        """Devuelve los ``CaptionWord`` alineados para una escena, con reintento OOM."""
        profile = {
            "model": self._model,
            "compute_type": self._compute_type,
            "device": self._device,
        }
        retry_index = 0

        while True:
            request = self._build_request(audio, profile)
            response = await self._invoke_runner(request)

            if "captions" in response:
                captions = self._parse_captions(response["captions"])
                if not captions:
                    raise WhisperTranscribeError(
                        f"No se extrajeron palabras del audio '{audio.path}'.",
                        code="TRANSCRIBE_EMPTY",
                    )
                return captions

            error = response.get("error") or {}
            if is_oom_error(error) and retry_index < self._max_oom_retries:
                profile = OOM_FALLBACK_PROFILES[
                    min(retry_index, len(OOM_FALLBACK_PROFILES) - 1)
                ]
                retry_index += 1
                continue

            message = error.get("message") or "El transcriptor falló sin detalle."
            code = error.get("code") or "TRANSCRIBE_ERROR"
            if is_oom_error(error):
                raise WhisperOOMError(message, code="OOM_ERROR")
            raise WhisperTranscribeError(message, code=code)

    def _build_request(
        self, audio: SceneAudio, profile: dict[str, str]
    ) -> dict[str, Any]:
        audio_path = resolve_audio_path(audio, self._audio_root)
        return {
            "audio_path": str(audio_path),
            "model": profile["model"],
            "compute_type": profile["compute_type"],
            "device": profile["device"],
            "language": self._language,
            "models_dir": str(self._models_dir) if self._models_dir else None,
            "hf_home": str(self._hf_home) if self._hf_home else None,
        }

    async def _invoke_runner(self, request: dict[str, Any]) -> dict[str, Any]:
        result = self._runner(request)
        if inspect.isawaitable(result):
            result = await result
        return dict(result)

    @staticmethod
    def _parse_captions(raw: list[Any]) -> list[CaptionWord]:
        captions: list[CaptionWord] = []
        try:
            for item in raw:
                captions.append(CaptionWord.model_validate(item))
        except ValueError as exc:
            raise WhisperTranscribeError(
                f"El worker devolvió subtítulos inválidos contra el contrato: {exc}",
                code="TRANSCRIBE_INVALID_RESPONSE",
            ) from exc
        return captions

    async def _run_worker_subprocess(self, request: dict[str, Any]) -> dict[str, Any]:
        """Lanza el worker como subproceso real y devuelve su respuesta JSON."""
        with tempfile.TemporaryDirectory(prefix="laina-whisper-") as tmp_dir:
            tmp = Path(tmp_dir)
            request_path = tmp / "request.json"
            response_path = tmp / "response.json"
            request_path.write_text(
                json.dumps(request, ensure_ascii=False), encoding="utf-8"
            )

            command = build_whisper_worker_command(request_path, response_path)
            creation_flags = worker_creation_flags()
            spawn_kwargs: dict[str, Any] = {}
            if creation_flags:
                spawn_kwargs["creationflags"] = creation_flags
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    **spawn_kwargs,
                )
            except OSError as exc:
                raise WhisperWorkerError(
                    f"No se pudo lanzar el worker de transcripción: {exc}",
                    code="TRANSCRIBE_WORKER_ERROR",
                ) from exc

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=self._worker_timeout_sec
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                raise WhisperWorkerError(
                    "El worker de transcripción agotó el tiempo límite.",
                    code="TRANSCRIBE_TIMEOUT",
                )

            if not response_path.is_file():
                detail = stderr.decode(errors="replace").strip() or stdout.decode(
                    errors="replace"
                ).strip()
                raise WhisperWorkerError(
                    f"El worker terminó sin respuesta (exit={process.returncode}). {detail}",
                    code="TRANSCRIBE_WORKER_ERROR",
                )

            try:
                return json.loads(response_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise WhisperWorkerError(
                    f"Respuesta inválida del worker: {exc}",
                    code="TRANSCRIBE_WORKER_ERROR",
                ) from exc


__all__ = [
    "DEFAULT_COMPUTE_TYPE",
    "DEFAULT_DEVICE",
    "DEFAULT_LANGUAGE",
    "DEFAULT_MAX_OOM_RETRIES",
    "DEFAULT_MODEL",
    "FasterWhisperTranscriber",
    "OOM_FALLBACK_PROFILES",
    "TranscribeError",
    "WhisperOOMError",
    "WhisperTranscribeError",
    "WhisperWorkerError",
    "build_whisper_worker_command",
    "is_oom_error",
    "resolve_audio_path",
    "worker_creation_flags",
]

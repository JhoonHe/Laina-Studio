"""Subproceso efímero de transcripción con faster-whisper (CUDA).

Este módulo se ejecuta como un **subproceso separado** y **termina al acabar**,
garantizando la liberación del 100 % de la VRAM en Windows (ver
``docs/architecture.md`` §6 y ADR-004). La invocación es::

    python -m engine.workers.whisper_worker <request.json> <response.json>

Reglas clave:

- **CUDA en Windows:** antes de importar ``faster_whisper`` se registran los
  directorios ``bin``/``lib`` de ``nvidia-cublas-cu12`` y ``nvidia-cudnn-cu12``
  con ``os.add_dll_directory`` y ``PATH``, porque CTranslate2 no busca
  automáticamente esas DLLs (``cublas64_12.dll``, ``cudnn_*.dll``).
- **Configuración por defecto:** ``large-v3-turbo`` con
  ``compute_type="int8_float16"``, ``device="cuda"`` y ``word_timestamps=True``.
- **Rutas de modelos:** gobernadas por ``LAINA_MODELS_DIR`` / ``HF_HOME``
  (recibidas en la petición); nunca rutas absolutas fijas en el código.
- **Contrato:** devuelve objetos ``CaptionWord`` (``word``, ``startSec``,
  ``endSec``, ``confidence``) según ``contracts/storyboard.schema.json``.

La petición (JSON) tiene la forma::

    {
      "audio_path": "C:/.../scene-01.wav",
      "model": "large-v3-turbo",
      "compute_type": "int8_float16",
      "device": "cuda",
      "language": "es",
      "models_dir": "D:/laina/models",     // opcional
      "hf_home": "D:/laina/hf-cache"       // opcional
    }

La respuesta (JSON) es ``{"captions": [...]}`` en caso de éxito o
``{"error": {"code": "...", "message": "...", "oom": true|false}}`` en caso de
fallo (incluido el OOM de CUDA, para que el proveedor pueda reintentar con un
perfil más ligero).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "large-v3-turbo"
DEFAULT_COMPUTE_TYPE = "int8_float16"
DEFAULT_DEVICE = "cuda"
DEFAULT_LANGUAGE = "es"

# Paquetes cuyos directorios DLL se registran antes de importar faster_whisper.
_CUDA_DLL_PACKAGES = ("nvidia.cublas", "nvidia.cudnn")

# Marcadores de error que se interpretan como OOM de GPU (para reintento).
_OOM_MARKERS = (
    "out of memory",
    "oom",
    "cuda",
    "cudnn",
    "cublas",
    "insufficient",
    "allocation",
)

# Respuesta determinista usada únicamente en pruebas (subproceso sin GPU).
_FAKE_CAPTIONS = [
    {"word": "hola", "startSec": 0.0, "endSec": 0.35, "confidence": 0.99},
    {"word": "mundo", "startSec": 0.4, "endSec": 0.75, "confidence": 0.98},
    {"word": "laina", "startSec": 0.8, "endSec": 1.1, "confidence": 0.97},
]


def register_cuda_dll_directories() -> list[str]:
    """Registra los directorios DLL de ``nvidia-cublas-cu12``/``nvidia-cudnn-cu12``.

    CTranslate2 no resuelve por sí mismo las DLLs instaladas por pip en Windows
    (``cublas64_12.dll``, ``cudnn_*.dll``). Antes de importar ``faster_whisper``
    se localizan los paquetes ``nvidia.cublas`` y ``nvidia.cudnn`` y se registran
    sus subdirectorios ``bin`` y ``lib`` con ``os.add_dll_directory``, anteponiendo
    además las rutas a ``PATH``. En sistemas no Windows (o sin esos paquetes) no
    hace nada. Devuelve las rutas registradas.
    """
    registered: list[str] = []
    if os.name != "nt":
        return registered

    def _register_directory(candidate: Path) -> None:
        if not candidate.is_dir():
            return
        candidate_str = str(candidate)
        if candidate_str in registered:
            return
        try:
            os.add_dll_directory(candidate_str)
        except (OSError, AttributeError):
            return
        registered.append(candidate_str)

    # En modo PyInstaller frozen las DLLs viven bajo ``sys._MEIPASS``.
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            base = Path(str(meipass))
            _register_directory(base / "nvidia" / "cublas" / "bin")
            _register_directory(base / "nvidia" / "cudnn" / "bin")
            _register_directory(base)

    for package_name in _CUDA_DLL_PACKAGES:
        spec = importlib.util.find_spec(package_name)
        locations = getattr(spec, "submodule_search_locations", None) or []
        for location in locations:
            pkg_dir = Path(location)
            _register_directory(pkg_dir / "bin")
            _register_directory(pkg_dir / "lib")

    if registered:
        existing = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        os.environ["PATH"] = os.pathsep.join(registered + existing)
    return registered


def _looks_like_oom(exc: BaseException) -> bool:
    """Devuelve ``True`` si el error parece un OOM (o fallo CUDA) de GPU."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _OOM_MARKERS)


def _word_to_caption(word: Any) -> dict[str, Any] | None:
    """Convierte un word-timestamp de faster-whisper en un dict ``CaptionWord``."""
    word_text = str(getattr(word, "word", "") or "").strip()
    if not word_text:
        return None
    start = float(getattr(word, "start", 0.0) or 0.0)
    end = float(getattr(word, "end", start) or start)
    probability = getattr(word, "probability", None)
    confidence = float(probability) if probability is not None else None
    return {
        "word": word_text,
        "startSec": start,
        "endSec": end,
        "confidence": confidence,
    }


def _transcribe(
    *,
    audio_path: str,
    model: str,
    compute_type: str,
    device: str,
    language: str,
    models_dir: str | None,
    hf_home: str | None,
) -> list[dict[str, Any]]:
    """Transcribe con faster-whisper y devuelve los word-timestamps normalizados."""
    # Registro de DLLs CUDA ANTES de importar faster_whisper (solo Windows).
    register_cuda_dll_directories()

    if hf_home:
        os.environ.setdefault("HF_HOME", str(hf_home))
        os.environ.setdefault("HF_HUB_CACHE", str(Path(hf_home) / "hub"))

    # Import diferido: el proceso principal del motor nunca carga faster-whisper.
    from faster_whisper import WhisperModel  # noqa: PLC0415

    download_root = str(models_dir) if models_dir else None
    whisper = WhisperModel(
        model,
        device=device,
        compute_type=compute_type,
        download_root=download_root,
    )

    segments, _info = whisper.transcribe(
        str(audio_path),
        language=language,
        word_timestamps=True,
        vad_filter=False,
        beam_size=1,
    )

    captions: list[dict[str, Any]] = []
    for segment in segments:
        for word in getattr(segment, "words", None) or []:
            caption = _word_to_caption(word)
            if caption is not None:
                captions.append(caption)
    return captions


def _error_response(code: str, message: str, *, oom: bool = False) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "oom": oom}}


def run(request: dict[str, Any]) -> dict[str, Any]:
    """Ejecuta la transcripción descrita en ``request`` y devuelve la respuesta."""
    audio_path = request.get("audio_path")
    if not audio_path:
        return _error_response("WHISPER_BAD_REQUEST", "Falta 'audio_path' en la petición.")

    model = request.get("model") or DEFAULT_MODEL
    compute_type = request.get("compute_type") or DEFAULT_COMPUTE_TYPE
    device = request.get("device") or DEFAULT_DEVICE
    language = request.get("language") or DEFAULT_LANGUAGE
    models_dir = request.get("models_dir") or None
    hf_home = request.get("hf_home") or None

    # Backend falso solo para pruebas (subproceso sin GPU ni modelo descargado).
    if os.environ.get("LAINA_WHISPER_FAKE"):
        return {"captions": list(_FAKE_CAPTIONS)}

    try:
        captions = _transcribe(
            audio_path=str(audio_path),
            model=model,
            compute_type=compute_type,
            device=device,
            language=language,
            models_dir=models_dir,
            hf_home=hf_home,
        )
    except Exception as exc:  # noqa: BLE001 - se traduce a respuesta de error
        oom = _looks_like_oom(exc)
        code = "OOM_ERROR" if oom else "WHISPER_ERROR"
        return _error_response(code, f"{type(exc).__name__}: {exc}", oom=oom)

    return {"captions": captions}


def main(argv: list[str] | None = None) -> int:
    """CLI del subproceso: lee ``<request.json>`` y escribe ``<response.json>``."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print(
            "Uso: python -m engine.workers.whisper_worker <request.json> <response.json>",
            file=sys.stderr,
        )
        return 2

    request_path = Path(args[0])
    response_path = Path(args[1])

    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        _write_response(
            response_path,
            _error_response("WHISPER_BAD_REQUEST", f"No se pudo leer la petición: {exc}"),
        )
        return 1

    try:
        response = run(request)
    except Exception as exc:  # noqa: BLE001 - nunca debe romper el subproceso sin respuesta
        response = _error_response("WHISPER_ERROR", f"{type(exc).__name__}: {exc}")

    _write_response(response_path, response)
    return 0 if "captions" in response else 1


def _write_response(response_path: Path, response: dict[str, Any]) -> None:
    try:
        response_path.write_text(
            json.dumps(response, ensure_ascii=False), encoding="utf-8"
        )
    except OSError as exc:
        print(f"No se pudo escribir la respuesta en {response_path}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "DEFAULT_COMPUTE_TYPE",
    "DEFAULT_DEVICE",
    "DEFAULT_LANGUAGE",
    "DEFAULT_MODEL",
    "main",
    "register_cuda_dll_directories",
    "run",
]

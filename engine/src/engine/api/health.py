"""Sondeo de salud del motor sin reservar VRAM en el proceso principal.

- **GPU:** se consulta ``nvidia-smi`` como subproceso externo (`--query-gpu`);
  nunca se inicializa CUDA ni se importa ``torch``/``faster-whisper`` en este
  proceso. Si ``nvidia-smi`` no existe o falla, la GPU se reporta como no
  disponible sin lanzar excepción.
- **Dependencias:** ``sqlite``, ``kokoro_model``, ``whisper_model``, ``node``,
  ``remotion_browser`` y ``ffmpeg`` se comprueban de forma defensiva; cualquier
  ausencia degrada el estado a ``degraded`` pero ``GET /health`` siempre responde
  ``200``.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Engine

from engine import __version__ as ENGINE_VERSION
from engine.api.schemas import (
    DependenciesStatus,
    DependencyStatus,
    GpuStatus,
    HealthResponse,
    SCHEMA_VERSION,
)
from engine.config import Settings

DEFAULT_KOKORO_MODEL_FILE = "kokoro-v1.0.onnx"
DEFAULT_KOKORO_VOICES_FILE = "voices-v1.0.bin"
DEFAULT_WHISPER_MODEL = "large-v3-turbo"
NVIDIA_SMI_TIMEOUT_SEC = 5.0


def repo_root() -> Path:
    """Localiza la raíz del repositorio (donde viven ``render/`` y ``presets/``)."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[4], *here.parents):
        if (candidate / "render" / "src" / "remotion" / "catalog.json").is_file():
            return candidate
    return here.parents[4]


# -- GPU --------------------------------------------------------------------


def probe_gpu(busy: bool = False) -> GpuStatus:
    """Sondea la GPU con ``nvidia-smi`` externo (nunca inicializa CUDA)."""
    unavailable = GpuStatus(cuda_available=False, busy=bool(busy))
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=NVIDIA_SMI_TIMEOUT_SEC,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return unavailable

    if getattr(proc, "returncode", 1) != 0:
        return unavailable
    stdout = (proc.stdout or "").strip()
    if not stdout:
        return unavailable
    first_line = next((line.strip() for line in stdout.splitlines() if line.strip()), "")
    if not first_line:
        return unavailable

    parts = [part.strip() for part in first_line.split(",")]
    if len(parts) < 3 or not parts[0]:
        return unavailable
    try:
        total_mb = float(parts[1])
        free_mb = float(parts[2])
    except ValueError:
        return unavailable
    return GpuStatus(
        cuda_available=True,
        name=parts[0],
        vram_total_mb=total_mb,
        vram_free_mb=free_mb,
        busy=bool(busy),
    )


# -- Directorio de datos ----------------------------------------------------


def check_data_dir_ready(settings: Settings) -> bool:
    """Comprueba que ``LAINA_DATA_DIR`` exista (o pueda crearse) y sea escribible."""
    data_dir = Path(settings.laina_data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        if not data_dir.is_dir():
            return False
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".laina-health-", delete=True):
            pass
    except OSError:
        return False
    return True


# -- Dependencias -----------------------------------------------------------


def check_sqlite(engine: Engine | None = None) -> DependencyStatus:
    """Verifica el módulo ``sqlite3`` y, si hay motor, una consulta real."""
    try:
        if engine is not None:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            database = getattr(engine.url, "database", None)
            return DependencyStatus(
                available=True,
                path=str(database) if database and database != ":memory:" else None,
                detail=f"SQLite {sqlite3.sqlite_version} operativo.",
            )
        with sqlite3.connect(":memory:") as connection:
            connection.execute("SELECT 1")
        return DependencyStatus(
            available=True,
            path=None,
            detail=f"SQLite {sqlite3.sqlite_version} operativo.",
        )
    except Exception as exc:  # noqa: BLE001 - el health check nunca debe lanzar
        return DependencyStatus(
            available=False,
            path=None,
            detail=f"SQLite no disponible: {type(exc).__name__}: {exc}",
        )


def _read_kokoro_presets() -> dict[str, Any]:
    path = repo_root() / "presets" / "voices.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    kokoro = data.get("kokoro")
    return kokoro if isinstance(kokoro, dict) else {}


def check_kokoro_model(settings: Settings) -> DependencyStatus:
    """Comprueba la presencia de los archivos ONNX de Kokoro en ``LAINA_MODELS_DIR``."""
    presets = _read_kokoro_presets()
    model_file = str(presets.get("model_file") or DEFAULT_KOKORO_MODEL_FILE)
    voices_file = str(presets.get("voices_file") or DEFAULT_KOKORO_VOICES_FILE)
    models_dir = Path(settings.effective_models_dir)
    model_path = models_dir / model_file
    voices_path = models_dir / voices_file

    missing = [path.name for path in (model_path, voices_path) if not path.is_file()]
    if missing:
        location = (
            f"directorio inexistente {models_dir}"
            if not models_dir.is_dir()
            else f"faltan {', '.join(missing)} en {models_dir}"
        )
        return DependencyStatus(
            available=False,
            path=None,
            detail=(
                f"Modelo Kokoro no disponible: {location}. "
                "Configura LAINA_MODELS_DIR con los archivos del modelo."
            ),
        )
    return DependencyStatus(
        available=True,
        path=str(model_path),
        detail=f"Modelo Kokoro y voces disponibles en {models_dir}.",
    )


def _find_whisper_model_in_dir(directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    direct = directory / "model.bin"
    if direct.is_file():
        return direct
    snapshots = directory / "snapshots"
    if snapshots.is_dir():
        for candidate in sorted(snapshots.glob("*/model.bin")):
            if candidate.is_file():
                return candidate
    return None


def find_whisper_model_path(settings: Settings) -> Path | None:
    """Busca un modelo de faster-whisper en ``LAINA_MODELS_DIR`` o ``HF_HOME``."""
    models_dir = Path(settings.effective_models_dir)
    hf_home = Path(settings.effective_hf_home)

    direct_dirs = [
        models_dir / DEFAULT_WHISPER_MODEL,
        models_dir,
        hf_home / DEFAULT_WHISPER_MODEL,
        hf_home,
    ]
    for directory in direct_dirs:
        found = _find_whisper_model_in_dir(directory)
        if found is not None:
            return found

    for parent in (models_dir, hf_home, hf_home / "hub"):
        if not parent.is_dir():
            continue
        try:
            children = sorted(parent.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            name = child.name.lower()
            looks_whisper = (
                "whisper" in name
                or name.startswith(DEFAULT_WHISPER_MODEL)
                or name in ("medium", "small", "large-v3")
            )
            if not looks_whisper:
                continue
            found = _find_whisper_model_in_dir(child)
            if found is not None:
                return found
    return None


def check_whisper_model(settings: Settings) -> DependencyStatus:
    """Comprueba la disponibilidad local del modelo de transcripción Whisper."""
    try:
        found = find_whisper_model_path(settings)
    except OSError as exc:
        return DependencyStatus(
            available=False,
            path=None,
            detail=f"No se pudo inspeccionar el modelo Whisper: {type(exc).__name__}: {exc}",
        )
    if found is None:
        return DependencyStatus(
            available=False,
            path=None,
            detail=(
                "Modelo Whisper no encontrado en "
                f"{Path(settings.effective_models_dir)} ni en "
                f"{Path(settings.effective_hf_home)}. "
                "Configura LAINA_MODELS_DIR / HF_HOME y descarga el modelo."
            ),
        )
    return DependencyStatus(
        available=True,
        path=str(found),
        detail=f"Modelo Whisper disponible en {found}.",
    )


def check_node() -> DependencyStatus:
    """Comprueba que el ejecutable de Node.js esté disponible en el sistema."""
    node_path = shutil.which("node")
    if not node_path:
        return DependencyStatus(
            available=False,
            path=None,
            detail="Node.js no está instalado o no está en PATH.",
        )
    version = ""
    try:
        proc = subprocess.run(
            [node_path, "--version"],
            capture_output=True,
            text=True,
            timeout=NVIDIA_SMI_TIMEOUT_SEC,
        )
        if getattr(proc, "returncode", 1) == 0:
            version = (proc.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        version = ""
    detail = f"Node.js disponible ({version})." if version else "Node.js disponible."
    return DependencyStatus(available=True, path=node_path, detail=detail)


def _remotion_browser_candidates() -> list[Path]:
    root = repo_root()
    candidates = [
        root / "render" / "node_modules" / ".remotion" / "chrome-headless-shell",
        root / ".remotion" / "chrome-headless-shell",
        Path.cwd() / ".remotion" / "chrome-headless-shell",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        candidates.append(Path(local_app_data) / "remotion" / "chrome-headless-shell")
    return candidates


def _find_browser_executable(directory: Path) -> Path | None:
    if not directory.is_dir():
        return None
    try:
        for candidate in directory.rglob("chrome-headless-shell*"):
            if candidate.is_file():
                return candidate
    except OSError:
        return None
    return None


def check_remotion_browser(
    search_roots: Sequence[Path] | None = None,
) -> DependencyStatus:
    """Comprueba la presencia del Chrome Headless Shell de Remotion."""
    roots = list(search_roots) if search_roots is not None else _remotion_browser_candidates()
    for root in roots:
        executable = _find_browser_executable(Path(root))
        if executable is not None:
            return DependencyStatus(
                available=True,
                path=str(executable),
                detail=f"Navegador Remotion disponible en {executable.parent}.",
            )
    searched = ", ".join(str(root) for root in roots)
    return DependencyStatus(
        available=False,
        path=None,
        detail=(
            "Chrome Headless Shell de Remotion no encontrado "
            f"(buscado en: {searched}). Ejecuta `npx remotion browser ensure`."
        ),
    )


def _ffmpeg_candidates() -> list[Path]:
    root = repo_root()
    candidates: list[Path] = []
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(Path(which))
    remotion_modules = root / "render" / "node_modules" / "@remotion"
    if remotion_modules.is_dir():
        for pattern in ("compositor-*/ffmpeg.exe", "compositor-*/ffmpeg"):
            for candidate in sorted(remotion_modules.glob(pattern)):
                if candidate.is_file():
                    candidates.append(candidate)
    return candidates


def check_ffmpeg() -> DependencyStatus:
    """Comprueba FFmpeg en PATH o el binario empaquetado por Remotion."""
    for candidate in _ffmpeg_candidates():
        if candidate.is_file():
            return DependencyStatus(
                available=True,
                path=str(candidate),
                detail=f"FFmpeg disponible en {candidate}.",
            )
    return DependencyStatus(
        available=False,
        path=None,
        detail=(
            "FFmpeg no encontrado en PATH ni en el paquete de Remotion "
            "(render/node_modules/@remotion/compositor-*)."
        ),
    )


def collect_health(
    settings: Settings,
    *,
    busy: bool = False,
    engine: Engine | None = None,
) -> HealthResponse:
    """Construye ``HealthResponse`` sin lanzar excepciones por ausencias locales."""
    dependencies = DependenciesStatus(
        sqlite=check_sqlite(engine),
        kokoro_model=check_kokoro_model(settings),
        whisper_model=check_whisper_model(settings),
        node=check_node(),
        remotion_browser=check_remotion_browser(),
        ffmpeg=check_ffmpeg(),
    )
    data_dir_ready = check_data_dir_ready(settings)
    all_available = all(
        status.available
        for status in (
            dependencies.sqlite,
            dependencies.kokoro_model,
            dependencies.whisper_model,
            dependencies.node,
            dependencies.remotion_browser,
            dependencies.ffmpeg,
        )
    )
    status = "ok" if data_dir_ready and all_available else "degraded"
    return HealthResponse(
        schema_version=SCHEMA_VERSION,
        status=status,
        engine_version=ENGINE_VERSION,
        data_dir_ready=data_dir_ready,
        gpu=probe_gpu(busy),
        dependencies=dependencies,
    )


__all__ = [
    "DEFAULT_KOKORO_MODEL_FILE",
    "DEFAULT_KOKORO_VOICES_FILE",
    "DEFAULT_WHISPER_MODEL",
    "check_data_dir_ready",
    "check_ffmpeg",
    "check_kokoro_model",
    "check_node",
    "check_remotion_browser",
    "check_sqlite",
    "check_whisper_model",
    "collect_health",
    "find_whisper_model_path",
    "probe_gpu",
    "repo_root",
]

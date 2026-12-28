"""Render de video con Remotion v4 y FFmpeg NVENC.

``RemotionRenderer`` implementa el protocolo ``Renderer`` de
``engine/core/interfaces.py``. No importa nada de Node/Remotion en este proceso:
lanza el CLI ``render/src/cli/render-video.ts`` como subproceso que empaqueta la
composición (``@remotion/bundler``), la selecciona (``selectComposition``) y
codifica el MP4 (``renderMedia``) con ``codec: 'h264'``,
``chromeMode: 'headless-shell'``, ``hardwareAcceleration: 'if-possible'`` y
``videoBitrate`` (nunca ``crf`` junto a NVENC).

El CLI emite el progreso como JSON, una línea por evento, en stdout. Este
proveedor lo parsea y expone los eventos vía un callback opcional ``on_progress``.

- **Reintento único ante OOM/NVENC:** ante un fallo de GPU (NVENC/CUDA/OOM) se
  reintenta una sola vez con perfil ligero (``hardwareAcceleration: 'disable'``
  y concurrencia ``1``) y, si vuelve a fallar, se lanza ``RenderOOMError`` con
  código ``OOM_ERROR``. El perfil aplicado queda expuesto en
  ``last_fallback_profile`` para que la capa de pipeline lo registre en el
  trabajo según ``contracts/job.schema.json`` (``FallbackProfile``).
"""

from __future__ import annotations

import asyncio
import inspect
import json
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from engine.core.errors import LainaError
from engine.core.models.storyboard import Storyboard
from engine.paths import (
    resolve_node_executable,
    resolve_remotion_browser_executable,
    resources_root,
)

DEFAULT_CODEC = "h264"
DEFAULT_CHROME_MODE = "headless-shell"
DEFAULT_HARDWARE_ACCELERATION = "if-possible"
DEFAULT_VIDEO_BITRATE = "8M"
DEFAULT_CONCURRENCY = 4
DEFAULT_MAX_OOM_RETRIES = 1
DEFAULT_TIMEOUT_SEC = 3600.0

# Perfil ligero aplicado en el reintento tras un fallo NVENC/OOM. Los nombres de
# campo coinciden con ``FallbackProfile`` de ``contracts/job.schema.json``.
SOFTWARE_FALLBACK_PROFILE: dict[str, Any] = {
    "render_hardware_acceleration": "disable",
    "render_concurrency": 1,
}

# Marcadores de error interpretados como fallo de GPU/NVENC (para reintento).
_GPU_MARKERS = (
    "nvenc",
    "cuda",
    "cudnn",
    "cublas",
    "out of memory",
    "oom",
    "hardware acceleration",
)


class RenderError(LainaError):
    """Error de dominio de los proveedores de render."""

    code = "RENDER_ERROR"


class RemotionRenderError(RenderError):
    """Error de render devuelto por el CLI de Remotion."""

    code = "RENDER_ERROR"


class RenderOOMError(RenderError):
    """Fallo de GPU/NVENC que agotó el reintento único con perfil ligero."""

    code = "OOM_ERROR"


class RemotionWorkerError(RenderError):
    """El subproceso CLI no pudo ejecutarse o devolvió una respuesta inválida."""

    code = "RENDER_WORKER_ERROR"


# Un runner toma la petición (dict) y devuelve el resultado (dict); puede ser
# síncrono o asíncrono para facilitar la inyección de dobles en pruebas.
RenderRunner = Callable[[dict[str, Any]], dict[str, Any] | Awaitable[dict[str, Any]]]


def resolve_render_root() -> Path:
    """Devuelve la raíz de recursos (donde viven ``render/`` y ``presets/``)."""
    return resources_root()


def default_cli_path() -> Path:
    """Ruta del CLI Node relativa al checkout (cero rutas absolutas fijas)."""
    return resolve_render_root() / "render" / "src" / "cli" / "render-video.ts"


def default_entry_point() -> Path:
    """Punto de entrada Remotion (``registerRoot``) relativo al checkout."""
    return resolve_render_root() / "render" / "src" / "index.ts"


def parse_progress_line(line: str) -> dict[str, Any] | None:
    """Parsea una línea JSON de stdout del CLI; devuelve el evento o ``None``."""
    line = line.strip()
    if not line:
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def parse_cli_output(stdout: str) -> dict[str, Any]:
    """Convierte el stdout del CLI en un resultado (éxito o error) con progreso."""
    events = [e for e in (parse_progress_line(line) for line in stdout.splitlines()) if e]
    progress = [e for e in events if e.get("type") == "progress"]
    done = next((e for e in events if e.get("type") == "done"), None)
    error = next((e for e in events if e.get("type") == "error"), None)

    if done is not None and done.get("output"):
        return {"ok": True, "output": str(done["output"]), "progress": progress}

    if error is not None:
        return {
            "ok": False,
            "error": {
                "code": str(error.get("code") or "RENDER_ERROR"),
                "message": str(error.get("message") or "El render falló sin detalle."),
                "gpu": bool(error.get("gpu")),
            },
            "progress": progress,
        }

    return {
        "ok": False,
        "error": {
            "code": "RENDER_WORKER_ERROR",
            "message": "El CLI de render terminó sin emitir un resultado.",
            "gpu": False,
        },
        "progress": progress,
    }


def is_gpu_error(error: dict[str, Any]) -> bool:
    """Indica si un error del CLI representa un fallo de GPU/NVENC/OOM."""
    if bool(error.get("gpu")):
        return True
    if error.get("code") in ("OOM_ERROR", "RENDER_GPU_ERROR"):
        return True
    message = str(error.get("message") or "").lower()
    return any(marker in message for marker in _GPU_MARKERS)


class RemotionRenderer:
    """Compone y codifica el MP4 final invocando al CLI Node de Remotion."""

    provider_id = "remotion"

    def __init__(
        self,
        *,
        node_executable: str | None = None,
        cli_path: str | Path | None = None,
        entry_point: str | Path | None = None,
        composition_id: str | None = None,
        codec: str = DEFAULT_CODEC,
        chrome_mode: str = DEFAULT_CHROME_MODE,
        hardware_acceleration: str = DEFAULT_HARDWARE_ACCELERATION,
        video_bitrate: str = DEFAULT_VIDEO_BITRATE,
        concurrency: int = DEFAULT_CONCURRENCY,
        audio_base_dir: str | Path | None = None,
        max_oom_retries: int = DEFAULT_MAX_OOM_RETRIES,
        runner: RenderRunner | None = None,
        timeout_sec: float = DEFAULT_TIMEOUT_SEC,
        on_progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._node_executable = (
            node_executable or resolve_node_executable() or "node"
        )
        self._cli_path = Path(cli_path) if cli_path is not None else default_cli_path()
        self._entry_point = (
            str(Path(entry_point)) if entry_point is not None else str(default_entry_point())
        )
        self._composition_id = composition_id

        if hardware_acceleration not in ("if-possible", "disable"):
            raise RenderError(
                f"hardware_acceleration inválida: '{hardware_acceleration}'. "
                "Valores admitidos: 'if-possible' o 'disable'.",
                code="RENDER_CONFIG_ERROR",
            )
        if not isinstance(concurrency, int) or not 1 <= concurrency <= 8:
            raise RenderError(
                f"concurrency inválida: {concurrency!r}. Debe ser un entero entre 1 y 8.",
                code="RENDER_CONFIG_ERROR",
            )

        self._codec = codec or DEFAULT_CODEC
        self._chrome_mode = chrome_mode or DEFAULT_CHROME_MODE
        self._hardware_acceleration = hardware_acceleration
        self._video_bitrate = video_bitrate or DEFAULT_VIDEO_BITRATE
        self._concurrency = concurrency
        self._audio_base_dir = (
            Path(audio_base_dir).expanduser().resolve()
            if audio_base_dir is not None and str(audio_base_dir).strip()
            else None
        )
        self._max_oom_retries = max_oom_retries
        self._timeout_sec = timeout_sec
        self._on_progress = on_progress
        self._runner: RenderRunner = runner or self._run_cli_subprocess

        self._last_fallback_profile: dict[str, Any] | None = None

    @property
    def last_fallback_profile(self) -> dict[str, Any] | None:
        """Perfil ligero aplicado tras el último fallo NVENC/OOM (o ``None``)."""
        return self._last_fallback_profile

    def build_fallback_profile(self, *, reason: str) -> dict[str, Any]:
        """Construye un perfil ligero conforme a ``FallbackProfile`` del contrato."""
        return {
            "phase": "render",
            "reason": reason,
            **SOFTWARE_FALLBACK_PROFILE,
        }

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        """Renderiza el storyboard completo y devuelve la ruta del MP4 generado."""
        output_path = Path(output_path)
        profile = {
            "hardware_acceleration": self._hardware_acceleration,
            "concurrency": self._concurrency,
        }
        retry_index = 0

        while True:
            request = self._build_request(storyboard, output_path, profile)
            result = await self._invoke_runner(request)

            if result.get("ok"):
                return str(result.get("output") or output_path)

            error = result.get("error") or {}
            if is_gpu_error(error) and retry_index < self._max_oom_retries:
                profile = {
                    "hardware_acceleration": SOFTWARE_FALLBACK_PROFILE[
                        "render_hardware_acceleration"
                    ],
                    "concurrency": SOFTWARE_FALLBACK_PROFILE["render_concurrency"],
                }
                self._last_fallback_profile = self.build_fallback_profile(
                    reason=str(error.get("message") or "Fallo de GPU/NVENC durante el render.")
                )
                retry_index += 1
                continue

            message = error.get("message") or "El render falló sin detalle."
            code = error.get("code") or "RENDER_ERROR"
            if is_gpu_error(error):
                raise RenderOOMError(message, code="OOM_ERROR")
            raise RemotionRenderError(message, code=code)

    def _build_request(
        self,
        storyboard: Storyboard,
        output_path: Path,
        profile: dict[str, Any],
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "storyboard": storyboard.model_dump(mode="json"),
            "outputPath": str(output_path),
            "entryPoint": self._entry_point,
            "compositionId": self._composition_id,
            "codec": self._codec,
            "chromeMode": self._chrome_mode,
            "hardwareAcceleration": profile["hardware_acceleration"],
            "videoBitrate": self._video_bitrate,
            "concurrency": profile["concurrency"],
        }
        if self._audio_base_dir is not None:
            request["audioBaseDir"] = str(self._audio_base_dir)
        browser_executable = resolve_remotion_browser_executable()
        if browser_executable is not None:
            request["browserExecutable"] = str(browser_executable)
        return request

    async def _invoke_runner(self, request: dict[str, Any]) -> dict[str, Any]:
        result = self._runner(request)
        if inspect.isawaitable(result):
            result = await result
        result = dict(result)
        if self._on_progress is not None:
            for event in result.get("progress") or []:
                self._on_progress(event)
        return result

    async def _run_cli_subprocess(self, request: dict[str, Any]) -> dict[str, Any]:
        """Lanza el CLI Node y devuelve su resultado (parseando el progreso)."""
        with tempfile.TemporaryDirectory(prefix="laina-render-") as tmp_dir:
            tmp = Path(tmp_dir)
            request_path = tmp / "request.json"
            request_path.write_text(
                json.dumps(request, ensure_ascii=False), encoding="utf-8"
            )

            command = [self._node_executable, str(self._cli_path), str(request_path)]
            try:
                process = await asyncio.create_subprocess_exec(
                    *command,
                    cwd=str(resources_root() / "render"),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            except OSError as exc:
                raise RemotionWorkerError(
                    f"No se pudo lanzar el CLI de render: {exc}",
                    code="RENDER_WORKER_ERROR",
                ) from exc

            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=self._timeout_sec
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                raise RemotionWorkerError(
                    "El render agotó el tiempo límite.",
                    code="RENDER_TIMEOUT",
                )

            if process.returncode != 0:
                detail = stderr.decode(errors="replace").strip()
                result = parse_cli_output(stdout.decode(errors="replace"))
                if not result.get("ok") and result.get("error"):
                    error = result["error"]
                    error["message"] = (
                        f"{error['message']}"
                        + (f" (stderr: {detail})" if detail else "")
                    )
                    return result
                raise RemotionWorkerError(
                    f"El CLI de render terminó con error (exit={process.returncode}). "
                    f"{detail or stdout.decode(errors='replace').strip()}",
                    code="RENDER_WORKER_ERROR",
                )

            return parse_cli_output(stdout.decode(errors="replace"))


__all__ = [
    "DEFAULT_CHROME_MODE",
    "DEFAULT_CODEC",
    "DEFAULT_CONCURRENCY",
    "DEFAULT_HARDWARE_ACCELERATION",
    "DEFAULT_MAX_OOM_RETRIES",
    "DEFAULT_TIMEOUT_SEC",
    "DEFAULT_VIDEO_BITRATE",
    "RemotionRenderError",
    "RemotionRenderer",
    "RemotionWorkerError",
    "RenderError",
    "RenderOOMError",
    "SOFTWARE_FALLBACK_PROFILE",
    "default_cli_path",
    "default_entry_point",
    "is_gpu_error",
    "parse_cli_output",
    "parse_progress_line",
    "resolve_render_root",
]

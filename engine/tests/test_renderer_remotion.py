"""Pruebas de ``RemotionRenderer`` (sin Node, sin GPU, sin red).

El proveedor no importa Remotion ni lanza el CLI en el proceso principal: delega
en un ``runner`` inyectable que emula la respuesta del subproceso Node. Se
valida el parseo del progreso JSON línea por línea, la construcción de la
petición y el reintento único con perfil de software
(``hardwareAcceleration: 'disable'``, concurrencia ``1``) tras un error simulado
de GPU/NVENC.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from engine.core.models.job import FallbackProfile
from engine.providers.renderer_remotion import (
    DEFAULT_CHROME_MODE,
    DEFAULT_CODEC,
    DEFAULT_CONCURRENCY,
    DEFAULT_HARDWARE_ACCELERATION,
    DEFAULT_VIDEO_BITRATE,
    RemotionRenderError,
    RemotionRenderer,
    RenderError,
    RenderOOMError,
    SOFTWARE_FALLBACK_PROFILE,
    default_cli_path,
    default_entry_point,
    is_gpu_error,
    parse_cli_output,
    parse_progress_line,
)
from engine.providers.script_mock import MockScriptProvider


def run(coro: Any) -> Any:
    return asyncio.run(coro)


@pytest.fixture()
def storyboard() -> Any:
    return run(MockScriptProvider().generate(topic="Cómo ahorrar energía en casa"))


def success_result(output: str = "C:/out/video.mp4") -> dict[str, Any]:
    return {"ok": True, "output": output}


def gpu_error_result(
    message: str = "h264_nvenc: CUDA out of memory", gpu: bool = True
) -> dict[str, Any]:
    return {"ok": False, "error": {"code": "RENDER_GPU_ERROR", "message": message, "gpu": gpu}}


def generic_error_result(
    message: str = "composición no encontrada",
) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"code": "RENDER_COMPOSITION_ERROR", "message": message, "gpu": False},
    }


# -- parseo de progreso ------------------------------------------------


def test_parse_progress_line_json_and_noise() -> None:
    event = parse_progress_line('{"type": "progress", "progress": 0.5}')
    assert event == {"type": "progress", "progress": 0.5}
    assert parse_progress_line("") is None
    assert parse_progress_line("texto sin JSON") is None
    assert parse_progress_line("42") is None


def test_parse_cli_output_done_collects_progress() -> None:
    stdout = "\n".join(
        [
            '{"type": "bundle-progress", "progress": 1}',
            '{"type": "progress", "renderedFrames": 10, "encodedFrames": 8, "progress": 0.5, "stage": "encoding"}',
            '{"type": "progress", "renderedFrames": 20, "encodedFrames": 20, "progress": 1, "stage": "muxing"}',
            '{"type": "done", "output": "C:/out/video.mp4"}',
        ]
    )
    result = parse_cli_output(stdout)
    assert result["ok"] is True
    assert result["output"] == "C:/out/video.mp4"
    assert len(result["progress"]) == 2
    assert result["progress"][0]["progress"] == 0.5


def test_parse_cli_output_error_with_gpu_flag() -> None:
    stdout = '{"type": "error", "code": "RENDER_GPU_ERROR", "message": "NVENC falló", "gpu": true}'
    result = parse_cli_output(stdout)
    assert result["ok"] is False
    assert result["error"]["code"] == "RENDER_GPU_ERROR"
    assert result["error"]["gpu"] is True


def test_parse_cli_output_empty_is_worker_error() -> None:
    result = parse_cli_output("")
    assert result["ok"] is False
    assert result["error"]["code"] == "RENDER_WORKER_ERROR"
    assert result["error"]["gpu"] is False


def test_is_gpu_error() -> None:
    assert is_gpu_error({"gpu": True})
    assert is_gpu_error({"code": "OOM_ERROR"})
    assert is_gpu_error({"code": "RENDER_GPU_ERROR"})
    assert is_gpu_error({"message": "h264_nvenc falló por CUDA out of memory"})
    assert not is_gpu_error({"gpu": False, "message": "composición no encontrada"})
    assert not is_gpu_error({})


# -- RemotionRenderer ------------------------------------------------


def test_render_success_returns_output_and_builds_default_request(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return success_result(str(tmp_path / "video.mp4"))

    provider = RemotionRenderer(runner=fake_runner)
    output = run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert output == str(tmp_path / "video.mp4")
    assert len(requests) == 1
    request = requests[0]
    assert request["codec"] == DEFAULT_CODEC
    assert request["chromeMode"] == DEFAULT_CHROME_MODE
    assert request["hardwareAcceleration"] == DEFAULT_HARDWARE_ACCELERATION
    assert request["videoBitrate"] == DEFAULT_VIDEO_BITRATE
    assert request["concurrency"] == DEFAULT_CONCURRENCY
    # El storyboard se serializa como input props compatibles con la composición.
    assert request["storyboard"]["id"] == storyboard.id
    assert request["storyboard"]["fps"] == 30
    assert request["storyboard"]["resolution"] == {"width": 1080, "height": 1920}
    assert len(request["storyboard"]["scenes"]) == len(storyboard.scenes)
    assert Path(request["outputPath"]).is_absolute()


def test_render_gpu_error_falls_back_to_software_once(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        if len(requests) == 1:
            return gpu_error_result()
        return success_result(str(tmp_path / "video.mp4"))

    provider = RemotionRenderer(runner=fake_runner)
    output = run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert output == str(tmp_path / "video.mp4")
    assert len(requests) == 2
    # Primer intento con NVENC...
    assert requests[0]["hardwareAcceleration"] == "if-possible"
    assert requests[0]["concurrency"] == DEFAULT_CONCURRENCY
    # ...y reintento único en software.
    assert requests[1]["hardwareAcceleration"] == "disable"
    assert requests[1]["concurrency"] == 1
    assert requests[1]["videoBitrate"] == requests[0]["videoBitrate"]
    # El perfil ligero queda expuesto para el pipeline.
    assert provider.last_fallback_profile is not None
    assert provider.last_fallback_profile["phase"] == "render"
    assert provider.last_fallback_profile["render_hardware_acceleration"] == "disable"
    assert provider.last_fallback_profile["render_concurrency"] == 1


def test_render_gpu_error_retries_at_most_once_then_fails(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return gpu_error_result()

    provider = RemotionRenderer(runner=fake_runner, max_oom_retries=1)
    with pytest.raises(RenderOOMError) as exc:
        run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert exc.value.code == "OOM_ERROR"
    assert len(requests) == 2  # intento inicial + un único reintento


def test_render_gpu_error_without_retries_fails_immediately(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return gpu_error_result()

    provider = RemotionRenderer(runner=fake_runner, max_oom_retries=0)
    with pytest.raises(RenderOOMError):
        run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))
    assert len(requests) == 1


def test_render_non_gpu_error_does_not_retry(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        return generic_error_result()

    provider = RemotionRenderer(runner=fake_runner)
    with pytest.raises(RemotionRenderError) as exc:
        run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert exc.value.code == "RENDER_COMPOSITION_ERROR"
    assert len(requests) == 1
    assert provider.last_fallback_profile is None


def test_render_gpu_error_detected_from_message_without_flag(
    storyboard: Any, tmp_path: Path
) -> None:
    requests: list[dict[str, Any]] = []

    async def fake_runner(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        # Sin flag `gpu`, pero el mensaje menciona NVENC/CUDA: debe reintentar.
        return {
            "ok": False,
            "error": {"code": "RENDER_ENCODE_ERROR", "message": "h264_nvenc: CUDA out of memory", "gpu": False},
        }

    provider = RemotionRenderer(runner=fake_runner)
    with pytest.raises(RenderOOMError):
        run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))
    assert len(requests) == 2


def test_render_invalid_config_raises() -> None:
    with pytest.raises(RenderError) as exc:
        RemotionRenderer(hardware_acceleration="invalid")
    assert exc.value.code == "RENDER_CONFIG_ERROR"

    with pytest.raises(RenderError):
        RemotionRenderer(concurrency=0)
    with pytest.raises(RenderError):
        RemotionRenderer(concurrency=9)


def test_build_fallback_profile_matches_contract() -> None:
    provider = RemotionRenderer()
    profile = provider.build_fallback_profile(reason="Fallo NVENC")
    # Valida contra el modelo generado de contracts/job.schema.json.
    validated = FallbackProfile.model_validate(profile)
    assert validated.phase.value == "render"
    assert validated.render_hardware_acceleration.value == "disable"
    assert validated.render_concurrency == 1
    assert validated.reason == "Fallo NVENC"


def test_software_fallback_profile_contract_shape() -> None:
    assert SOFTWARE_FALLBACK_PROFILE == {
        "render_hardware_acceleration": "disable",
        "render_concurrency": 1,
    }


def test_on_progress_callback_receives_events(
    storyboard: Any, tmp_path: Path
) -> None:
    events: list[dict[str, Any]] = []

    async def fake_runner(_request: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "output": str(tmp_path / "video.mp4"),
            "progress": [
                {"type": "progress", "progress": 0.5},
                {"type": "progress", "progress": 1.0},
            ],
        }

    provider = RemotionRenderer(runner=fake_runner, on_progress=events.append)
    run(provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4"))

    assert [e["progress"] for e in events] == [0.5, 1.0]


# -- resolución de rutas (cero rutas absolutas fijas) -----------------


def test_default_cli_path_and_entry_point_exist() -> None:
    cli = default_cli_path()
    entry = default_entry_point()
    assert cli.is_absolute()
    assert entry.is_absolute()
    assert cli.name == "render-video.ts"
    assert entry.name == "index.ts"
    # Apuntan a archivos reales del checkout (el CLI existe desde T-008).
    assert cli.is_file()
    assert entry.is_file()


def test_request_is_json_serializable(storyboard: Any, tmp_path: Path) -> None:
    provider = RemotionRenderer()
    request = provider._build_request(  # noqa: SLF001
        storyboard,
        tmp_path / "video.mp4",
        {"hardware_acceleration": "if-possible", "concurrency": 4},
    )
    # El runner real escribe la petición como JSON: debe serializarse sin error.
    json.dumps(request, ensure_ascii=False)
    assert request["compositionId"] is None  # el CLI infiere la composición del stylePack

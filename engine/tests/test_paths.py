"""Pruebas de resolución de recursos y binarios (desarrollo vs producción).

Cubren ``engine.paths`` y su adopción en ``engine.api.health``,
``engine.api.routes.catalog`` y ``RemotionRenderer`` usando árboles temporales
fuera del repositorio mediante ``LAINA_RESOURCES_DIR``, ``LAINA_NODE_BIN`` y
``LAINA_REMOTION_BROWSER_BIN``, sin depender del ``PATH`` del sistema.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from engine import paths
from engine.api import health
from engine.api.app import create_app
from engine.api.routes.catalog import resolve_catalog_path
from engine.config import Settings
from engine.providers.renderer_remotion import (
    RemotionRenderer,
    default_cli_path,
    default_entry_point,
    resolve_render_root,
)
from engine.providers.script_gemini import default_catalog_path as gemini_catalog_path
from engine.providers.script_mock import MockScriptProvider, _default_catalog_path
from engine.providers.tts_kokoro import default_presets_path

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_CATALOG = REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"
REAL_PRESETS = REPO_ROOT / "presets" / "voices.json"
TOKEN = "token-paths-test"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def make_resources(tmp_path: Path, *, marker: str = "token-temporal") -> Path:
    """Crea un árbol de recursos temporal independiente del repositorio."""
    root = tmp_path / "recursos"
    catalog_target = root / "render" / "src" / "remotion" / "catalog.json"
    catalog_target.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(REAL_CATALOG.read_text(encoding="utf-8"))
    data["colorTokens"] = [marker]
    catalog_target.write_text(json.dumps(data), encoding="utf-8")

    presets_target = root / "presets" / "voices.json"
    presets_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REAL_PRESETS, presets_target)

    (root / "render" / "src" / "cli").mkdir(parents=True, exist_ok=True)
    (root / "render" / "src" / "cli" / "render-video.ts").write_text("// cli", encoding="utf-8")
    (root / "render" / "src" / "index.ts").write_text("// entry", encoding="utf-8")
    return root


class StubWorker:
    gpu_busy = False

    async def stop(self) -> None:
        return None


# -- paths.py ---------------------------------------------------------------


def test_resources_root_prefers_env_and_falls_back_to_catalog_ancestor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "otro"
    custom.mkdir()
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(custom))
    assert paths.resources_root() == custom

    monkeypatch.delenv("LAINA_RESOURCES_DIR", raising=False)
    root = paths.resources_root()
    assert (root / "render" / "src" / "remotion" / "catalog.json").is_file()


def test_resources_root_uses_frozen_executable_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LAINA_RESOURCES_DIR", raising=False)
    (tmp_path / "render").mkdir()
    (tmp_path / "presets").mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "engine.exe"))
    assert paths.resources_root() == tmp_path


def test_resolve_node_executable_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    override = tmp_path / "custom-node.exe"
    monkeypatch.setenv("LAINA_NODE_BIN", str(override))
    assert paths.resolve_node_executable() == str(override)

    monkeypatch.delenv("LAINA_NODE_BIN", raising=False)
    root = tmp_path / "resources"
    bundled = root / "node" / "node.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"fake-node")
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.setattr(paths.shutil, "which", lambda _name: str(tmp_path / "path-node.exe"))
    assert paths.resolve_node_executable() == str(bundled)

    bundled.unlink()
    assert paths.resolve_node_executable() == str(tmp_path / "path-node.exe")

    monkeypatch.setattr(paths.shutil, "which", lambda _name: None)
    assert paths.resolve_node_executable() is None


def test_resolve_browser_executable_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LAINA_REMOTION_BROWSER_BIN", raising=False)
    override = tmp_path / "browser.exe"
    monkeypatch.setenv("LAINA_REMOTION_BROWSER_BIN", str(override))
    assert paths.resolve_remotion_browser_executable() == override

    monkeypatch.delenv("LAINA_REMOTION_BROWSER_BIN", raising=False)
    root = tmp_path / "resources"
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))

    nested = (
        root
        / "render"
        / "node_modules"
        / ".remotion"
        / "chrome-headless-shell"
        / "win64"
        / "chrome-headless-shell.exe"
    )
    nested.parent.mkdir(parents=True)
    nested.write_bytes(b"browser")
    assert paths.resolve_remotion_browser_executable() == nested

    shutil.rmtree(root / "render")
    local_root = root / ".remotion" / "chrome-headless-shell"
    local_root.mkdir(parents=True)
    local_exe = local_root / "chrome-headless-shell.exe"
    local_exe.write_bytes(b"browser")
    assert paths.resolve_remotion_browser_executable() == local_exe

    shutil.rmtree(root)
    local_app = tmp_path / "localappdata"
    app_exe = (
        local_app
        / "remotion"
        / "chrome-headless-shell"
        / "win64"
        / "chrome-headless-shell.exe"
    )
    app_exe.parent.mkdir(parents=True)
    app_exe.write_bytes(b"browser")
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))
    assert paths.resolve_remotion_browser_executable() == app_exe


# -- health.py y catalog.py con recursos temporales -------------------------


def test_health_and_catalog_resolve_temp_resources_without_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_resources(tmp_path)

    node_exe = root / "node" / "node.exe"
    node_exe.parent.mkdir(parents=True)
    node_exe.write_bytes(b"fake-node")

    browser_exe = (
        root
        / "render"
        / "node_modules"
        / ".remotion"
        / "chrome-headless-shell"
        / "win64"
        / "chrome-headless-shell.exe"
    )
    browser_exe.parent.mkdir(parents=True)
    browser_exe.write_bytes(b"fake-browser")

    ffmpeg_exe = (
        root
        / "render"
        / "node_modules"
        / "@remotion"
        / "compositor-win32-x64-musl"
        / "ffmpeg.exe"
    )
    ffmpeg_exe.parent.mkdir(parents=True)
    ffmpeg_exe.write_bytes(b"fake-ffmpeg")

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    (models_dir / "kokoro-v1.0.onnx").write_bytes(b"onnx")
    (models_dir / "voices-v1.0.bin").write_bytes(b"bin")

    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.delenv("LAINA_NODE_BIN", raising=False)
    monkeypatch.delenv("LAINA_REMOTION_BROWSER_BIN", raising=False)
    # PATH simulado: contiene otro ffmpeg, pero nunca node ni ffmpeg reales.
    path_ffmpeg = tmp_path / "pathbin" / "ffmpeg.exe"
    path_ffmpeg.parent.mkdir()
    path_ffmpeg.write_bytes(b"path-ffmpeg")

    def fake_which(name: str) -> str | None:
        return str(path_ffmpeg) if name == "ffmpeg" else None

    monkeypatch.setattr(health.shutil, "which", fake_which)
    monkeypatch.setattr(paths.shutil, "which", fake_which)

    def fake_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="v20.0.0\n", stderr="")

    monkeypatch.setattr(health.subprocess, "run", fake_run)

    settings = Settings(
        laina_data_dir=tmp_path / "data",
        laina_models_dir=models_dir,
        hf_home=tmp_path / "hf",
        laina_session_token=TOKEN,
        laina_engine_port=0,
    )

    assert resolve_catalog_path() == root / "render" / "src" / "remotion" / "catalog.json"
    assert default_presets_path() == root / "presets" / "voices.json"
    assert gemini_catalog_path() == root / "render" / "src" / "remotion" / "catalog.json"
    assert _default_catalog_path() == root / "render" / "src" / "remotion" / "catalog.json"

    assert health.check_node().available is True
    assert health.check_node().path == str(node_exe)
    browser_status = health.check_remotion_browser()
    assert browser_status.available is True
    assert browser_status.path == str(browser_exe)
    ffmpeg_status = health.check_ffmpeg()
    assert ffmpeg_status.available is True
    assert ffmpeg_status.path == str(ffmpeg_exe)
    assert health.check_kokoro_model(settings).available is True

    app = create_app(settings=settings, job_worker=StubWorker())
    with TestClient(app) as client:
        health_response = client.get("/health")
        assert health_response.status_code == 200
        body = health_response.json()
        deps = body["dependencies"]
        assert deps["node"]["available"] is True
        assert deps["node"]["path"] == str(node_exe)
        assert deps["remotion_browser"]["available"] is True
        assert deps["remotion_browser"]["path"] == str(browser_exe)
        assert deps["ffmpeg"]["available"] is True
        assert deps["ffmpeg"]["path"] == str(ffmpeg_exe)
        assert deps["kokoro_model"]["available"] is True

        catalog_response = client.get(
            "/catalog", headers={"Authorization": f"Bearer {TOKEN}"}
        )
        assert catalog_response.status_code == 200, catalog_response.text
        assert catalog_response.json()["colorTokens"] == ["token-temporal"]


def test_ffmpeg_candidates_prioritize_bundled_over_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_resources(tmp_path)
    bundled = (
        root
        / "render"
        / "node_modules"
        / "@remotion"
        / "compositor-win32-x64-musl"
        / "ffmpeg.exe"
    )
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"bundled")
    path_ffmpeg = tmp_path / "path-ffmpeg.exe"
    path_ffmpeg.write_bytes(b"path")

    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.setattr(health.shutil, "which", lambda name: str(path_ffmpeg) if name == "ffmpeg" else None)
    candidates = health._ffmpeg_candidates()  # noqa: SLF001
    assert candidates[0] == bundled
    assert health.check_ffmpeg().path == str(bundled)


# -- renderer_remotion.py ---------------------------------------------------


def test_renderer_resolves_render_root_node_and_browser_from_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_resources(tmp_path)
    node_override = tmp_path / "node-custom" / "node.exe"
    browser_override = tmp_path / "browser-custom.exe"
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.setenv("LAINA_NODE_BIN", str(node_override))
    monkeypatch.setenv("LAINA_REMOTION_BROWSER_BIN", str(browser_override))
    monkeypatch.setattr(paths.shutil, "which", lambda _name: None)

    assert resolve_render_root() == root
    assert default_cli_path() == root / "render" / "src" / "cli" / "render-video.ts"
    assert default_entry_point() == root / "render" / "src" / "index.ts"

    storyboard = run(
        MockScriptProvider(catalog_path=root / "render" / "src" / "remotion" / "catalog.json").generate(
            topic="Tema de prueba"
        )
    )
    provider = RemotionRenderer(runner=lambda _request: {"ok": True})
    request = provider._build_request(  # noqa: SLF001
        storyboard,
        tmp_path / "video.mp4",
        {"hardware_acceleration": "if-possible", "concurrency": 4},
    )
    assert provider._node_executable == str(node_override)  # noqa: SLF001
    assert request["browserExecutable"] == str(browser_override)
    json.dumps(request)


def test_renderer_spawns_node_with_render_cwd_and_browser_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_resources(tmp_path)
    node_override = tmp_path / "node-custom" / "node.exe"
    browser_override = tmp_path / "browser-custom.exe"
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.setenv("LAINA_NODE_BIN", str(node_override))
    monkeypatch.setenv("LAINA_REMOTION_BROWSER_BIN", str(browser_override))

    captured: dict[str, Any] = {}

    class FakeProcess:
        returncode = 0

        async def communicate(self) -> tuple[bytes, bytes]:
            return b'{"type": "done", "output": "C:/out/video.mp4"}\n', b""

    async def fake_create_subprocess_exec(*args: Any, **kwargs: Any) -> FakeProcess:
        captured["args"] = args
        captured["kwargs"] = kwargs
        request_path = Path(args[2])
        captured["request"] = json.loads(request_path.read_text(encoding="utf-8"))
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    storyboard = run(
        MockScriptProvider(catalog_path=root / "render" / "src" / "remotion" / "catalog.json").generate(
            topic="Tema de prueba"
        )
    )
    provider = RemotionRenderer()
    result = run(
        provider.render(storyboard=storyboard, output_path=tmp_path / "video.mp4")
    )

    assert result == "C:/out/video.mp4"
    args = captured["args"]
    assert args[0] == str(node_override)
    assert Path(args[1]) == root / "render" / "src" / "cli" / "render-video.ts"
    assert Path(captured["kwargs"]["cwd"]) == root / "render"
    assert captured["request"]["browserExecutable"] == str(browser_override)


def test_renderer_omits_browser_executable_when_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_resources(tmp_path)
    monkeypatch.setenv("LAINA_RESOURCES_DIR", str(root))
    monkeypatch.setenv("LAINA_NODE_BIN", str(tmp_path / "node.exe"))
    monkeypatch.delenv("LAINA_REMOTION_BROWSER_BIN", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)

    storyboard = run(
        MockScriptProvider(catalog_path=root / "render" / "src" / "remotion" / "catalog.json").generate(
            topic="Tema de prueba"
        )
    )
    provider = RemotionRenderer(runner=lambda _request: {"ok": True})
    request = provider._build_request(  # noqa: SLF001
        storyboard,
        tmp_path / "video.mp4",
        {"hardware_acceleration": "if-possible", "concurrency": 4},
    )
    assert "browserExecutable" not in request

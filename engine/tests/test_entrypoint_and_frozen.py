"""Pruebas de empaquetado PyInstaller: dispatch, comandos y DLLs CUDA frozen."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from engine import entrypoint
from engine.api import server
from engine.providers.transcriber_whisper import (
    build_whisper_worker_command,
    worker_creation_flags,
)
from engine.workers import whisper_worker


def test_build_worker_command_normal_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    request_path = tmp_path / "request.json"
    response_path = tmp_path / "response.json"

    command = build_whisper_worker_command(request_path, response_path)

    assert command == [
        sys.executable,
        "-m",
        "engine.workers.whisper_worker",
        str(request_path),
        str(response_path),
    ]


def test_build_worker_command_frozen_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = tmp_path / "laina-engine.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))
    request_path = tmp_path / "request.json"
    response_path = tmp_path / "response.json"

    command = build_whisper_worker_command(request_path, response_path)

    assert command == [
        str(executable),
        "--whisper-worker",
        str(request_path),
        str(response_path),
    ]


def test_worker_creation_flags_uses_no_window_on_windows() -> None:
    if os.name != "nt":
        pytest.skip("CREATE_NO_WINDOW solo aplica en Windows")
    expected = int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    assert worker_creation_flags() == expected


def test_entrypoint_dispatches_whisper_worker_without_server(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker_calls: list[list[str]] = []

    def fake_whisper_main(argv: list[str]) -> int:
        worker_calls.append(list(argv))
        return 7

    def fail_server_main(_argv: list[str] | None = None) -> int:
        raise AssertionError("No debe arrancar FastAPI/Uvicorn en modo worker")

    monkeypatch.setattr(whisper_worker, "main", fake_whisper_main)
    monkeypatch.setattr(server, "main", fail_server_main)

    exit_code = entrypoint.main(["--whisper-worker", "req.json", "res.json"])

    assert exit_code == 7
    assert worker_calls == [["req.json", "res.json"]]


def test_entrypoint_delegates_default_mode_to_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server_calls: list[list[str] | None] = []

    def fake_server_main(argv: list[str] | None = None) -> int:
        server_calls.append(argv)
        return 3

    monkeypatch.setattr(server, "main", fake_server_main)

    exit_code = entrypoint.main(["--generate-token"])

    assert exit_code == 3
    assert server_calls == [["--generate-token"]]


def test_server_main_dispatches_whisper_worker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker_calls: list[list[str]] = []

    def fake_whisper_main(argv: list[str]) -> int:
        worker_calls.append(list(argv))
        return 0

    monkeypatch.setattr(whisper_worker, "main", fake_whisper_main)

    assert server.main(["--whisper-worker", "request.json", "response.json"]) == 0
    assert worker_calls == [["request.json", "response.json"]]


def test_entrypoint_whisper_worker_fake_writes_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LAINA_WHISPER_FAKE", "1")
    request_path = tmp_path / "request.json"
    response_path = tmp_path / "response.json"
    request_path.write_text(
        json.dumps({"audio_path": str(tmp_path / "x.wav")}), encoding="utf-8"
    )

    exit_code = entrypoint.main(
        ["--whisper-worker", str(request_path), str(response_path)]
    )

    assert exit_code == 0
    payload: dict[str, Any] = json.loads(response_path.read_text(encoding="utf-8"))
    assert "captions" in payload
    assert len(payload["captions"]) == 3


def test_register_cuda_dll_directories_frozen_uses_meipass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.name != "nt":
        pytest.skip("os.add_dll_directory solo existe en Windows")

    cublas_bin = tmp_path / "nvidia" / "cublas" / "bin"
    cudnn_bin = tmp_path / "nvidia" / "cudnn" / "bin"
    cublas_bin.mkdir(parents=True)
    cudnn_bin.mkdir(parents=True)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name: None)

    registered = whisper_worker.register_cuda_dll_directories()

    assert str(cublas_bin) in registered
    assert str(cudnn_bin) in registered
    assert str(tmp_path) in registered
    assert len(registered) == len(set(registered))

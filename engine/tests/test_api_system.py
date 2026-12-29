"""Pruebas del núcleo FastAPI, autenticación, ``/health``, ``/shutdown``, ``/catalog`` y servidor dinámico."""

from __future__ import annotations

import io
import json
import os
import queue
import sqlite3
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api import health
from engine.api.app import create_app
from engine.api.auth import UNAUTHORIZED_CODE
from engine.api.errors import APIError
from engine.api.events import EventBus
from engine.api.health import (
    check_kokoro_model,
    check_remotion_browser,
    check_sqlite,
    check_whisper_model,
    probe_gpu,
)
from engine.api.schemas import (
    CatalogReloadResponse,
    CatalogResponse,
    DependencyStatus,
    ErrorResponse,
    GpuStatus,
    HealthResponse,
    ShutdownResponse,
    StylePackImportResponse,
)
from engine.api.server import (
    create_loopback_socket,
    format_listening_event,
    resolve_settings_with_token,
)
from engine.config import Settings, clear_settings_cache
from engine.core.errors import CatalogValidationError
from engine.core.models.event import Event, EventType

TOKEN = "token-sesion-prueba-8f2c1e"
ENGINE_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


def make_settings(tmp_path: Path, *, token: str | None = TOKEN) -> Settings:
    kwargs: dict[str, Any] = {
        "laina_data_dir": tmp_path / "data",
        "laina_models_dir": tmp_path / "models",
        "hf_home": tmp_path / "hf-cache",
        "laina_engine_port": 0,
    }
    if token is not None:
        kwargs["laina_session_token"] = token
    return Settings(**kwargs)


class StubWorker:
    """Worker inerte para pruebas de solo lectura (sin bucle en segundo plano)."""

    gpu_busy = False

    async def stop(self) -> None:
        return None


def make_app(
    tmp_path: Path,
    *,
    token: str | None = TOKEN,
    **kwargs: Any,
) -> FastAPI:
    settings = kwargs.pop("settings", None) or make_settings(tmp_path, token=token)
    kwargs.setdefault("job_worker", StubWorker())
    return create_app(settings=settings, **kwargs)


def _available(detail: str = "disponible") -> DependencyStatus:
    return DependencyStatus(available=True, path="C:/fake", detail=detail)


def _unavailable(detail: str = "ausente") -> DependencyStatus:
    return DependencyStatus(available=False, path=None, detail=detail)


# -- /health ---------------------------------------------------------------


def test_health_accessible_with_and_without_token_without_gpu(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Ausencia total de nvidia-smi: el health check debe seguir respondiendo 200.
    def _no_nvidia(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("nvidia-smi no instalado")

    monkeypatch.setattr(health.subprocess, "run", _no_nvidia)
    app = make_app(tmp_path)

    with TestClient(app) as client:
        for headers in ({}, {"Authorization": f"Bearer {TOKEN}"}, {"Authorization": "Bearer incorrecto"}):
            response = client.get("/health", headers=headers)
            assert response.status_code == 200, response.text
            body = HealthResponse.model_validate(response.json())
            assert body.schema_version == "1.0.0"
            assert body.status in ("ok", "degraded")
            assert body.data_dir_ready is True
            assert body.engine_version
            assert body.gpu.cuda_available is False
            assert set(body.dependencies.model_dump()) == {
                "sqlite",
                "kokoro_model",
                "whisper_model",
                "node",
                "remotion_browser",
                "ffmpeg",
            }
            # scipy/torch/faster-whisper no deben cargarse en el proceso principal.
            assert "torch" not in sys.modules
            assert "faster_whisper" not in sys.modules


def test_health_ok_only_when_data_dir_and_six_dependencies_available(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "check_sqlite",
        "check_kokoro_model",
        "check_whisper_model",
        "check_node",
        "check_remotion_browser",
        "check_ffmpeg",
    ):
        monkeypatch.setattr(
            health,
            name,
            lambda *_a, _name=name, **_k: _available(_name),
        )
    monkeypatch.setattr(
        health,
        "probe_gpu",
        lambda busy=False: GpuStatus(
            cuda_available=True,
            name="NVIDIA GeForce RTX 3060 Ti",
            vram_total_mb=8192,
            vram_free_mb=7000,
            busy=busy,
        ),
    )
    app = make_app(tmp_path)

    with TestClient(app) as client:
        ok = client.get("/health")
        assert ok.status_code == 200
        ok_body = HealthResponse.model_validate(ok.json())
        assert ok_body.status == "ok"
        assert ok_body.gpu.cuda_available is True
        assert all(
            getattr(ok_body.dependencies, field).available
            for field in (
                "sqlite",
                "kokoro_model",
                "whisper_model",
                "node",
                "remotion_browser",
                "ffmpeg",
            )
        )

        monkeypatch.setattr(health, "check_ffmpeg", lambda *_a, **_k: _unavailable())
        degraded = client.get("/health")
        assert degraded.status_code == 200
        degraded_body = HealthResponse.model_validate(degraded.json())
        assert degraded_body.status == "degraded"
        assert degraded_body.dependencies.ffmpeg.available is False


def test_health_reads_gpu_busy_from_job_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[bool] = []

    def fake_probe(busy: bool = False) -> GpuStatus:
        captured.append(busy)
        return GpuStatus(cuda_available=False, busy=busy)

    monkeypatch.setattr(health, "probe_gpu", fake_probe)

    class FakeWorker:
        gpu_busy = True

    app = make_app(tmp_path, job_worker=FakeWorker())
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json()["gpu"]["busy"] is True
    assert captured and captured[-1] is True


def test_probe_gpu_parses_nvidia_smi_and_handles_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[str]] = []

    def fake_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(
            args=command,
            returncode=0,
            stdout="NVIDIA GeForce RTX 3060 Ti, 8192, 7000\n",
            stderr="",
        )

    monkeypatch.setattr(health.subprocess, "run", fake_run)
    status = probe_gpu(busy=True)
    assert status.cuda_available is True
    assert status.name == "NVIDIA GeForce RTX 3060 Ti"
    assert status.vram_total_mb == 8192
    assert status.vram_free_mb == 7000
    assert status.busy is True
    assert calls and calls[0][0] == "nvidia-smi"

    def fail_run(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError("no nvidia-smi")

    monkeypatch.setattr(health.subprocess, "run", fail_run)
    absent = probe_gpu(busy=True)
    assert absent.cuda_available is False
    assert absent.name is None
    assert absent.busy is True

    def error_run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=command, returncode=9, stdout="", stderr="err")

    monkeypatch.setattr(health.subprocess, "run", error_run)
    failed = probe_gpu()
    assert failed.cuda_available is False
    assert failed.busy is False


def test_health_dependency_checks_for_models_and_browser(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    assert check_sqlite().available is True
    assert check_kokoro_model(settings).available is False

    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "kokoro-v1.0.onnx").write_bytes(b"fake-onnx")
    (models_dir / "voices-v1.0.bin").write_bytes(b"fake-voices")
    assert check_kokoro_model(settings).available is True

    assert check_whisper_model(settings).available is False
    snapshot = (
        tmp_path
        / "hf-cache"
        / "hub"
        / "models--Systran--faster-whisper-large-v3"
        / "snapshots"
        / "abc123"
    )
    snapshot.mkdir(parents=True, exist_ok=True)
    (snapshot / "model.bin").write_bytes(b"fake-whisper")
    whisper_status = check_whisper_model(settings)
    assert whisper_status.available is True
    assert whisper_status.path and whisper_status.path.endswith("model.bin")

    browser_root = tmp_path / "browser" / "chrome-headless-shell"
    (browser_root / "win64").mkdir(parents=True, exist_ok=True)
    assert check_remotion_browser([browser_root]).available is False
    (browser_root / "win64" / "chrome-headless-shell.exe").write_bytes(b"exe")
    browser_status = check_remotion_browser([browser_root])
    assert browser_status.available is True
    assert browser_status.path and browser_status.path.endswith("chrome-headless-shell.exe")


# -- /catalog --------------------------------------------------------------


def test_catalog_requires_token_and_returns_lists_with_ids(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        for headers in ({}, {"Authorization": "Bearer incorrecto"}):
            denied = client.get("/catalog", headers=headers)
            assert denied.status_code == 401
            body = ErrorResponse.model_validate(denied.json())
            assert body.code == UNAUTHORIZED_CODE
            assert body.schema_version == "1.0.0"
            assert body.details is None
            assert TOKEN not in denied.text
            assert "incorrecto" not in denied.text

        response = client.get("/catalog", headers={"Authorization": f"Bearer {TOKEN}"})
        assert response.status_code == 200, response.text
        raw = response.json()
        catalog = CatalogResponse.model_validate(raw)
        assert catalog.schema_version == "1.0.0"
        for section in ("stylePacks", "templates", "characters", "props", "cards"):
            assert isinstance(raw[section], list)
            assert raw[section], f"{section} no debe estar vacío"
            assert all(isinstance(item, dict) and item.get("id") for item in raw[section])

        style_ids = {item["id"] for item in raw["stylePacks"]}
        assert {"editorial", "neobrutalism"} <= style_ids
        assert {item["id"] for item in raw["templates"]} == {"vertical-explainer"}
        assert {item["id"] for item in raw["characters"]} == {"lumi"}
        assert {item["id"] for item in raw["props"]} == {"lightbulb", "megaphone"}
        assert {item["id"] for item in raw["cards"]} == {"headline-card"}
        assert raw["colorTokens"] == [
            "background",
            "surface",
            "ink",
            "primary",
            "accent",
            "highlight",
            "muted",
        ]
        assert raw["angles"] == ["front", "side", "3/4"]
        assert raw["expressions"] == ["neutral", "happy", "surprised", "thinking"]
        assert raw["poses"] == ["standing", "wave", "point", "think"]


def test_catalog_missing_file_returns_error_response(tmp_path: Path) -> None:
    app = make_app(tmp_path, catalog_path=tmp_path / "no-existe.json")
    with TestClient(app) as client:
        response = client.get("/catalog", headers={"Authorization": f"Bearer {TOKEN}"})
        assert response.status_code == 500
        body = ErrorResponse.model_validate(response.json())
        assert body.code == "INTERNAL_ERROR"


# -- /shutdown -------------------------------------------------------------


def test_shutdown_requires_token_emits_event_stops_worker_and_checkpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeWorker:
        gpu_busy = False

        def __init__(self) -> None:
            self.stopped = False

        async def stop(self) -> None:
            self.stopped = True

    worker = FakeWorker()
    bus = EventBus()
    emitted: list[Event] = []
    original_emit = bus.emit

    def spy_emit(type_: Any, message: str, **kwargs: Any) -> Event:
        event = original_emit(type_, message, **kwargs)
        emitted.append(event)
        return event

    monkeypatch.setattr(bus, "emit", spy_emit)

    from engine.api.routes import system as system_routes

    checkpoint_calls: list[Any] = []
    original_checkpoint = system_routes.checkpoint_wal

    def spy_checkpoint(engine: Any) -> None:
        checkpoint_calls.append(engine)
        original_checkpoint(engine)

    monkeypatch.setattr(system_routes, "checkpoint_wal", spy_checkpoint)
    hook_calls: list[str] = []

    app = make_app(
        tmp_path,
        event_bus=bus,
        job_worker=worker,
        shutdown_hook=lambda: hook_calls.append("hook"),
    )

    with TestClient(app) as client:
        denied = client.post("/shutdown")
        assert denied.status_code == 401
        assert ErrorResponse.model_validate(denied.json()).code == UNAUTHORIZED_CODE
        assert worker.stopped is False
        assert hook_calls == []
        assert emitted == []

        response = client.post(
            "/shutdown",
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert response.status_code == 202, response.text
        body = ShutdownResponse.model_validate(response.json())
        assert body.schema_version == "1.0.0"
        assert body.accepted is True
        assert body.message

        assert worker.stopped is True
        assert hook_calls == ["hook"]
        assert len(emitted) == 1
        assert emitted[0].type is EventType.engine_shutting_down
        assert emitted[0].schema_version == "1.0.0"
        Event.model_validate_json(emitted[0].model_dump_json())
        assert len(checkpoint_calls) == 1
        assert checkpoint_calls[0] is app.state.db_engine


# -- lifespan, errores y schemas ------------------------------------------


def test_lifespan_runs_migrations_and_closes_engine(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from engine.api import app as app_module

    migration_calls: list[str] = []
    original_migrations = app_module.run_migrations

    def spy_migrations(db_url: str) -> None:
        migration_calls.append(db_url)
        original_migrations(db_url)

    checkpoint_calls: list[Any] = []
    original_checkpoint = app_module.checkpoint_wal

    def spy_checkpoint(engine: Any) -> None:
        checkpoint_calls.append(engine)
        original_checkpoint(engine)

    created_engines: list[Any] = []
    original_create_engine = app_module.create_db_engine

    def spy_create_engine(db_url: str) -> Any:
        engine = original_create_engine(db_url)
        created_engines.append(engine)
        return engine

    monkeypatch.setattr(app_module, "run_migrations", spy_migrations)
    monkeypatch.setattr(app_module, "checkpoint_wal", spy_checkpoint)
    monkeypatch.setattr(app_module, "create_db_engine", spy_create_engine)
    dispose_calls: list[bool] = []

    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert len(migration_calls) == 1
        assert len(created_engines) == 1
        engine = app.state.db_engine
        assert engine is created_engines[0]
        assert app.state.project_repo is not None
        assert app.state.job_repo is not None
        original_dispose = engine.dispose

        def spy_dispose(*args: Any, **kwargs: Any) -> None:
            dispose_calls.append(True)
            original_dispose(*args, **kwargs)

        monkeypatch.setattr(engine, "dispose", spy_dispose)

    assert len(checkpoint_calls) == 1
    assert checkpoint_calls[0] is engine
    assert dispose_calls == [True]
    db_path = Path(app.state.settings.laina_data_dir) / "laina.sqlite3"
    assert db_path.is_file()
    connection = sqlite3.connect(db_path)
    try:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    finally:
        connection.close()
    assert {"projects", "jobs"} <= tables


def test_uniform_error_response_for_404_422_500_and_api_error(tmp_path: Path) -> None:
    app = make_app(tmp_path)

    @app.get("/boom")
    async def boom() -> dict[str, bool]:
        raise RuntimeError("fallo interno simulado")

    @app.get("/catalog-invalid")
    async def catalog_invalid() -> dict[str, bool]:
        raise CatalogValidationError(["scene.composition.template: inexistente 'x'"])

    @app.get("/bad-request")
    async def bad_request() -> dict[str, bool]:
        raise APIError(400, "BAD_REQUEST", "Solicitud mal formada.", "detalle")

    @app.get("/items/{item_id}")
    async def get_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    with TestClient(app, raise_server_exceptions=False) as client:
        not_found = client.get("/ruta-inexistente")
        assert not_found.status_code == 404
        nf = ErrorResponse.model_validate(not_found.json())
        assert nf.code == "NOT_FOUND"

        validation = client.get("/items/no-es-entero")
        assert validation.status_code == 422
        val = ErrorResponse.model_validate(validation.json())
        assert val.code == "VALIDATION_ERROR"
        assert val.details

        catalog_error = client.get("/catalog-invalid")
        assert catalog_error.status_code == 422
        cat = ErrorResponse.model_validate(catalog_error.json())
        assert cat.code == "CATALOG_VALIDATION_ERROR"
        assert "template" in (cat.details or "")

        bad = client.get("/bad-request")
        assert bad.status_code == 400
        assert ErrorResponse.model_validate(bad.json()).code == "BAD_REQUEST"

        server_error = client.get("/boom")
        assert server_error.status_code == 500
        internal = ErrorResponse.model_validate(server_error.json())
        assert internal.code == "INTERNAL_ERROR"
        assert internal.schema_version == "1.0.0"

        for response in (not_found, validation, catalog_error, bad, server_error):
            assert set(response.json()) == {"schema_version", "code", "message", "details"}


def test_request_and_response_schemas_reject_extra_fields() -> None:
    with pytest.raises(Exception):
        ErrorResponse.model_validate(
            {"schema_version": "1.0.0", "code": "X", "message": "m", "extra": 1}
        )
    with pytest.raises(Exception):
        HealthResponse.model_validate({"status": "ok"})
    with pytest.raises(Exception):
        ShutdownResponse.model_validate(
            {"schema_version": "1.0.0", "accepted": True, "message": "ok", "extra": True}
        )


# -- server.py -------------------------------------------------------------


def test_server_loopback_socket_and_listening_json() -> None:
    sock = create_loopback_socket(0)
    try:
        host, port = sock.getsockname()[:2]
        assert host == "127.0.0.1"
        assert isinstance(port, int) and port > 0
    finally:
        sock.close()

    line = format_listening_event(43210)
    assert line == '{"event":"engine.listening","host":"127.0.0.1","port":43210}'
    assert json.loads(line) == {
        "event": "engine.listening",
        "host": "127.0.0.1",
        "port": 43210,
    }


def test_resolve_settings_with_token_requires_token_unless_generate(
    tmp_path: Path,
) -> None:
    settings = make_settings(tmp_path, token=None)
    assert resolve_settings_with_token(settings, generate_token=False) is None
    generated = resolve_settings_with_token(settings, generate_token=True)
    assert generated is not None
    token = generated.laina_session_token
    assert token is not None and token.get_secret_value()


def test_server_process_binds_dynamic_port_and_announces_json(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.pop("LAINA_SESSION_TOKEN", None)
    env["LAINA_SESSION_TOKEN"] = TOKEN
    env["LAINA_ENGINE_PORT"] = "0"
    env["LAINA_DATA_DIR"] = str(tmp_path / "data")
    env["LAINA_MODELS_DIR"] = str(tmp_path / "models")
    env["HF_HOME"] = str(tmp_path / "hf-cache")

    process = subprocess.Popen(
        [sys.executable, "-m", "engine.api.server"],
        cwd=str(ENGINE_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines: queue.Queue[str] = queue.Queue()

    def _read_first_line() -> None:
        line = process.stdout.readline() if process.stdout is not None else ""
        lines.put(line)

    reader = threading.Thread(target=_read_first_line, daemon=True)
    reader.start()
    try:
        try:
            first_line = lines.get(timeout=30)
        except queue.Empty:
            pytest.fail("El servidor no anunció engine.listening en 30 s")
        if not first_line:
            stderr = process.stderr.read() if process.stderr is not None else ""
            pytest.fail(f"El servidor terminó antes de anunciar el puerto. stderr={stderr}")

        listening = json.loads(first_line.strip())
        assert listening["event"] == "engine.listening"
        assert listening["host"] == "127.0.0.1"
        port = listening["port"]
        assert isinstance(port, int) and port > 0

        base_url = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base_url, timeout=10.0) as client:
            health_response = client.get("/health")
            assert health_response.status_code == 200
            HealthResponse.model_validate(health_response.json())

            assert client.get("/catalog").status_code == 401
            catalog_response = client.get(
                "/catalog", headers={"Authorization": f"Bearer {TOKEN}"}
            )
            assert catalog_response.status_code == 200
            CatalogResponse.model_validate(catalog_response.json())

            assert client.post("/shutdown").status_code == 401
            shutdown_response = client.post(
                "/shutdown", headers={"Authorization": f"Bearer {TOKEN}"}
            )
            assert shutdown_response.status_code == 202
            assert ShutdownResponse.model_validate(shutdown_response.json()).accepted is True

        assert process.wait(timeout=20) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()


def test_server_process_fails_without_session_token(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.pop("LAINA_SESSION_TOKEN", None)
    env["LAINA_ENGINE_PORT"] = "0"
    env["LAINA_DATA_DIR"] = str(tmp_path / "data")
    env["LAINA_MODELS_DIR"] = str(tmp_path / "models")
    env["HF_HOME"] = str(tmp_path / "hf-cache")

    completed = subprocess.run(
        [sys.executable, "-m", "engine.api.server"],
        cwd=str(ENGINE_DIR),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    assert completed.returncode != 0
    assert "LAINA_SESSION_TOKEN" in completed.stderr
    assert "engine.listening" not in completed.stdout


# -- Catálogo dinámico: reload e importación de Style Packs ---------------

AUTH = {"Authorization": f"Bearer {TOKEN}"}


def style_pack_document(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "schema_version": "1.0.0",
        "id": "mi_estilo",
        "label": "Mi estilo",
        "description": "Style Pack local de prueba.",
        "colors": {
            "background": "#F3EBDD",
            "surface": "#FFFBF4",
            "ink": "#2B2420",
            "primary": "#E85D4A",
            "accent": "#1E6E6A",
            "highlight": "#F2B84B",
            "muted": "#8E7F72",
        },
        "typography": {
            "headingFamily": '"Fraunces", Georgia, serif',
        },
        "assets": {
            "templates": ["vertical-explainer"],
            "characters": ["lumi"],
        },
    }
    document.update(overrides)
    return document


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_catalog_reload_requires_token_and_reports_invalid_packs(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    packs_dir = Path(app.state.settings.laina_data_dir) / "style-packs"
    invalid_dir = packs_dir / "roto"
    invalid_dir.mkdir(parents=True)
    invalid = style_pack_document(id="roto")
    del invalid["colors"]["muted"]
    (invalid_dir / "style.json").write_text(json.dumps(invalid), encoding="utf-8")

    with TestClient(app) as client:
        denied = client.post("/catalog/reload")
        assert denied.status_code == 401
        assert ErrorResponse.model_validate(denied.json()).code == UNAUTHORIZED_CODE

        response = client.post("/catalog/reload", headers=AUTH)
        assert response.status_code == 200, response.text
        report = CatalogReloadResponse.model_validate(response.json())
        assert report.schema_version == "1.0.0"
        assert report.ok is False
        assert report.errors
        assert any("roto/style.json" in issue.path for issue in report.errors)
        assert any("muted" in issue.message for issue in report.errors)
        assert report.loadedStylePacks == []
        style_ids = {item["id"] for item in report.catalog.stylePacks}
        assert {"editorial", "neobrutalism"} <= style_ids
        assert "roto" not in style_ids

        # El error de un paquete local no impide que el catálogo base siga vivo.
        catalog = client.get("/catalog", headers=AUTH)
        assert catalog.status_code == 200


def test_import_style_pack_json_and_zip_update_catalog_in_place(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    packs_dir = Path(app.state.settings.laina_data_dir) / "style-packs"

    with TestClient(app) as client:
        denied = client.post("/catalog/style-packs:import", json=style_pack_document())
        assert denied.status_code == 401

        response = client.post(
            "/catalog/style-packs:import",
            json=style_pack_document(),
            headers=AUTH,
        )
        assert response.status_code == 200, response.text
        imported = StylePackImportResponse.model_validate(response.json())
        assert imported.imported is True
        assert imported.stylePack.id == "mi_estilo"
        assert imported.stylePack.colors.primary == "#E85D4A"
        style_entry = next(
            item for item in imported.catalog.stylePacks if item["id"] == "mi_estilo"
        )
        assert style_entry["colors"]["primary"] == "#E85D4A"
        persisted = packs_dir / "mi_estilo" / "style.json"
        assert persisted.is_file()
        assert json.loads(persisted.read_text(encoding="utf-8"))["id"] == "mi_estilo"

        catalog = client.get("/catalog", headers=AUTH)
        assert catalog.status_code == 200
        assert "mi_estilo" in {item["id"] for item in catalog.json()["stylePacks"]}

        reloaded = client.post("/catalog/reload", headers=AUTH)
        assert reloaded.status_code == 200, reloaded.text
        report = CatalogReloadResponse.model_validate(reloaded.json())
        assert report.ok is True
        assert report.loadedStylePacks == ["mi_estilo"]
        assert any(item["id"] == "mi_estilo" for item in report.catalog.stylePacks)

        # Importación multipart de un .zip con un style.json dentro de una carpeta.
        zip_doc = style_pack_document(id="pack_zip", label="Pack ZIP")
        zip_bytes = make_zip({"pack_zip/style.json": json.dumps(zip_doc).encode("utf-8")})
        zipped = client.post(
            "/catalog/style-packs:import",
            files={"file": ("pack_zip.zip", zip_bytes, "application/zip")},
            headers=AUTH,
        )
        assert zipped.status_code == 200, zipped.text
        zipped_body = StylePackImportResponse.model_validate(zipped.json())
        assert zipped_body.stylePack.id == "pack_zip"
        assert (packs_dir / "pack_zip" / "style.json").is_file()


def test_import_style_pack_rejects_missing_tokens_external_refs_and_zip_traversal(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    packs_dir = Path(app.state.settings.laina_data_dir) / "style-packs"

    with TestClient(app) as client:
        missing = style_pack_document(id="sin_token")
        del missing["colors"]["accent"]
        response = client.post("/catalog/style-packs:import", json=missing, headers=AUTH)
        assert response.status_code == 422
        body = ErrorResponse.model_validate(response.json())
        assert body.code == "CATALOG_VALIDATION_ERROR"
        assert "accent" in (body.details or "")
        assert not (packs_dir / "sin_token").exists()

        external = style_pack_document(id="externo")
        external["typography"] = {"headingFamily": "url(https://evil.example/font.woff2)"}
        response_ext = client.post(
            "/catalog/style-packs:import", json=external, headers=AUTH
        )
        assert response_ext.status_code == 422
        ext_body = ErrorResponse.model_validate(response_ext.json())
        assert ext_body.code == "CATALOG_VALIDATION_ERROR"
        assert "typography" in (ext_body.details or "")
        assert not (packs_dir / "externo").exists()

        traversal_zip = make_zip(
            {
                "../evil.txt": b"escapar",
                "style.json": json.dumps(style_pack_document(id="malo")).encode("utf-8"),
            }
        )
        response_zip = client.post(
            "/catalog/style-packs:import",
            files={"file": ("malo.zip", traversal_zip, "application/zip")},
            headers=AUTH,
        )
        assert response_zip.status_code == 422
        zip_body = ErrorResponse.model_validate(response_zip.json())
        assert zip_body.code == "CATALOG_VALIDATION_ERROR"
        assert "traversal" in (zip_body.details or "").lower()
        assert not (packs_dir / "malo").exists()

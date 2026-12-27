"""Pruebas del puente API de escritorio (T-017): CORS local y endpoint de medios.

Cubre:

- ``CORSMiddleware`` restringido a los 5 orígenes locales explícitos, métodos,
  cabeceras permitidas/expuestas, ``allow_credentials=false`` y ausencia de ``*``.
- ``GET /projects/{project_id}/media`` con autenticación por ``Bearer`` y
  ``?token=``, respuestas ``401``/``404``/``400`` conformes a ``ErrorResponse``,
  streaming completo (``200``) y parcial con ``Range`` (``206``).
- Contención estricta dentro de ``audio/`` y ``output/``: rechazo de ``..``,
  rutas absolutas, escapes por symlinks y extensiones fuera de ``.wav``/``.mp4``.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from engine.api.app import (
    CORS_ALLOW_HEADERS,
    CORS_ALLOW_METHODS,
    CORS_ALLOW_ORIGINS,
    CORS_EXPOSE_HEADERS,
    create_app,
)
from engine.config import Settings, clear_settings_cache

TOKEN = "token-media-cors-4c8a91"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
MEDIA_PATH = "/projects/{project_id}/media"
ALLOWED_ORIGINS = (
    "http://localhost:1420",
    "http://127.0.0.1:1420",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
)


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


class StubWorker:
    """Worker inerte con la superficie usada por el lifespan."""

    gpu_busy = False

    async def stop(self) -> None:
        return None


def make_app(tmp_path: Path) -> FastAPI:
    settings = Settings(
        laina_data_dir=tmp_path / "data",
        laina_models_dir=tmp_path / "models",
        hf_home=tmp_path / "hf-cache",
        laina_engine_port=0,
        laina_session_token=TOKEN,
    )
    return create_app(settings=settings, job_worker=StubWorker())


def assert_error_response(response: Any, status_code: int, code: str) -> None:
    assert response.status_code == status_code, response.text
    body = response.json()
    assert body["schema_version"] == "1.0.0"
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["message"]
    assert set(body) <= {"schema_version", "code", "message", "details"}


def _create_project(client: TestClient) -> tuple[str, Path]:
    response = client.post(
        "/projects",
        json={
            "topic": "Cómo ahorrar energía en casa",
            "title": "Proyecto medios y CORS",
            "stylePack": "editorial",
        },
        headers=HEADERS,
    )
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    workspace = Path(client.app.state.settings.laina_data_dir) / "projects" / project_id
    return project_id, workspace


def _write_media_fixtures(tmp_path: Path) -> tuple[str, Path, bytes, bytes]:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project_id, workspace = _create_project(client)
    wav_bytes = b"RIFF" + bytes(range(256)) + b"WAVEfmt "
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42" + bytes(range(200))
    (workspace / "audio").mkdir(parents=True, exist_ok=True)
    (workspace / "output").mkdir(parents=True, exist_ok=True)
    (workspace / "audio" / "sample.wav").write_bytes(wav_bytes)
    (workspace / "output" / "video.mp4").write_bytes(mp4_bytes)
    return project_id, workspace, wav_bytes, mp4_bytes


# ===========================================================================
# CORS local restringido
# ===========================================================================


def test_cors_constants_are_explicit_and_never_wildcard() -> None:
    assert tuple(CORS_ALLOW_ORIGINS) == ALLOWED_ORIGINS
    assert "*" not in CORS_ALLOW_ORIGINS
    assert set(CORS_ALLOW_METHODS) == {
        "GET",
        "POST",
        "PATCH",
        "DELETE",
        "OPTIONS",
    }
    assert set(CORS_ALLOW_HEADERS) == {"Authorization", "Content-Type", "Range"}
    assert set(CORS_EXPOSE_HEADERS) == {
        "Content-Length",
        "Content-Range",
        "Accept-Ranges",
    }


@pytest.mark.parametrize("origin", ALLOWED_ORIGINS)
def test_cors_allows_each_local_origin_explicitly(
    tmp_path: Path, origin: str
) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": origin})
        assert response.status_code == 200
        allow_origin = response.headers.get("access-control-allow-origin")
        assert allow_origin == origin
        assert allow_origin != "*"
        exposed = response.headers.get("access-control-expose-headers", "")
        for header_name in CORS_EXPOSE_HEADERS:
            assert header_name.lower() in exposed.lower()
        assert "access-control-allow-credentials" not in response.headers

        preflight = client.options(
            "/projects",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type, Range",
            },
        )
        assert preflight.status_code == 200, preflight.text
        assert preflight.headers.get("access-control-allow-origin") == origin
        assert preflight.headers.get("access-control-allow-origin") != "*"
        methods = preflight.headers.get("access-control-allow-methods", "")
        for method in CORS_ALLOW_METHODS:
            assert method in methods
        allowed_headers = preflight.headers.get("access-control-allow-headers", "").lower()
        for header_name in CORS_ALLOW_HEADERS:
            assert header_name.lower() in allowed_headers
        assert "access-control-allow-credentials" not in preflight.headers


def test_cors_rejects_unknown_origins_and_never_returns_wildcard(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    rogue = "http://evil.example"
    with TestClient(app) as client:
        simple = client.get("/health", headers={"Origin": rogue})
        assert simple.status_code == 200
        assert "access-control-allow-origin" not in simple.headers

        preflight = client.options(
            "/projects",
            headers={
                "Origin": rogue,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Authorization",
            },
        )
        assert preflight.status_code == 400
        assert preflight.headers.get("access-control-allow-origin") is None
        assert "*" not in preflight.headers.get("access-control-allow-origin", "")


# ===========================================================================
# GET /projects/{project_id}/media — autenticación y streaming
# ===========================================================================


def test_media_requires_valid_token_via_bearer_or_query(
    tmp_path: Path,
) -> None:
    project_id, _workspace, wav_bytes, mp4_bytes = _write_media_fixtures(tmp_path)
    app = make_app(tmp_path)
    url = f"/projects/{project_id}/media"
    with TestClient(app) as client:
        missing = client.get(url, params={"path": "audio/sample.wav"})
        assert_error_response(missing, 401, "UNAUTHORIZED")
        assert missing.headers.get("www-authenticate") == "Bearer"
        assert TOKEN not in missing.text

        bad_bearer = client.get(
            url,
            params={"path": "audio/sample.wav"},
            headers={"Authorization": "Bearer incorrecto"},
        )
        assert_error_response(bad_bearer, 401, "UNAUTHORIZED")

        bad_query = client.get(
            url,
            params={"path": "audio/sample.wav", "token": "incorrecto"},
        )
        assert_error_response(bad_query, 401, "UNAUTHORIZED")

        with_bearer = client.get(
            url, params={"path": "audio/sample.wav"}, headers=HEADERS
        )
        assert with_bearer.status_code == 200
        assert with_bearer.content == wav_bytes
        assert with_bearer.headers["content-type"].startswith("audio/wav")
        assert with_bearer.headers.get("accept-ranges") == "bytes"

        with_query = client.get(
            url, params={"path": "output/video.mp4", "token": TOKEN}
        )
        assert with_query.status_code == 200
        assert with_query.content == mp4_bytes
        assert with_query.headers["content-type"].startswith("video/mp4")
        assert with_query.headers.get("accept-ranges") == "bytes"


def test_media_supports_byte_ranges_with_partial_content(
    tmp_path: Path,
) -> None:
    project_id, _workspace, wav_bytes, mp4_bytes = _write_media_fixtures(tmp_path)
    app = make_app(tmp_path)
    url = f"/projects/{project_id}/media"
    with TestClient(app) as client:
        wav_range = client.get(
            url,
            params={"path": "audio/sample.wav", "token": TOKEN},
            headers={"Range": "bytes=0-15"},
        )
        assert wav_range.status_code == 206
        assert wav_range.content == wav_bytes[:16]
        assert wav_range.headers.get("accept-ranges") == "bytes"
        assert (
            wav_range.headers.get("content-range")
            == f"bytes 0-15/{len(wav_bytes)}"
        )
        assert wav_range.headers["content-type"].startswith("audio/wav")

        mp4_range = client.get(
            url, params={"path": "output/video.mp4"}, headers={
                **HEADERS,
                "Range": "bytes=10-29",
            }
        )
        assert mp4_range.status_code == 206
        assert mp4_range.content == mp4_bytes[10:30]
        assert mp4_range.headers.get("accept-ranges") == "bytes"
        assert (
            mp4_range.headers.get("content-range")
            == f"bytes 10-29/{len(mp4_bytes)}"
        )
        assert mp4_range.headers["content-type"].startswith("video/mp4")


def test_media_returns_not_found_for_missing_project_or_file(
    tmp_path: Path,
) -> None:
    project_id, _workspace, _wav_bytes, _mp4_bytes = _write_media_fixtures(tmp_path)
    app = make_app(tmp_path)
    with TestClient(app) as client:
        missing_project = client.get(
            "/projects/no-existe/media",
            params={"path": "audio/sample.wav"},
            headers=HEADERS,
        )
        assert_error_response(missing_project, 404, "NOT_FOUND")

        missing_file = client.get(
            f"/projects/{project_id}/media",
            params={"path": "audio/no-existe.wav"},
            headers=HEADERS,
        )
        assert_error_response(missing_file, 404, "NOT_FOUND")


# ===========================================================================
# GET /projects/{project_id}/media — contención y validación de rutas
# ===========================================================================


@pytest.mark.parametrize(
    "raw_path",
    [
        "",
        "   ",
        "../secret.wav",
        "audio/../../secret.wav",
        "audio/../output/video.mp4",
        "..\\audio\\sample.wav",
        "audio\\..\\..\\secret.wav",
        "/etc/passwd",
        "//server/share/audio.wav",
        "C:\\Windows\\win.ini",
        "C:/Users/Public/secret.wav",
        "storyboard.json",
        "audio",
        "audio/notes.txt",
        "output/video.avi",
        "output/video.mp4.bak",
        "audio/sample.mp3",
    ],
)
def test_media_rejects_invalid_paths_with_bad_request(
    tmp_path: Path, raw_path: str
) -> None:
    project_id, _workspace, _wav_bytes, _mp4_bytes = _write_media_fixtures(tmp_path)
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            f"/projects/{project_id}/media",
            params={"path": raw_path},
            headers=HEADERS,
        )
        assert_error_response(response, 400, "BAD_REQUEST")


def test_media_rejects_missing_path_with_bad_request(tmp_path: Path) -> None:
    project_id, _workspace, _wav_bytes, _mp4_bytes = _write_media_fixtures(tmp_path)
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            f"/projects/{project_id}/media",
            headers=HEADERS,
        )
        assert_error_response(response, 400, "BAD_REQUEST")


def test_media_rejects_symlink_escape_outside_workspace(tmp_path: Path) -> None:
    project_id, workspace, _wav_bytes, _mp4_bytes = _write_media_fixtures(tmp_path)
    outside_dir = tmp_path / "outside_media"
    outside_dir.mkdir()
    (outside_dir / "secret.wav").write_bytes(b"RIFF-secreto")
    request_path = "audio/escape.wav"
    try:
        os.symlink(outside_dir / "secret.wav", workspace / "audio" / "escape.wav")
    except (OSError, NotImplementedError) as exc:
        if os.name != "nt":  # pragma: no cover - plataforma sin symlinks
            pytest.skip(f"El sistema no permite crear symlinks: {exc}")
        # En Windows sin privilegios de symlink se usa una unión de directorios.
        junction = workspace / "audio" / "escape_dir"
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(junction), str(outside_dir)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:  # pragma: no cover - entorno restringido
            pytest.skip(f"No se pudo crear symlink ni unión: {result.stderr}")
        request_path = "audio/escape_dir/secret.wav"

    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            f"/projects/{project_id}/media",
            params={"path": request_path},
            headers=HEADERS,
        )
        assert_error_response(response, 400, "BAD_REQUEST")
        assert b"secreto" not in response.content


def test_media_allows_nested_files_inside_audio_and_output(tmp_path: Path) -> None:
    project_id, workspace, _wav_bytes, _mp4_bytes = _write_media_fixtures(tmp_path)
    nested_wav = workspace / "audio" / "nested" / "scene.wav"
    nested_wav.parent.mkdir(parents=True, exist_ok=True)
    nested_wav.write_bytes(b"RIFF-nested")
    app = make_app(tmp_path)
    with TestClient(app) as client:
        response = client.get(
            f"/projects/{project_id}/media",
            params={"path": "audio/nested/scene.wav"},
            headers=HEADERS,
        )
        assert response.status_code == 200
        assert response.content == b"RIFF-nested"
        assert response.headers["content-type"].startswith("audio/wav")

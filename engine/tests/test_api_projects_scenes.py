"""Pruebas de los endpoints REST de proyectos y edición validada de escenas (T-013)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from engine.api.app import create_app
from engine.api.auth import UNAUTHORIZED_CODE
from engine.api.events import EventBus
from engine.api.routes import projects as projects_routes
from engine.api.schemas import ErrorResponse, Project, ProjectListResponse, SceneListResponse
from engine.config import Settings, clear_settings_cache
from engine.core.hashing import hash_audio
from engine.core.models.job import Job, JobPhase, JobStatus, JobType
from engine.core.models.storyboard import (
    CaptionWord,
    SceneAudio,
    Storyboard,
    VoiceConfig,
)
from engine.providers.script_mock import MockScriptProvider
from engine.workers.job_worker import JobWorker

TOKEN = "token-t013-proyectos-escenas"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
TOPIC = "Cómo ahorrar energía en casa"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        laina_data_dir=tmp_path / "data",
        laina_models_dir=tmp_path / "models",
        hf_home=tmp_path / "hf-cache",
        laina_engine_port=0,
        laina_session_token=TOKEN,
    )


def make_app(tmp_path: Path, **kwargs: Any):
    return create_app(settings=kwargs.pop("settings", None) or make_settings(tmp_path), **kwargs)


class FakeWorker:
    def __init__(self) -> None:
        self.wake_calls = 0

    def wake(self) -> None:
        self.wake_calls += 1


def make_storyboard(topic: str = TOPIC) -> Storyboard:
    return asyncio.run(MockScriptProvider().generate(topic=topic))


def add_artifacts(storyboard: Storyboard) -> Storyboard:
    voice = storyboard.voice
    for scene in storyboard.scenes:
        scene.audio = SceneAudio(
            path=f"audio/{scene.id}-hash.wav",
            sampleRate=24_000,
            durationSec=2.0,
            contentHash=hash_audio(
                narration=scene.narration,
                provider=voice.provider.value,
                voice_id=voice.voiceId,
                speed=voice.speed,
            ),
        )
        scene.actualDurationSec = 2.0
        scene.captions = [
            CaptionWord(word="hola", startSec=0.0, endSec=0.4, confidence=0.9)
        ]
    return storyboard


def workspace_dir(app: Any, project_id: str) -> Path:
    return Path(app.state.settings.laina_data_dir) / "projects" / project_id


def seed_storyboard(app: Any, project_id: str, storyboard: Storyboard) -> Path:
    app.state.project_repo.update(
        project_id,
        storyboard_json=storyboard.model_dump_json(),
    )
    workspace = workspace_dir(app, project_id)
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "storyboard.json").write_text(
        storyboard.model_dump_json(),
        encoding="utf-8",
    )
    return workspace


def create_project(client: TestClient, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"topic": TOPIC}
    payload.update(overrides)
    response = client.post("/projects", json=payload, headers=HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


# -- Proyectos: CRUD y workspace ------------------------------------------


def test_projects_crud_and_workspace_lifecycle(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        denied = client.get("/projects")
        assert denied.status_code == 401
        assert ErrorResponse.model_validate(denied.json()).code == UNAUTHORIZED_CODE

        created = create_project(client)
        project = Project.model_validate(created)
        assert project.schema_version == "1.0.0"
        assert project.status == "draft"
        assert project.topic == TOPIC
        assert project.title == TOPIC
        assert project.storyboard is None
        assert project.output_video_path is None
        workspace = workspace_dir(app, project.id)
        assert workspace.is_dir()
        assert (workspace / "audio").is_dir()
        assert (workspace / "output").is_dir()

        voice = {"provider": "kokoro", "voiceId": "em_alex", "speed": 1.1}
        second = create_project(
            client,
            title="Proyecto personalizado",
            stylePack="neobrutalism",
            targetDurationSec=55,
            fps=60,
            voice=voice,
        )
        stored = app.state.project_repo.get(second["id"])
        assert stored is not None
        config = stored.config_dict()
        assert config["stylePack"] == "neobrutalism"
        assert config["targetDurationSec"] == 55.0
        assert config["fps"] == 60
        assert config["voice"] == voice

        listing = client.get("/projects", headers=HEADERS)
        assert listing.status_code == 200
        parsed_list = ProjectListResponse.model_validate(listing.json())
        assert {item.id for item in parsed_list.items} == {project.id, second["id"]}

        fetched = client.get(f"/projects/{project.id}", headers=HEADERS)
        assert fetched.status_code == 200
        assert Project.model_validate(fetched.json()).id == project.id

        updated = client.patch(
            f"/projects/{project.id}",
            json={
                "title": "Título nuevo",
                "topic": "Tema actualizado para el video",
                "stylePack": "neobrutalism",
                "targetDurationSec": 50,
                "fps": 60,
                "voice": voice,
            },
            headers=HEADERS,
        )
        assert updated.status_code == 200, updated.text
        updated_project = Project.model_validate(updated.json())
        assert updated_project.title == "Título nuevo"
        assert updated_project.topic == "Tema actualizado para el video"
        stored = app.state.project_repo.get(project.id)
        assert stored is not None
        new_config = stored.config_dict()
        assert new_config["stylePack"] == "neobrutalism"
        assert new_config["targetDurationSec"] == 50.0
        assert new_config["fps"] == 60
        assert new_config["voice"] == voice

        missing = client.get("/projects/no-existe", headers=HEADERS)
        assert missing.status_code == 404
        assert ErrorResponse.model_validate(missing.json()).code == "NOT_FOUND"
        assert client.patch("/projects/no-existe", json={"title": "X"}, headers=HEADERS).status_code == 404
        assert client.delete("/projects/no-existe", headers=HEADERS).status_code == 404

        deleted = client.delete(f"/projects/{project.id}", headers=HEADERS)
        assert deleted.status_code == 204
        assert deleted.content == b""
        assert not workspace.exists()
        assert app.state.project_repo.get(project.id) is None
        assert client.get(f"/projects/{project.id}", headers=HEADERS).status_code == 404


def test_create_project_rejects_invalid_payload_and_style_pack(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        short_topic = client.post("/projects", json={"topic": "ab"}, headers=HEADERS)
        assert short_topic.status_code == 422
        assert ErrorResponse.model_validate(short_topic.json()).code == "VALIDATION_ERROR"

        extra = client.post(
            "/projects",
            json={"topic": TOPIC, "campoExtra": True},
            headers=HEADERS,
        )
        assert extra.status_code == 422
        assert ErrorResponse.model_validate(extra.json()).code == "VALIDATION_ERROR"

        invalid_style = client.post(
            "/projects",
            json={"topic": TOPIC, "stylePack": "estilo-inexistente"},
            headers=HEADERS,
        )
        assert invalid_style.status_code == 422
        assert ErrorResponse.model_validate(invalid_style.json()).code == "CATALOG_VALIDATION_ERROR"

        invalid_voice = client.post(
            "/projects",
            json={
                "topic": TOPIC,
                "voice": {"provider": "desconocido", "voiceId": "x", "speed": 1},
            },
            headers=HEADERS,
        )
        assert invalid_voice.status_code == 422
        assert ErrorResponse.model_validate(invalid_voice.json()).code == "VALIDATION_ERROR"


# -- Validación de output_video_path (MP4) ---------------------------------


def test_output_video_path_only_published_when_valid_mp4(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        workspace = workspace_dir(app, project_id)

        # Archivo de 0 bytes → no se publica.
        (workspace / "output" / "video.mp4").write_bytes(b"")
        app.state.project_repo.update(project_id, output_video_path="output/video.mp4")
        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert fetched.status_code == 200
        assert Project.model_validate(fetched.json()).output_video_path is None

        # Extensión distinta de .mp4 → no se publica.
        (workspace / "output" / "video.mov").write_bytes(b"contenido")
        app.state.project_repo.update(project_id, output_video_path="output/video.mov")
        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert Project.model_validate(fetched.json()).output_video_path is None

        # Ruta inexistente → no se publica.
        app.state.project_repo.update(project_id, output_video_path="output/falta.mp4")
        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert Project.model_validate(fetched.json()).output_video_path is None

        # Ruta que escapa de output/ → no se publica.
        app.state.project_repo.update(project_id, output_video_path="../video.mp4")
        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert Project.model_validate(fetched.json()).output_video_path is None

        # MP4 real y no vacío → sí se publica.
        (workspace / "output" / "video.mp4").write_bytes(b"mp4-real")
        app.state.project_repo.update(project_id, output_video_path="output/video.mp4")
        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert fetched.status_code == 200
        assert (
            Project.model_validate(fetched.json()).output_video_path
            == "output/video.mp4"
        )

        listing = client.get("/projects", headers=HEADERS)
        assert listing.status_code == 200
        item = next(i for i in listing.json()["items"] if i["id"] == project_id)
        assert item["output_video_path"] == "output/video.mp4"


# -- Escenas: listado y edición validada ----------------------------------


def test_scenes_list_empty_sorted_and_not_found(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        empty = client.get(f"/projects/{project['id']}/scenes", headers=HEADERS)
        assert empty.status_code == 200
        payload = SceneListResponse.model_validate(empty.json())
        assert payload.project_id == project["id"]
        assert payload.items == []

        assert client.get("/projects/inexistente/scenes", headers=HEADERS).status_code == 404
        assert client.get(
            f"/projects/{project['id']}/scenes/no-existe", headers=HEADERS
        ).status_code == 405

        storyboard = make_storyboard()
        storyboard.scenes = [
            storyboard.scenes[2],
            storyboard.scenes[0],
            storyboard.scenes[1],
        ]
        seed_storyboard(app, project["id"], storyboard)

        listed = client.get(f"/projects/{project['id']}/scenes", headers=HEADERS)
        assert listed.status_code == 200
        parsed = SceneListResponse.model_validate(listed.json())
        assert [scene.order for scene in parsed.items] == [0, 1, 2]
        assert [scene.id for scene in parsed.items] == ["scene-01", "scene-02", "scene-03"]


def test_patch_scene_preserves_artifacts_and_invalidates_only_edited_narration(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        storyboard = add_artifacts(make_storyboard())
        workspace = seed_storyboard(app, project_id, storyboard)

        # Editar texto/duración conserva audio, duración real y subtítulos.
        response = client.patch(
            f"/projects/{project_id}/scenes/scene-01",
            json={"onScreenText": "Texto actualizado", "durationSec": 8.5},
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        scene1 = response.json()
        assert scene1["id"] == "scene-01"
        assert scene1["onScreenText"] == "Texto actualizado"
        assert scene1["durationSec"] == 8.5
        assert scene1["audio"] is not None
        assert scene1["actualDurationSec"] == 2.0
        assert scene1["captions"]

        # Cambiar la narración invalida solo la escena editada.
        response = client.patch(
            f"/projects/{project_id}/scenes/scene-02",
            json={"narration": "Nueva locución para la segunda escena."},
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        scene2 = response.json()
        assert scene2["narration"] == "Nueva locución para la segunda escena."
        assert scene2["audio"] is None
        assert scene2["actualDurationSec"] is None
        assert scene2["captions"] == []

        stored = app.state.project_repo.get(project_id)
        assert stored is not None
        persisted = stored.storyboard()
        assert persisted is not None
        by_id = {scene.id: scene for scene in persisted.scenes}
        assert by_id["scene-01"].audio is not None
        assert by_id["scene-01"].captions
        assert by_id["scene-02"].audio is None
        assert by_id["scene-02"].actualDurationSec is None
        assert by_id["scene-02"].captions == []
        assert by_id["scene-03"].audio is not None
        assert by_id["scene-04"].captions

        file_storyboard = Storyboard.model_validate_json(
            (workspace / "storyboard.json").read_text(encoding="utf-8")
        )
        assert {scene.id: scene for scene in file_storyboard.scenes}["scene-02"].audio is None
        assert {scene.id: scene for scene in file_storyboard.scenes}["scene-01"].audio is not None
        assert not list(workspace.glob("*.tmp"))

        # Composición válida con otro token/asset del catálogo.
        composition = by_id["scene-01"].composition.model_dump(mode="json")
        composition["template"] = "vertical-explainer"
        composition["props"][0]["variant"] = "spark" if composition["props"][0]["id"] == "lightbulb" else "bold"
        response = client.patch(
            f"/projects/{project_id}/scenes/scene-01",
            json={"composition": composition},
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        assert response.json()["audio"] is not None

        # Errores de catálogo (asset, token y color hex) no persisten cambios.
        before = app.state.project_repo.get(project_id).storyboard_json
        base_composition = composition
        invalid_cases: list[dict[str, Any]] = []

        bad_template = json.loads(json.dumps(base_composition))
        bad_template["template"] = "plantilla-inexistente"
        invalid_cases.append({"composition": bad_template})

        bad_prop = json.loads(json.dumps(base_composition))
        bad_prop["props"] = [
            {
                "id": "prop-inexistente",
                "variant": "x",
                "angle": "front",
                "color": "primary",
                "slot": "prop-left",
            }
        ]
        invalid_cases.append({"composition": bad_prop})

        bad_token = json.loads(json.dumps(base_composition))
        bad_token["props"][0]["color"] = "token-inexistente"
        invalid_cases.append({"composition": bad_token})

        hex_color = json.loads(json.dumps(base_composition))
        hex_color["props"][0]["color"] = "#ff0000"
        invalid_cases.append({"composition": hex_color})

        for body in invalid_cases:
            failed = client.patch(
                f"/projects/{project_id}/scenes/scene-01",
                json=body,
                headers=HEADERS,
            )
            assert failed.status_code == 422, failed.text
            error = ErrorResponse.model_validate(failed.json())
            assert error.code == "CATALOG_VALIDATION_ERROR"
            assert app.state.project_repo.get(project_id).storyboard_json == before

        # Escena o proyecto inexistente.
        assert client.patch(
            f"/projects/{project_id}/scenes/no-existe",
            json={"onScreenText": "x"},
            headers=HEADERS,
        ).status_code == 404
        assert client.patch(
            "/projects/no-existe/scenes/scene-01",
            json={"onScreenText": "x"},
            headers=HEADERS,
        ).status_code == 404

        # Proyecto sin storyboard: la escena no existe.
        bare = create_project(client)
        assert client.patch(
            f"/projects/{bare['id']}/scenes/scene-01",
            json={"onScreenText": "x"},
            headers=HEADERS,
        ).status_code == 404


def test_patch_scene_atomic_failure_rolls_back_db_and_cleans_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = make_app(tmp_path)
    with TestClient(app, raise_server_exceptions=False) as client:
        project = create_project(client)
        project_id = project["id"]
        storyboard = add_artifacts(make_storyboard())
        workspace = seed_storyboard(app, project_id, storyboard)
        original_json = app.state.project_repo.get(project_id).storyboard_json

        def fail_replace(_src: Any, _dst: Any) -> None:
            raise OSError("fallo simulado de replace")

        monkeypatch.setattr(projects_routes.os, "replace", fail_replace)
        response = client.patch(
            f"/projects/{project_id}/scenes/scene-02",
            json={"narration": "No debe persistirse"},
            headers=HEADERS,
        )
        assert response.status_code == 500
        assert ErrorResponse.model_validate(response.json()).code == "INTERNAL_ERROR"
        assert app.state.project_repo.get(project_id).storyboard_json == original_json
        disk_storyboard = Storyboard.model_validate_json(
            (workspace / "storyboard.json").read_text(encoding="utf-8")
        )
        assert disk_storyboard.scenes[1].narration != "No debe persistirse"
        assert not list(workspace.glob("*.tmp"))


def test_patch_project_propagates_changes_and_invalidates_voice(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        storyboard = add_artifacts(make_storyboard())
        workspace = seed_storyboard(app, project_id, storyboard)

        # Cambiar metadatos/stylePack propaga al storyboard sin tocar artefactos.
        response = client.patch(
            f"/projects/{project_id}",
            json={
                "title": "Título propagado",
                "topic": "Tema propagado al storyboard",
                "stylePack": "neobrutalism",
                "targetDurationSec": 55,
                "fps": 60,
            },
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        body = Project.model_validate(response.json())
        assert body.storyboard is not None
        assert body.storyboard.title == "Título propagado"
        assert body.storyboard.topic == "Tema propagado al storyboard"
        assert body.storyboard.stylePack.value == "neobrutalism"
        assert body.storyboard.targetDurationSec == 55.0
        assert body.storyboard.fps.value == 60
        for scene in body.storyboard.scenes:
            assert scene.composition.stylePack.value == "neobrutalism"
            assert scene.audio is not None
            assert scene.captions
            assert scene.actualDurationSec == 2.0

        # Mismo voice → los hashes no cambian y no se invalida nada.
        same_voice = storyboard.voice.model_dump(mode="json")
        response = client.patch(
            f"/projects/{project_id}",
            json={"voice": same_voice},
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        body = Project.model_validate(response.json())
        assert all(scene.audio is not None for scene in body.storyboard.scenes)
        assert all(scene.captions for scene in body.storyboard.scenes)

        # Style Pack inválido → 422 CATALOG_VALIDATION_ERROR sin cambios.
        before = app.state.project_repo.get(project_id).storyboard_json
        invalid = client.patch(
            f"/projects/{project_id}",
            json={"stylePack": "estilo-inexistente"},
            headers=HEADERS,
        )
        assert invalid.status_code == 422
        assert ErrorResponse.model_validate(invalid.json()).code == "CATALOG_VALIDATION_ERROR"
        assert app.state.project_repo.get(project_id).storyboard_json == before

        # Cambiar voice invalida audio/actualDurationSec/captions de las escenas.
        new_voice = {"provider": "kokoro", "voiceId": "em_alex", "speed": 1.2}
        response = client.patch(
            f"/projects/{project_id}",
            json={"voice": new_voice},
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        body = Project.model_validate(response.json())
        assert body.storyboard is not None
        assert body.storyboard.voice.voiceId == "em_alex"
        assert body.storyboard.voice.speed == 1.2
        for scene in body.storyboard.scenes:
            assert scene.audio is None
            assert scene.actualDurationSec is None
            assert scene.captions == []

        stored = app.state.project_repo.get(project_id)
        assert stored.config_dict()["voice"] == new_voice
        persisted = Storyboard.model_validate_json(
            (workspace / "storyboard.json").read_text(encoding="utf-8")
        )
        assert persisted.voice.voiceId == "em_alex"
        assert all(scene.audio is None for scene in persisted.scenes)
        assert not list(workspace.glob("*.tmp"))


# -- Eliminación con trabajo activo ---------------------------------------


def test_delete_project_conflict_with_active_job_and_cascade(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        workspace = workspace_dir(app, project_id)
        (workspace / "audio" / "temporal.wav").write_bytes(b"wav")

        job_repo = app.state.job_repo
        pending = job_repo.enqueue(project_id, JobType.script)
        conflict = client.delete(f"/projects/{project_id}", headers=HEADERS)
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"
        assert app.state.project_repo.get(project_id) is not None
        assert workspace.is_dir()

        claimed = job_repo.claim_next_pending()
        assert claimed is not None and claimed.status == JobStatus.running.value
        conflict_running = client.delete(f"/projects/{project_id}", headers=HEADERS)
        assert conflict_running.status_code == 409

        job_repo.mark_cancelled(claimed.id)
        deleted = client.delete(f"/projects/{project_id}", headers=HEADERS)
        assert deleted.status_code == 204
        assert app.state.project_repo.get(project_id) is None
        assert job_repo.get(pending.id) is None
        assert not workspace.exists()


# -- Portada local del proyecto -------------------------------------------


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"portada-png"
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"portada-jpeg"
WEBP_BYTES = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"portada-webp"


def test_project_cover_upload_serve_replace_and_delete(tmp_path: Path) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        created = create_project(client)
        project_id = created["id"]
        assert created["cover_image_path"] is None
        workspace = workspace_dir(app, project_id)
        assert list(workspace.glob("cover.*")) == []

        uploaded = client.post(
            f"/projects/{project_id}/cover",
            content=PNG_BYTES,
            headers={**HEADERS, "Content-Type": "image/png"},
        )
        assert uploaded.status_code == 200, uploaded.text
        project = Project.model_validate(uploaded.json())
        assert project.cover_image_path == "cover.png"
        assert (workspace / "cover.png").read_bytes() == PNG_BYTES
        assert list(workspace.glob("*.tmp")) == []

        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert fetched.status_code == 200
        assert fetched.json()["cover_image_path"] == "cover.png"

        listing = client.get("/projects", headers=HEADERS)
        assert listing.json()["items"][0]["cover_image_path"] == "cover.png"

        media = client.get(
            f"/projects/{project_id}/media",
            params={"path": "cover.png", "token": TOKEN},
        )
        assert media.status_code == 200
        assert media.content == PNG_BYTES
        assert media.headers["content-type"].startswith("image/png")

        replaced = client.post(
            f"/projects/{project_id}/cover",
            content=JPEG_BYTES,
            headers={**HEADERS, "Content-Type": "image/jpeg"},
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["cover_image_path"] == "cover.jpg"
        assert (workspace / "cover.jpg").read_bytes() == JPEG_BYTES
        assert not (workspace / "cover.png").exists()

        webp = client.post(
            f"/projects/{project_id}/cover",
            content=WEBP_BYTES,
            headers={**HEADERS, "Content-Type": "image/webp"},
        )
        assert webp.status_code == 200, webp.text
        assert webp.json()["cover_image_path"] == "cover.webp"
        assert not (workspace / "cover.jpg").exists()
        media_webp = client.get(
            f"/projects/{project_id}/media",
            params={"path": "cover.webp"},
            headers=HEADERS,
        )
        assert media_webp.status_code == 200
        assert media_webp.content == WEBP_BYTES
        assert media_webp.headers["content-type"].startswith("image/webp")

        deleted = client.delete(f"/projects/{project_id}/cover", headers=HEADERS)
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["cover_image_path"] is None
        assert list(workspace.glob("cover.*")) == []
        assert client.get(
            f"/projects/{project_id}/media",
            params={"path": "cover.webp"},
            headers=HEADERS,
        ).status_code == 404

        idempotent = client.delete(f"/projects/{project_id}/cover", headers=HEADERS)
        assert idempotent.status_code == 200
        assert idempotent.json()["cover_image_path"] is None


def test_project_cover_validates_type_size_auth_not_found_and_paths(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        workspace = workspace_dir(app, project_id)

        unauth = client.post(
            f"/projects/{project_id}/cover",
            content=PNG_BYTES,
            headers={"Content-Type": "image/png"},
        )
        assert unauth.status_code == 401
        assert unauthorized_payload_code(unauth.json()) == UNAUTHORIZED_CODE

        missing = client.post(
            "/projects/no-existe/cover",
            content=PNG_BYTES,
            headers={**HEADERS, "Content-Type": "image/png"},
        )
        assert missing.status_code == 404
        assert ErrorResponse.model_validate(missing.json()).code == "NOT_FOUND"

        missing_delete = client.delete("/projects/no-existe/cover", headers=HEADERS)
        assert missing_delete.status_code == 404

        bad_type = client.post(
            f"/projects/{project_id}/cover",
            content=b"<svg></svg>",
            headers={**HEADERS, "Content-Type": "image/svg+xml"},
        )
        assert bad_type.status_code == 400
        assert ErrorResponse.model_validate(bad_type.json()).code == "BAD_REQUEST"

        mismatch = client.post(
            f"/projects/{project_id}/cover",
            content=JPEG_BYTES,
            headers={**HEADERS, "Content-Type": "image/png"},
        )
        assert mismatch.status_code == 400
        assert ErrorResponse.model_validate(mismatch.json()).code == "BAD_REQUEST"

        empty = client.post(
            f"/projects/{project_id}/cover",
            content=b"",
            headers={**HEADERS, "Content-Type": "image/png"},
        )
        assert empty.status_code == 400

        too_big = client.post(
            f"/projects/{project_id}/cover",
            content=PNG_BYTES + b"0" * (projects_routes.MAX_COVER_BYTES),
            headers={**HEADERS, "Content-Type": "image/png"},
        )
        assert too_big.status_code == 400
        assert "5 MB" in too_big.json()["message"]
        assert list(workspace.glob("cover.*")) == []
        assert list(workspace.glob("*.tmp")) == []

        # La portada no admite rutas arbitrarias ni otros archivos raíz.
        (workspace / "other.png").write_bytes(PNG_BYTES)
        not_cover = client.get(
            f"/projects/{project_id}/media",
            params={"path": "other.png"},
            headers=HEADERS,
        )
        assert not_cover.status_code == 400
        traversal = client.get(
            f"/projects/{project_id}/media",
            params={"path": "../cover.png"},
            headers=HEADERS,
        )
        assert traversal.status_code == 400


def unauthorized_payload_code(body: dict[str, Any]) -> str:
    return str(ErrorResponse.model_validate(body).code)


# -- Encolado: script:generate y regenerate -------------------------------


def test_import_project_script_persists_storyboard_and_unlocks_pipeline(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        storyboard = make_storyboard("Tema importado para el guion manual")
        payload = storyboard.model_dump(mode="json")

        response = client.post(
            f"/projects/{project_id}/script:import",
            json=payload,
            headers=HEADERS,
        )
        assert response.status_code == 200, response.text
        imported = Project.model_validate(response.json())
        assert imported.status == "ready"
        assert imported.title == storyboard.title
        assert imported.topic == storyboard.topic
        assert imported.storyboard is not None
        assert imported.storyboard.id == storyboard.id

        stored = app.state.project_repo.get(project_id)
        assert stored is not None
        assert stored.status == "ready"
        assert stored.title == storyboard.title
        assert stored.topic == storyboard.topic

        workspace = workspace_dir(app, project_id)
        disk_storyboard = Storyboard.model_validate_json(
            (workspace / "storyboard.json").read_text(encoding="utf-8")
        )
        assert disk_storyboard.id == storyboard.id
        assert not list(workspace.glob("*.tmp"))

        scenes_response = client.get(
            f"/projects/{project_id}/scenes", headers=HEADERS
        )
        assert scenes_response.status_code == 200, scenes_response.text
        listed = SceneListResponse.model_validate(scenes_response.json())
        assert [scene.id for scene in listed.items] == [
            scene.id for scene in storyboard.scenes
        ]

        job_response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "full_pipeline"},
            headers=HEADERS,
        )
        assert job_response.status_code == 202, job_response.text
        job = Job.model_validate(job_response.json())
        assert job.type is JobType.full_pipeline
        stored_job = app.state.job_repo.get(job.id)
        assert stored_job is not None
        phases, _ = JobWorker._resolve_phases(
            JobType.full_pipeline,
            stored.storyboard(),
            stored_job.payload() or {},
        )
        assert phases == [JobPhase.tts, JobPhase.transcribe, JobPhase.render]
        assert JobPhase.script not in phases


def test_import_project_script_validates_auth_schema_catalog_not_found_and_conflict(
    tmp_path: Path,
) -> None:
    app = make_app(tmp_path)
    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        valid = make_storyboard().model_dump(mode="json")

        unauth = client.post(f"/projects/{project_id}/script:import", json=valid)
        assert unauth.status_code == 401
        assert ErrorResponse.model_validate(unauth.json()).code == UNAUTHORIZED_CODE

        missing = client.post(
            "/projects/no-existe/script:import",
            json=valid,
            headers=HEADERS,
        )
        assert missing.status_code == 404
        assert ErrorResponse.model_validate(missing.json()).code == "NOT_FOUND"

        invalid_schema = json.loads(json.dumps(valid))
        invalid_schema.pop("title")
        schema_error = client.post(
            f"/projects/{project_id}/script:import",
            json=invalid_schema,
            headers=HEADERS,
        )
        assert schema_error.status_code == 422
        assert ErrorResponse.model_validate(schema_error.json()).code == "VALIDATION_ERROR"

        invalid_catalog = json.loads(json.dumps(valid))
        invalid_catalog["scenes"][0]["composition"]["template"] = "plantilla-inexistente"
        catalog_error = client.post(
            f"/projects/{project_id}/script:import",
            json=invalid_catalog,
            headers=HEADERS,
        )
        assert catalog_error.status_code == 422
        error = ErrorResponse.model_validate(catalog_error.json())
        assert error.code == "CATALOG_VALIDATION_ERROR"
        assert "plantilla-inexistente" in (error.details or "")

        stored = app.state.project_repo.get(project_id)
        assert stored is not None
        assert stored.status == "draft"
        assert stored.storyboard_json is None
        assert not (workspace_dir(app, project_id) / "storyboard.json").exists()

        job = app.state.job_repo.enqueue(project_id, JobType.script)
        conflict = client.post(
            f"/projects/{project_id}/script:import",
            json=valid,
            headers=HEADERS,
        )
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"
        app.state.job_repo.mark_cancelled(job.id)


def test_script_generate_enqueues_job_emits_event_and_wakes_worker(tmp_path: Path) -> None:
    bus = EventBus()
    emitted: list[Any] = []
    original_emit = bus.emit

    def spy_emit(*args: Any, **kwargs: Any):
        event = original_emit(*args, **kwargs)
        emitted.append(event)
        return event

    bus.emit = spy_emit  # type: ignore[method-assign]
    worker = FakeWorker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(
            client,
            targetDurationSec=42,
            stylePack="editorial",
            voice={"provider": "kokoro", "voiceId": "em_santa", "speed": 1.0},
        )
        project_id = project["id"]

        assert client.post(
            "/projects/no-existe/script:generate", json={}, headers=HEADERS
        ).status_code == 404

        response = client.post(
            f"/projects/{project_id}/script:generate",
            json={"instructions": "Tono cercano y directo"},
            headers=HEADERS,
        )
        assert response.status_code == 202, response.text
        job = Job.model_validate(response.json())
        assert job.type is JobType.script
        assert job.status is JobStatus.pending
        assert job.phase.value == "queued"
        assert job.project_id == project_id
        assert job.progress == 0.0
        assert "payload_json" not in response.json()

        stored = app.state.job_repo.get(job.id)
        assert stored is not None
        assert stored.payload() == {
            "instructions": "Tono cercano y directo",
            "stylePack": "editorial",
            "targetDurationSec": 42.0,
        }
        assert worker.wake_calls == 1
        assert len(emitted) == 1
        event = emitted[0]
        assert event.type.value == "job.created"
        assert event.job_id == job.id
        assert event.project_id == project_id
        assert event.phase.value == "queued"

        # Trabajo pendiente activo → 409 CONFLICT.
        conflict = client.post(
            f"/projects/{project_id}/script:generate",
            json={},
            headers=HEADERS,
        )
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"
        assert worker.wake_calls == 1
        assert len(emitted) == 1

        # Cuerpo opcional + overrides sobre config del proyecto.
        app.state.job_repo.mark_cancelled(job.id)
        overridden = client.post(
            f"/projects/{project_id}/script:generate",
            json={"stylePack": "neobrutalism", "targetDurationSec": 55},
            headers=HEADERS,
        )
        assert overridden.status_code == 202, overridden.text
        job2 = Job.model_validate(overridden.json())
        payload2 = app.state.job_repo.get_payload(job2.id)
        assert payload2 == {
            "instructions": None,
            "stylePack": "neobrutalism",
            "targetDurationSec": 55.0,
        }

        app.state.job_repo.mark_cancelled(job2.id)
        no_body = client.post(
            f"/projects/{project_id}/script:generate",
            headers=HEADERS,
        )
        assert no_body.status_code == 202, no_body.text
        job3 = Job.model_validate(no_body.json())
        assert app.state.job_repo.get_payload(job3.id) == {
            "instructions": None,
            "stylePack": "editorial",
            "targetDurationSec": 42.0,
        }

        # Style Pack inexistente en el cuerpo → 422 catálogo.
        app.state.job_repo.mark_cancelled(job3.id)
        invalid = client.post(
            f"/projects/{project_id}/script:generate",
            json={"stylePack": "no-existe"},
            headers=HEADERS,
        )
        assert invalid.status_code == 422
        assert ErrorResponse.model_validate(invalid.json()).code == "CATALOG_VALIDATION_ERROR"

        unauth = client.post(f"/projects/{project_id}/script:generate", json={})
        assert unauth.status_code == 401


def test_regenerate_scene_enqueues_job_and_conflicts(tmp_path: Path) -> None:
    bus = EventBus()
    emitted: list[Any] = []
    original_emit = bus.emit

    def spy_emit(*args: Any, **kwargs: Any):
        event = original_emit(*args, **kwargs)
        emitted.append(event)
        return event

    bus.emit = spy_emit  # type: ignore[method-assign]
    worker = FakeWorker()
    app = make_app(tmp_path, event_bus=bus, job_worker=worker)

    with TestClient(app) as client:
        project = create_project(client)
        project_id = project["id"]
        storyboard = make_storyboard()
        seed_storyboard(app, project_id, storyboard)

        assert client.post(
            "/projects/no-existe/scenes/scene-01/regenerate",
            json={},
            headers=HEADERS,
        ).status_code == 404
        assert client.post(
            f"/projects/{project_id}/scenes/no-existe/regenerate",
            json={},
            headers=HEADERS,
        ).status_code == 404

        response = client.post(
            f"/projects/{project_id}/scenes/scene-02/regenerate",
            headers=HEADERS,
        )
        assert response.status_code == 202, response.text
        job = Job.model_validate(response.json())
        assert job.type is JobType.scene_regenerate
        assert job.status is JobStatus.pending
        assert job.project_id == project_id
        assert job.scene_ids is not None
        assert [scene_id.root for scene_id in job.scene_ids] == ["scene-02"]

        stored = app.state.job_repo.get(job.id)
        assert stored is not None
        assert stored.payload() == {"steps": ["tts", "transcribe", "render"]}
        assert worker.wake_calls == 1
        assert len(emitted) == 1
        assert emitted[0].type.value == "job.created"
        assert emitted[0].scene_id == "scene-02"

        conflict = client.post(
            f"/projects/{project_id}/scenes/scene-02/regenerate",
            json={"steps": ["render"]},
            headers=HEADERS,
        )
        assert conflict.status_code == 409
        assert ErrorResponse.model_validate(conflict.json()).code == "CONFLICT"

        app.state.job_repo.mark_cancelled(job.id)
        custom = client.post(
            f"/projects/{project_id}/scenes/scene-01/regenerate",
            json={"steps": ["tts", "render"]},
            headers=HEADERS,
        )
        assert custom.status_code == 202, custom.text
        job2 = Job.model_validate(custom.json())
        assert app.state.job_repo.get_payload(job2.id) == {
            "steps": ["tts", "render"]
        }

        app.state.job_repo.mark_cancelled(job2.id)
        invalid_steps = client.post(
            f"/projects/{project_id}/scenes/scene-01/regenerate",
            json={"steps": ["script"]},
            headers=HEADERS,
        )
        assert invalid_steps.status_code == 422
        assert ErrorResponse.model_validate(invalid_steps.json()).code == "VALIDATION_ERROR"

        # Proyecto sin storyboard → 404.
        bare = create_project(client)
        assert client.post(
            f"/projects/{bare['id']}/scenes/scene-01/regenerate",
            headers=HEADERS,
        ).status_code == 404

        unauth = client.post(
            f"/projects/{project_id}/scenes/scene-01/regenerate",
            headers={},
        )
        assert unauth.status_code == 401

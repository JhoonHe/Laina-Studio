"""Pruebas del bus de eventos tipado y del canal WebSocket ``/ws/events``."""

from __future__ import annotations

import asyncio
import threading

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.testclient import WebSocketDenialResponse

from engine.api import auth
from engine.api.auth import (
    extract_bearer_token,
    require_session_token,
    tokens_match,
    verify_bearer_token,
    verify_session_token,
    verify_ws_token,
)
from engine.api.events import DEFAULT_MAX_QUEUE_SIZE, EventBus
from engine.api.routes.events import router as events_router
from engine.config import clear_settings_cache
from engine.core.models.event import Event, EventPhase, EventPayload, EventType

TOKEN = "token-secreto-de-prueba-9f3a"


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


@pytest.fixture()
def app() -> FastAPI:
    application = FastAPI()
    application.state.event_bus = EventBus()
    application.include_router(events_router)
    return application


@pytest.fixture()
def client(app: FastAPI):
    with TestClient(app) as test_client:
        yield test_client


def _sample_pipeline_event() -> Event:
    return Event(
        schema_version="1.0.0",
        event_id="evt-pipeline-1",
        seq=0,
        timestamp="2026-12-26T10:00:00Z",
        type=EventType.job_progress,
        message="Fase completada: tts.",
        phase=EventPhase.tts,
        progress=0.5,
    )


# -- auth ---------------------------------------------------------------


def test_tokens_match_and_verify_use_constant_time_compare(monkeypatch: pytest.MonkeyPatch) -> None:
    assert tokens_match(TOKEN, TOKEN) is True
    assert tokens_match(TOKEN, "otro") is False
    assert tokens_match(None, TOKEN) is False
    assert tokens_match(TOKEN, None) is False

    calls: list[tuple[bytes, bytes]] = []
    original = auth.hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        calls.append((a, b))
        return original(a, b)

    monkeypatch.setattr(auth.hmac, "compare_digest", spy)
    assert verify_session_token(TOKEN, expected=TOKEN) is True
    assert verify_session_token("incorrecto", expected=TOKEN) is False
    assert len(calls) == 2

    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    clear_settings_cache()
    assert verify_session_token(TOKEN) is True
    assert verify_session_token("incorrecto") is False


def test_extract_bearer_and_ws_token_variants() -> None:
    assert extract_bearer_token(f"Bearer {TOKEN}") == TOKEN
    assert extract_bearer_token(f"bearer   {TOKEN}  ") == TOKEN
    assert extract_bearer_token("Basic abc") is None
    assert extract_bearer_token("Bearer ") is None
    assert extract_bearer_token(None) is None

    expected = TOKEN
    assert verify_bearer_token(f"Bearer {TOKEN}", expected=expected) is True
    assert verify_bearer_token("Bearer malo", expected=expected) is False
    assert verify_ws_token(TOKEN, None, expected=expected) is True
    assert verify_ws_token(None, f"Bearer {TOKEN}", expected=expected) is True
    assert verify_ws_token("malo", f"Bearer {TOKEN}", expected=expected) is False
    assert verify_ws_token(None, None, expected=expected) is False


def test_require_session_token_dependency_contract() -> None:
    application = FastAPI()

    @application.get("/private")
    async def private(token: str = Depends(require_session_token)) -> dict[str, bool]:
        return {"ok": bool(token)}

    with TestClient(application) as client:
        assert client.get("/private").status_code == 401
        bad = client.get("/private", headers={"Authorization": "Bearer incorrecto"})
        assert bad.status_code == 401
        body = bad.json()
        assert body["detail"]["code"] == "UNAUTHORIZED"
        assert TOKEN not in bad.text

        application.state.session_token = TOKEN
        ok = client.get("/private", headers={"Authorization": f"Bearer {TOKEN}"})
        assert ok.status_code == 200


# -- EventBus -----------------------------------------------------------


def test_emit_validates_and_assigns_global_monotonic_seq() -> None:
    bus = EventBus()
    first = bus.emit(
        EventType.job_created,
        "Trabajo encolado.",
        job_id="job-1",
        project_id="proj-1",
        phase=EventPhase.queued,
    )
    second = bus.emit(
        "job.progress",
        "Progreso 0.5.",
        job_id="job-2",
        project_id="proj-2",
        progress=0.5,
        payload={"frame": 10, "total_frames": 20},
    )
    assert isinstance(first, Event)
    assert first.seq == 0 and second.seq == 1
    assert second.type is EventType.job_progress
    assert second.payload is not None and second.payload.frame == 10
    assert bus.last_seq == 1
    assert Event.model_validate_json(second.model_dump_json()) == second

    with pytest.raises(ValidationError):
        bus.emit(EventType.job_progress, "")
    with pytest.raises(ValidationError):
        bus.emit(EventType.job_progress, "progreso inválido", progress=1.5)
    assert bus.last_seq == 1


def test_publish_from_pipeline_overrides_seq_and_context() -> None:
    bus = EventBus()
    bus.emit(EventType.job_created, "Trabajo creado.", job_id="job-1", project_id="proj-1")
    original = _sample_pipeline_event()

    published = bus.publish_from_pipeline(original, job_id="job-1", project_id="proj-1")
    assert published is not original
    assert published.seq == 1
    assert published.job_id == "job-1"
    assert published.project_id == "proj-1"
    assert published.event_id == original.event_id
    assert published.type is EventType.job_progress
    assert published.progress == 0.5

    another = bus.publish_from_pipeline(_sample_pipeline_event(), job_id="job-2", project_id="proj-2")
    assert another.seq == 2

    invalid = original.model_dump()
    invalid["extra"] = "no permitido"
    with pytest.raises(ValidationError):
        bus.publish_from_pipeline(invalid, job_id="job-1", project_id="proj-1")  # type: ignore[arg-type]
    assert bus.last_seq == 2


def test_subscribe_filters_by_job_and_unregisters() -> None:
    async def scenario() -> None:
        bus = EventBus()
        assert DEFAULT_MAX_QUEUE_SIZE == 256

        async with bus.subscribe() as all_queue:
            async with bus.subscribe(job_id="job-a") as filtered_queue:
                assert bus.subscriber_count() == 2
                bus.emit(EventType.job_progress, "evento b", job_id="job-b")
                event_a = bus.emit(EventType.job_progress, "evento a", job_id="job-a")
                assert filtered_queue.qsize() == 1
                received = filtered_queue.get_nowait()
                assert received.seq == event_a.seq
                assert received.job_id == "job-a"
                assert all_queue.qsize() == 2
                assert await asyncio.wait_for(all_queue.get(), 1.0)
                assert await asyncio.wait_for(all_queue.get(), 1.0)
            assert bus.subscriber_count() == 1
        assert bus.subscriber_count() == 0

    asyncio.run(scenario())


def test_slow_subscriber_never_blocks_emitter_and_keeps_latest() -> None:
    async def scenario() -> None:
        bus = EventBus(max_queue_size=3)
        async with bus.subscribe() as slow_queue:
            for index in range(500):
                bus.emit(EventType.job_progress, f"evento {index}", job_id="job-1")
            assert slow_queue.qsize() == 3
            received = [slow_queue.get_nowait() for _ in range(3)]
            assert [event.seq for event in received] == [497, 498, 499]
            assert [event.message for event in received] == [
                "evento 497",
                "evento 498",
                "evento 499",
            ]

    asyncio.run(scenario())


def test_emit_from_worker_thread_wakes_loop_subscriber() -> None:
    async def scenario() -> None:
        bus = EventBus()
        async with bus.subscribe() as queue:
            thread = threading.Thread(
                target=lambda: bus.emit(
                    EventType.job_progress,
                    "desde hilo",
                    job_id="job-1",
                    project_id="proj-1",
                )
            )
            thread.start()
            thread.join()
            event = await asyncio.wait_for(queue.get(), 1.0)
            assert event.message == "desde hilo"
            assert event.seq == 0

    asyncio.run(scenario())


# -- WebSocket /ws/events -----------------------------------------------


def test_ws_rejects_missing_or_invalid_token_with_401(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    clear_settings_cache()

    for path, headers in [
        ("/ws/events", None),
        ("/ws/events?token=incorrecto", None),
        ("/ws/events", {"Authorization": "Bearer incorrecto"}),
        ("/ws/events?token=", {"Authorization": "Basic algo"}),
    ]:
        with pytest.raises(WebSocketDenialResponse) as exc_info:
            with client.websocket_connect(path, headers=headers or {}):
                pass
        response = exc_info.value
        assert response.status_code == 401
        body = response.json()
        assert set(body) == {"schema_version", "code", "message", "details"}
        assert body["schema_version"] == "1.0.0"
        assert body["code"] == "UNAUTHORIZED"
        assert TOKEN not in response.content.decode("utf-8")
        assert "incorrecto" not in response.content.decode("utf-8")


def test_ws_accepts_query_token_and_streams_valid_events(
    app: FastAPI,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    clear_settings_cache()
    bus: EventBus = app.state.event_bus

    with client.websocket_connect(f"/ws/events?token={TOKEN}") as websocket:
        emitted = [
            bus.emit(
                EventType.job_created,
                "Trabajo encolado.",
                job_id="job-1",
                project_id="proj-1",
                phase=EventPhase.queued,
            ),
            bus.emit(
                EventType.job_progress,
                "Fase completada: tts.",
                job_id="job-1",
                project_id="proj-1",
                phase=EventPhase.tts,
                progress=0.5,
                payload={"frame": 1},
            ),
            bus.emit(
                EventType.job_completed,
                "Video generado.",
                job_id="job-1",
                project_id="proj-1",
                phase=EventPhase.completed,
                progress=1.0,
                payload=EventPayload(output_video_path="output/video.mp4"),
            ),
        ]
        received = [websocket.receive_json() for _ in range(3)]

    assert [item["seq"] for item in received] == [event.seq for event in emitted]
    assert received[0]["seq"] < received[1]["seq"] < received[2]["seq"]
    assert all(item["schema_version"] == "1.0.0" for item in received)
    for raw in received:
        parsed = Event.model_validate(raw)
        assert parsed.job_id == "job-1"
        assert parsed.project_id == "proj-1"
        assert parsed.timestamp.tzinfo is not None


def test_ws_accepts_authorization_bearer_and_filters_job_id(
    app: FastAPI,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    clear_settings_cache()
    bus: EventBus = app.state.event_bus

    with client.websocket_connect(
        "/ws/events?job_id=job-a",
        headers={"Authorization": f"Bearer {TOKEN}"},
    ) as websocket:
        bus.emit(EventType.job_progress, "Evento de job-b.", job_id="job-b")
        expected = bus.emit(EventType.job_progress, "Evento de job-a.", job_id="job-a")
        received = websocket.receive_json()

    assert received["seq"] == expected.seq
    assert received["job_id"] == "job-a"
    assert received["message"] == "Evento de job-a."


def test_ws_emits_configurable_heartbeat(
    app: FastAPI,
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    clear_settings_cache()
    app.state.heartbeat_interval_sec = 0.05

    with client.websocket_connect(f"/ws/events?token={TOKEN}") as websocket:
        first = websocket.receive_json()
        second = websocket.receive_json()

    assert first["type"] == "engine.heartbeat"
    assert second["type"] == "engine.heartbeat"
    assert second["seq"] > first["seq"]
    Event.model_validate(first)
    Event.model_validate(second)


def test_ws_heartbeat_interval_from_environment(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("LAINA_WS_HEARTBEAT_SEC", "0.05")
    clear_settings_cache()

    with client.websocket_connect(f"/ws/events?token={TOKEN}") as websocket:
        payload = websocket.receive_json()

    assert payload["type"] == "engine.heartbeat"
    Event.model_validate(payload)

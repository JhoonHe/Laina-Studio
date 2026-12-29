"""Pruebas de integración de Fase 2 (T-016): E2E, OpenAPI y recuperación tras reinicio.

La suite cubre:

1. **E2E real sobre loopback dinámico:** arranca ``uvicorn`` en ``127.0.0.1:0``
   con ``LAINA_DATA_DIR`` y ``LAINA_SESSION_TOKEN`` aislados e inyecta
   proveedores dobles deterministas (sin GPU ni red). Crea un proyecto por REST,
   encola un ``full_pipeline`` y observa el progreso real por REST y WebSocket
   ``/ws/events``.
2. **Recuperación tras reinicio abrupto:** ejecuta las fases hasta completar la
   voz de las 4 escenas y la transcripción de ``scene-01``, simula una muerte
   abrupta del worker dejando el trabajo ``running`` en SQLite WAL, reinicia una
   segunda instancia sobre el mismo ``LAINA_DATA_DIR`` y confirma que el trabajo
   se retoma automáticamente reutilizando el audio y los subtítulos ya
   persistidos hasta finalizar en ``done`` con el proyecto actualizado.
3. **Apagado ordenado con ``POST /shutdown``:** verifica que un trabajo en curso
   se devuelve a ``pending`` conservando checkpoints y lo completa una segunda
   instancia reutilizando la caché por escena.
4. **Conformidad de contratos:** valida rutas, métodos, códigos HTTP,
   ``schema_version`` y ``additionalProperties: false`` de forma recursiva frente
   a ``contracts/openapi.yaml``, usando un validador JSON Schema 2020-12 mínimo
   sin dependencias nuevas, y valida cada evento contra
   ``contracts/event.schema.json``.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
import yaml
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect as ws_connect

from engine.api import app as app_module
from engine.api.app import create_app
from engine.api.events import EventBus
from engine.api.server import create_loopback_socket
from engine.config import Settings, clear_settings_cache
from engine.core.catalog_validator import CatalogValidator
from engine.core.hashing import hash_audio
from engine.core.models.event import Event
from engine.core.models.job import Job, JobPhase, JobType
from engine.core.models.storyboard import (
    CaptionWord,
    Scene,
    SceneAudio,
    Storyboard,
)
from engine.core.pipeline import Pipeline
from engine.providers.script_mock import MockScriptProvider
from engine.workers.job_worker import JobWorker

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACTS_DIR = REPO_ROOT / "contracts"
CATALOG_PATH = REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"
OPENAPI_PATH = CONTRACTS_DIR / "openapi.yaml"

TOKEN = "token-e2e-fase2-7a91c3"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
TOPIC = "Cómo ahorrar energía en casa"
SCENE_IDS = ["scene-01", "scene-02", "scene-03", "scene-04"]
TERMINAL_EVENT_TYPES = {"job.completed", "job.failed", "job.cancelled"}


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    clear_settings_cache()
    yield
    clear_settings_cache()


# ===========================================================================
# Validador de contratos (JSON Schema 2020-12 mínimo + OpenAPI 3.1)
# ===========================================================================


class ContractViolation(AssertionError):
    """El documento no cumple el contrato de ``contracts/``."""


_JSON_CACHE: dict[Path, Any] = {}
_OPENAPI_CACHE: dict[str, Any] | None = None


def _load_json(path: Path) -> Any:
    resolved = path.resolve()
    if resolved not in _JSON_CACHE:
        _JSON_CACHE[resolved] = json.loads(resolved.read_text(encoding="utf-8"))
    return _JSON_CACHE[resolved]


def _load_openapi() -> dict[str, Any]:
    global _OPENAPI_CACHE
    if _OPENAPI_CACHE is None:
        _OPENAPI_CACHE = yaml.safe_load(OPENAPI_PATH.read_text(encoding="utf-8"))
    return _OPENAPI_CACHE


def _json_type_matches(value: Any, expected: str) -> bool:
    if expected == "null":
        return value is None
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    raise ContractViolation(f"Tipo JSON Schema no soportado por el test: {expected}")


def _resolve_pointer(doc: Any, pointer: str) -> Any:
    if pointer in ("", "#", "#/"):
        return doc
    if pointer.startswith("#"):
        pointer = pointer[1:]
    if pointer.startswith("/"):
        pointer = pointer[1:]
    current = doc
    for raw_part in pointer.split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            current = current[int(part)]
        else:
            if not isinstance(current, dict) or part not in current:
                raise ContractViolation(f"$ref no resoluble: #{pointer}")
            current = current[part]
    return current


def _resolve_ref(
    ref: str, current_doc: Any, current_dir: Path
) -> tuple[Any, Any, Path]:
    if ref.startswith("#"):
        return _resolve_pointer(current_doc, ref), current_doc, current_dir
    file_part, _sep, fragment = ref.partition("#")
    target_path = (current_dir / file_part).resolve()
    doc = _load_json(target_path)
    pointer = f"#{fragment}" if fragment else "#"
    return _resolve_pointer(doc, pointer), doc, target_path.parent


def _format_path(path: str, key: str | None) -> str:
    return f"{path}.{key}" if key is not None else path


def _validate_schema(
    instance: Any,
    schema: Any,
    current_doc: Any,
    current_dir: Path,
    path: str = "$",
) -> None:
    if schema is True:
        return
    if schema is False:
        raise ContractViolation(f"{path}: esquema booleano false")
    if not isinstance(schema, dict):
        raise ContractViolation(f"{path}: esquema inválido: {schema!r}")

    if "$ref" in schema:
        target, doc, directory = _resolve_ref(
            str(schema["$ref"]), current_doc, current_dir
        )
        _validate_schema(
            instance,
            target,
            doc,
            directory,
            path,
        )
        return

    if "anyOf" in schema:
        errors: list[str] = []
        for branch in schema["anyOf"]:
            try:
                _validate_schema(
                    instance,
                    branch,
                    current_doc,
                    current_dir,
                    path,
                )
                break
            except ContractViolation as exc:
                errors.append(str(exc))
        else:
            raise ContractViolation(
                f"{path}: no cumple ninguna rama anyOf ({'; '.join(errors)})"
            )
        return

    if "oneOf" in schema:
        matches = 0
        for branch in schema["oneOf"]:
            try:
                _validate_schema(
                    instance,
                    branch,
                    current_doc,
                    current_dir,
                    path,
                )
                matches += 1
            except ContractViolation:
                pass
        if matches != 1:
            raise ContractViolation(f"{path}: oneOf esperaba 1 rama, hubo {matches}")
        return

    if "const" in schema and instance != schema["const"]:
        raise ContractViolation(
            f"{path}: se esperaba const {schema['const']!r}, recibido {instance!r}"
        )

    if "enum" in schema:
        enum_values = schema["enum"]
        if not any(instance == item and type(instance) is type(item) or instance == item for item in enum_values):
            raise ContractViolation(
                f"{path}: valor {instance!r} fuera del enum {enum_values!r}"
            )

    if "type" in schema:
        expected = schema["type"]
        types = expected if isinstance(expected, list) else [expected]
        if not any(_json_type_matches(instance, item) for item in types):
            raise ContractViolation(
                f"{path}: tipo {type(instance).__name__} no coincide con {types!r}"
            )

    if isinstance(instance, str):
        min_length = schema.get("minLength")
        if min_length is not None and len(instance) < int(min_length):
            raise ContractViolation(f"{path}: longitud {len(instance)} < {min_length}")
        max_length = schema.get("maxLength")
        if max_length is not None and len(instance) > int(max_length):
            raise ContractViolation(f"{path}: longitud {len(instance)} > {max_length}")
        pattern = schema.get("pattern")
        if pattern is not None and re.search(str(pattern), instance) is None:
            raise ContractViolation(f"{path}: no cumple pattern {pattern!r}")
        if schema.get("format") == "date-time":
            try:
                parsed = datetime.fromisoformat(instance.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ContractViolation(f"{path}: date-time inválido {instance!r}") from exc
            if parsed.tzinfo is None:
                raise ContractViolation(f"{path}: date-time sin zona horaria")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        minimum = schema.get("minimum")
        if minimum is not None and instance < minimum:
            raise ContractViolation(f"{path}: {instance} < minimum {minimum}")
        maximum = schema.get("maximum")
        if maximum is not None and instance > maximum:
            raise ContractViolation(f"{path}: {instance} > maximum {maximum}")

    if isinstance(instance, list):
        min_items = schema.get("minItems")
        if min_items is not None and len(instance) < int(min_items):
            raise ContractViolation(f"{path}: {len(instance)} items < minItems {min_items}")
        max_items = schema.get("maxItems")
        if max_items is not None and len(instance) > int(max_items):
            raise ContractViolation(f"{path}: {len(instance)} items > maxItems {max_items}")
        item_schema = schema.get("items")
        if item_schema is not None:
            for index, item in enumerate(instance):
                _validate_schema(
                    item,
                    item_schema,
                    current_doc,
                    current_dir,
                    f"{path}[{index}]",
                )

    if isinstance(instance, dict):
        properties = schema.get("properties") or {}
        required = schema.get("required") or []
        for key in required:
            if key not in instance:
                raise ContractViolation(f"{path}: falta propiedad requerida '{key}'")
        for key, value in instance.items():
            if key in properties:
                _validate_schema(
                    value,
                    properties[key],
                    current_doc,
                    current_dir,
                    _format_path(path, key),
                )
                continue
            additional = schema.get("additionalProperties", True)
            if additional is False:
                raise ContractViolation(
                    f"{path}: propiedad adicional no permitida '{key}'"
                )
            if isinstance(additional, dict):
                _validate_schema(
                    value,
                    additional,
                    current_doc,
                    current_dir,
                    _format_path(path, key),
                )


def validate_json_schema(instance: Any, schema_filename: str) -> None:
    doc = _load_json(CONTRACTS_DIR / schema_filename)
    _validate_schema(instance, doc, doc, CONTRACTS_DIR)


def _deref_schema(
    schema: Any, current_doc: Any, current_dir: Path
) -> tuple[Any, Any, Path]:
    seen = 0
    while isinstance(schema, dict) and "$ref" in schema:
        schema, current_doc, current_dir = _resolve_ref(
            str(schema["$ref"]), current_doc, current_dir
        )
        seen += 1
        if seen > 20:
            raise ContractViolation("Cadena de $ref demasiado profunda")
    return schema, current_doc, current_dir


def validate_openapi_request(
    payload: Any, path_template: str, method: str
) -> None:
    openapi = _load_openapi()
    operation = openapi["paths"][path_template][method.lower()]
    body_spec = operation.get("requestBody")
    if body_spec is None:
        raise AssertionError(f"{method.upper()} {path_template} no declara requestBody")
    content = body_spec.get("content") or {}
    schema = content["application/json"]["schema"]
    _validate_schema(payload, schema, openapi, CONTRACTS_DIR, "$")


def _assert_extra_property_rejected(
    body: Any,
    schema: Any,
    label: str,
) -> None:
    """Confirma que un objeto cerrado rechaza una propiedad adicional."""
    if not isinstance(body, dict):
        return
    openapi = _load_openapi()
    resolved, doc, directory = _deref_schema(schema, openapi, CONTRACTS_DIR)
    if not isinstance(resolved, dict) or resolved.get("additionalProperties") is not False:
        return
    tampered = dict(body)
    tampered["__propiedad_adicional_no_permitida__"] = True
    try:
        _validate_schema(
            tampered,
            schema,
            doc,
            directory,
            "$",
        )
    except ContractViolation:
        return
    raise AssertionError(f"{label}: el esquema aceptó una propiedad adicional")


def validate_openapi_response_body(
    body: Any,
    path_template: str,
    method: str,
    status_code: int,
) -> Any:
    openapi = _load_openapi()
    operation = openapi["paths"][path_template][method.lower()]
    status_key = str(status_code)
    if status_key not in operation["responses"]:
        raise AssertionError(
            f"{method.upper()} {path_template}: HTTP {status_code} no declarado en openapi.yaml"
        )
    response_spec = operation["responses"][status_key]
    seen = 0
    while isinstance(response_spec, dict) and "$ref" in response_spec:
        response_spec = _resolve_pointer(openapi, str(response_spec["$ref"]))
        seen += 1
        if seen > 20:
            raise ContractViolation("Cadena de $ref de respuesta demasiado profunda")
    content = response_spec.get("content") or {}
    if not content:
        return None
    media = content.get("application/json")
    if media is None:
        return None
    schema = media["schema"]
    _validate_schema(
        body,
        schema,
        openapi,
        CONTRACTS_DIR,
        "$",
    )
    resolved, _doc, _directory = _deref_schema(schema, openapi, CONTRACTS_DIR)
    if isinstance(resolved, dict):
        props = resolved.get("properties")
        if isinstance(props, dict) and "schema_version" in props:
            if not isinstance(body, dict):
                raise ContractViolation("La respuesta con schema_version debe ser objeto")
            if "schema_version" not in (resolved.get("required") or []):
                raise AssertionError("schema_version debe ser requerido en el contrato")
            if body.get("schema_version") != "1.0.0":
                raise ContractViolation(
                    f"schema_version inválido: {body.get('schema_version')!r}"
                )
    _assert_extra_property_rejected(
        body, schema, f"{method.upper()} {path_template} [{status_code}]"
    )
    return body


def validate_openapi_response(
    response: Any,
    path_template: str,
    method: str,
) -> Any:
    """Valida una respuesta HTTP real contra ``contracts/openapi.yaml``."""
    openapi = _load_openapi()
    operation = openapi["paths"][path_template][method.lower()]
    status_key = str(response.status_code)
    if status_key not in operation["responses"]:
        raise AssertionError(
            f"{method.upper()} {path_template}: HTTP {response.status_code} no declarado; "
            f"declarados={sorted(operation['responses'])}"
        )
    responses = operation["responses"][status_key]
    while isinstance(responses, dict) and "$ref" in responses:
        responses = _resolve_pointer(openapi, str(responses["$ref"]))
    if not (responses.get("content") or {}):
        if response.content:
            raise AssertionError(
                f"{method.upper()} {path_template} [{response.status_code}] debe estar vacío"
            )
        return None
    return validate_openapi_response_body(
        response.json(), path_template, method, response.status_code
    )


def assert_event_contract(raw: Any) -> Event:
    """Valida un evento contra ``event.schema.json`` y contra el modelo Pydantic."""
    if isinstance(raw, Event):
        raw = raw.model_dump(mode="json")
    validate_json_schema(raw, "event.schema.json")
    parsed = Event.model_validate(raw)
    assert parsed.schema_version == "1.0.0"
    return parsed


def assert_monotonic_event_stream(raw_events: list[Any], context: str) -> list[Event]:
    parsed_events = [assert_event_contract(item) for item in raw_events]
    seqs = [event.seq for event in parsed_events]
    assert seqs == sorted(seqs), f"{context}: seq no es monótono ({seqs})"
    assert len(seqs) == len(set(seqs)), f"{context}: seq duplicado ({seqs})"
    return parsed_events


# ===========================================================================
# Utilidades de servidor real loopback y streaming WebSocket
# ===========================================================================


def wait_until(
    predicate: Any,
    *,
    timeout: float = 10.0,
    interval: float = 0.02,
    message: str = "Condición no alcanzada a tiempo",
) -> Any:
    deadline = time.monotonic() + timeout
    last_error: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except BaseException as exc:  # noqa: BLE001 - reintento controlado del test
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            last_error = exc
        time.sleep(interval)
    if last_error is not None:
        raise AssertionError(f"{message}: ultimo error={last_error!r}") from last_error
    raise AssertionError(message)


class LiveEngineServer:
    """Servidor uvicorn real en ``127.0.0.1:0`` ejecutado en un hilo del test."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.sock = create_loopback_socket(0)
        host, port = self.sock.getsockname()[:2]
        assert host == "127.0.0.1"
        self.host = str(host)
        self.port = int(port)
        self.config = uvicorn.Config(
            app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
            lifespan="on",
        )
        self.server = uvicorn.Server(self.config)
        self.error: BaseException | None = None
        self.thread = threading.Thread(
            target=self._run,
            name=f"uvicorn-test-{self.port}",
            daemon=True,
        )
        app.state.shutdown_hook = self.request_shutdown

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def ws_events_url(self) -> str:
        return f"ws://{self.host}:{self.port}/ws/events"

    def request_shutdown(self) -> None:
        self.server.should_exit = True

    def _run(self) -> None:
        try:
            self.server.run(sockets=[self.sock])
        except BaseException as exc:  # noqa: BLE001 - se propaga al hilo principal
            self.error = exc

    def start(self, timeout: float = 15.0) -> "LiveEngineServer":
        self.thread.start()

        def _ready() -> bool:
            if self.error is not None:
                raise self.error
            if not self.thread.is_alive() and not self.server.started:
                raise AssertionError("El servidor uvicorn terminó antes de arrancar")
            if not self.server.started:
                return False
            try:
                with httpx.Client(trust_env=False, timeout=1.0) as client:
                    response = client.get(f"{self.base_url}/health")
                return response.status_code == 200
            except httpx.HTTPError:
                return False

        wait_until(
            _ready,
            timeout=timeout,
            message=f"El servidor uvicorn en {self.base_url} no quedó listo",
        )
        return self

    def stop(self, timeout: float = 15.0) -> None:
        self.server.should_exit = True
        if self.thread.is_alive():
            self.thread.join(timeout)
        with suppress(OSError):
            self.sock.close()

    @property
    def stopped(self) -> bool:
        return not self.thread.is_alive()


class EventStreamCollector:
    """Cliente WebSocket real que recolecta mensajes JSON en segundo plano."""

    def __init__(self, uri: str) -> None:
        self.uri = uri
        self.events: list[dict[str, Any]] = []
        self.error: BaseException | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._connected = threading.Event()
        self.thread = threading.Thread(
            target=self._run,
            name="ws-test-collector",
            daemon=True,
        )

    def _run(self) -> None:
        try:
            with ws_connect(
                self.uri,
                open_timeout=5.0,
                close_timeout=2.0,
                proxy=None,
                max_size=None,
            ) as connection:
                self._connected.set()
                while not self._stop.is_set():
                    try:
                        raw = connection.recv(timeout=0.1)
                    except TimeoutError:
                        continue
                    except ConnectionClosed:
                        break
                    payload = json.loads(raw)
                    with self._lock:
                        self.events.append(payload)
        except BaseException as exc:  # noqa: BLE001 - se reporta en start/wait
            if not self._connected.is_set():
                self.error = exc
            self._connected.set()

    def start(self, timeout: float = 5.0) -> "EventStreamCollector":
        self.thread.start()
        if not self._connected.wait(timeout):
            raise AssertionError(f"El WebSocket {self.uri} no conectó en {timeout}s")
        if self.error is not None:
            raise AssertionError(f"Fallo al conectar WebSocket {self.uri}: {self.error!r}")
        return self

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.events)

    def wait_for(
        self,
        predicate: Any,
        *,
        timeout: float = 10.0,
        message: str = "Evento WebSocket esperado no recibido",
    ) -> list[dict[str, Any]]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            events = self.snapshot()
            if predicate(events):
                return events
            time.sleep(0.02)
        raise AssertionError(f"{message}; recibidos={self.snapshot()!r}")

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self.thread.is_alive():
            self.thread.join(timeout)


class RecordingEventBus(EventBus):
    """``EventBus`` real que conserva copia de todos los eventos emitidos."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._recorded: list[Event] = []
        self._record_lock = threading.Lock()

    @property
    def recorded(self) -> list[Event]:
        with self._record_lock:
            return list(self._recorded)

    def _record(self, event: Event) -> None:
        with self._record_lock:
            self._recorded.append(event)

    def emit(self, type_: Any, message: str, **kwargs: Any) -> Event:
        event = super().emit(type_, message, **kwargs)
        self._record(event)
        return event

    def publish_from_pipeline(
        self, event: Event, *, job_id: str, project_id: str
    ) -> Event:
        published = super().publish_from_pipeline(
            event, job_id=job_id, project_id=project_id
        )
        self._record(published)
        return published


# ===========================================================================
# Dobles deterministas de proveedores (sin GPU ni red)
# ===========================================================================


def make_storyboard() -> Storyboard:
    return asyncio.run(MockScriptProvider().generate(topic=TOPIC))


def make_settings(tmp_path: Path, data_dir: Path | None = None) -> Settings:
    return Settings(
        laina_data_dir=data_dir or (tmp_path / "data"),
        laina_models_dir=tmp_path / "models",
        hf_home=tmp_path / "hf-cache",
        laina_engine_port=0,
        laina_session_token=TOKEN,
    )


class ProviderLedger:
    """Registro compartido (thread-safe) de llamadas a los proveedores dobles."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tts_events: list[tuple[str, str, str, str]] = []
        self.transcribe_events: list[tuple[str, str, str, str]] = []
        self.script_calls: list[str] = []
        self.render_calls: list[str] = []
        self._hash_to_scene: dict[str, str] = {}

    def record_script(self, label: str) -> None:
        with self._lock:
            self.script_calls.append(label)

    def record_tts(
        self, label: str, scene_id: str, outcome: str, content_hash: str
    ) -> None:
        with self._lock:
            self.tts_events.append((label, scene_id, outcome, content_hash))
            self._hash_to_scene[content_hash] = scene_id

    def record_transcribe(
        self, label: str, scene_id: str, audio_path: str, outcome: str
    ) -> None:
        with self._lock:
            self.transcribe_events.append((label, scene_id, audio_path, outcome))

    def record_render(self, label: str) -> None:
        with self._lock:
            self.render_calls.append(label)

    def scene_for_hash(self, content_hash: str) -> str | None:
        with self._lock:
            return self._hash_to_scene.get(content_hash)


async def _wait_gate(gate: threading.Event | None) -> None:
    if gate is None:
        return
    while not gate.is_set():
        await asyncio.sleep(0.01)


class FakeScriptProvider:
    def __init__(self, ledger: ProviderLedger, label: str, storyboard: Storyboard) -> None:
        self._ledger = ledger
        self._label = label
        self._storyboard = storyboard

    async def generate(self, *, topic: str) -> Storyboard:
        self._ledger.record_script(self._label)
        return self._storyboard.model_copy(deep=True)


class FakeCachingTTSProvider:
    """TTS determinista con caché real en disco por ``contentHash``."""

    def __init__(
        self,
        ledger: ProviderLedger,
        label: str,
        *,
        gate: threading.Event | None = None,
    ) -> None:
        self._ledger = ledger
        self._label = label
        self._gate = gate

    def _provider_value(self, voice: Any) -> str:
        provider = getattr(voice, "provider", "")
        return str(getattr(provider, "value", provider))

    async def synthesize(
        self, *, scene: Scene, voice: Any, output_dir: Path
    ) -> SceneAudio:
        await _wait_gate(self._gate)
        content_hash = hash_audio(
            narration=scene.narration,
            provider=self._provider_value(voice),
            voice_id=voice.voiceId,
            speed=voice.speed,
        )
        filename = f"{scene.id}-{content_hash[:16]}.wav"
        target = Path(output_dir) / filename
        if target.is_file():
            self._ledger.record_tts(
                self._label, scene.id, "cache_hit", content_hash
            )
        else:
            self._ledger.record_tts(
                self._label, scene.id, "synthesized", content_hash
            )
            await asyncio.sleep(0.005)
            output_dir.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f"{target.name}.tmp")
            tmp.write_bytes(b"RIFF" + b"\x00" * 64)
            os.replace(tmp, target)
        return SceneAudio(
            path=filename,
            sampleRate=24_000,
            durationSec=2.0,
            contentHash=content_hash,
        )


class BlockingFirstTTSProvider(FakeCachingTTSProvider):
    """Bloquea la primera síntesis hasta que el test libera el evento."""

    def __init__(
        self,
        ledger: ProviderLedger,
        label: str,
        *,
        started: threading.Event,
        release: threading.Event,
    ) -> None:
        super().__init__(ledger, label)
        self._started = started
        self._release = release
        self._blocked = False

    async def synthesize(
        self, *, scene: Scene, voice: Any, output_dir: Path
    ) -> SceneAudio:
        if not self._blocked:
            self._blocked = True
            self._started.set()
            while not self._release.is_set():
                await asyncio.sleep(0.01)
        return await super().synthesize(scene=scene, voice=voice, output_dir=output_dir)


class FakeTranscriber:
    """Transcriptor determinista; opcionalmente simula una caída abrupta."""

    def __init__(
        self,
        ledger: ProviderLedger,
        label: str,
        *,
        gate: threading.Event | None = None,
        crash_on_scene: str | None = None,
    ) -> None:
        self._ledger = ledger
        self._label = label
        self._gate = gate
        self._crash_on_scene = crash_on_scene
        self._crashed = False

    async def transcribe(self, *, audio: SceneAudio) -> list[CaptionWord]:
        await _wait_gate(self._gate)
        scene_id = self._ledger.scene_for_hash(audio.contentHash)
        if scene_id is None:
            scene_id = Path(audio.path).stem
        should_crash = (
            not self._crashed
            and self._crash_on_scene is not None
            and scene_id == self._crash_on_scene
        )
        if should_crash:
            self._crashed = True
            self._ledger.record_transcribe(
                self._label, scene_id, audio.path, "crash"
            )
            # Simula la muerte abrupta del worker (tarea cancelada sin limpieza).
            raise asyncio.CancelledError("caída abrupta simulada del worker")
        await asyncio.sleep(0.005)
        self._ledger.record_transcribe(self._label, scene_id, audio.path, "ok")
        return [
            CaptionWord(word="hola", startSec=0.0, endSec=0.35, confidence=0.99),
            CaptionWord(word="energia", startSec=0.4, endSec=0.8, confidence=0.97),
        ]


class FakeRenderer:
    def __init__(self, ledger: ProviderLedger, label: str) -> None:
        self._ledger = ledger
        self._label = label

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        await asyncio.sleep(0.005)
        self._ledger.record_render(self._label)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"fake-mp4-content")
        return str(output_path)


class FakeProviderFactory:
    """Fábrica inyectada en ``engine.api.app.ProviderFactory`` para el test."""

    def __init__(
        self,
        *,
        ledger: ProviderLedger,
        label: str,
        storyboard: Storyboard,
        gate: threading.Event | None = None,
        crash_on_transcribe_scene: str | None = None,
        tts_provider: Any | None = None,
    ) -> None:
        self._ledger = ledger
        self._label = label
        self._storyboard = storyboard
        self._gate = gate
        self._crash_on_transcribe_scene = crash_on_transcribe_scene
        self._tts_provider = tts_provider
        self._validator = CatalogValidator.from_catalog_file(CATALOG_PATH)

    def build_pipeline(
        self,
        *,
        workspace: Path,
        storyboard: Storyboard | None = None,
        on_event: Any = None,
        cancel_check: Any = None,
        on_checkpoint: Any = None,
        job_id: str | None = None,
        project_id: str | None = None,
        **_: Any,
    ) -> Pipeline:
        tts_provider = self._tts_provider or FakeCachingTTSProvider(
            self._ledger, self._label, gate=self._gate
        )
        return Pipeline(
            script_provider=FakeScriptProvider(
                self._ledger, self._label, self._storyboard
            ),
            tts_provider=tts_provider,
            transcriber=FakeTranscriber(
                self._ledger,
                self._label,
                gate=self._gate,
                crash_on_scene=self._crash_on_transcribe_scene,
            ),
            renderer=FakeRenderer(self._ledger, self._label),
            workspace=workspace,
            validator=self._validator,
            on_event=on_event,
            cancel_check=cancel_check,
            on_checkpoint=on_checkpoint,
            job_id=job_id,
            project_id=project_id,
        )


def build_live_app(
    monkeypatch: pytest.MonkeyPatch,
    settings: Settings,
    bus: EventBus,
    factory: FakeProviderFactory,
) -> Any:
    monkeypatch.setattr(
        app_module,
        "ProviderFactory",
        lambda **_kwargs: factory,
    )
    return create_app(settings=settings, event_bus=bus)


def _sqlite_job_row(
    db_path: Path, job_id: str
) -> tuple[str, int, str | None] | None:
    connection = sqlite3.connect(db_path)
    try:
        row = connection.execute(
            "SELECT status, attempt, finished_at FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return None
    return str(row[0]), int(row[1]), row[2]


def _sqlite_journal_mode(db_path: Path) -> str:
    connection = sqlite3.connect(db_path)
    try:
        row = connection.execute("PRAGMA journal_mode").fetchone()
    finally:
        connection.close()
    return str(row[0]).lower()


def _create_project(client: httpx.Client, **overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "topic": TOPIC,
        "title": "Proyecto de integración Fase 2",
        "stylePack": "editorial",
        "targetDurationSec": 40,
        "fps": 30,
    }
    payload.update(overrides)
    response = client.post("/projects", json=payload, headers=HEADERS)
    assert response.status_code == 201, response.text
    validate_openapi_response(response, "/projects", "post")
    return response.json()


def _enqueue_full_pipeline(client: httpx.Client, project_id: str) -> dict[str, Any]:
    response = client.post(
        "/jobs",
        json={"project_id": project_id, "type": "full_pipeline"},
        headers=HEADERS,
    )
    assert response.status_code == 202, response.text
    validate_openapi_response(response, "/jobs", "post")
    return response.json()


# ===========================================================================
# E2E: recuperación tras reinicio abrupto (registro running en SQLite WAL)
# ===========================================================================


def test_full_pipeline_recovers_after_abrupt_restart_reusing_scene_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LAINA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("LAINA_ENGINE_PORT", "0")

    ledger = ProviderLedger()
    storyboard = make_storyboard()
    db_path = data_dir / "laina.sqlite3"

    # -- Instancia 1: cae abruptamente durante la transcripción de scene-02 ---
    bus1 = RecordingEventBus(heartbeat_interval_sec=60.0)
    factory1 = FakeProviderFactory(
        ledger=ledger,
        label="instance-1",
        storyboard=storyboard,
        crash_on_transcribe_scene="scene-02",
    )
    app1 = build_live_app(
        monkeypatch, make_settings(tmp_path, data_dir), bus1, factory1
    )
    server1 = LiveEngineServer(app1)
    ws1: EventStreamCollector | None = None
    client1: httpx.Client | None = None
    try:
        server1.start()
        client1 = httpx.Client(
            base_url=server1.base_url, trust_env=False, timeout=10.0
        )
        project = _create_project(client1)
        project_id = project["id"]

        ws1 = EventStreamCollector(
            f"{server1.ws_events_url}?token={TOKEN}"
        ).start()
        job_payload = _enqueue_full_pipeline(client1, project_id)
        job_id = job_payload["id"]
        assert job_payload["status"] == "pending"
        assert job_payload["type"] == "full_pipeline"

        wait_until(
            lambda: any(
                event[0] == "instance-1" and event[3] == "crash"
                for event in ledger.transcribe_events
            ),
            timeout=15.0,
            message="La instancia 1 no alcanzó la caída simulada en transcripción",
        )

        # REST refleja el trabajo en curso con checkpoint parcial.
        detail_response = client1.get(f"/jobs/{job_id}", headers=HEADERS)
        assert detail_response.status_code == 200
        detail = validate_openapi_response(
            detail_response, "/jobs/{job_id}", "get"
        )
        assert detail["status"] == "running"
        assert detail["phase"] == "transcribe"
        assert detail["attempt"] == 1
        assert 0.0 < detail["progress"] < 1.0
        assert detail["finished_at"] is None
        Job.model_validate(detail)

        partial_project_response = client1.get(
            f"/projects/{project_id}", headers=HEADERS
        )
        assert partial_project_response.status_code == 200
        partial_project = validate_openapi_response(
            partial_project_response, "/projects/{project_id}", "get"
        )
        partial_storyboard = Storyboard.model_validate(
            partial_project["storyboard"]
        )
        assert [scene.id for scene in partial_storyboard.scenes] == SCENE_IDS
        assert all(scene.audio is not None for scene in partial_storyboard.scenes)
        assert partial_storyboard.scenes[0].captions
        assert not partial_storyboard.scenes[1].captions

        # Artefactos ya persistidos: 4 WAV en caché + storyboard.json, sin render.
        workspace = data_dir / "projects" / project_id
        audio_files = sorted((workspace / "audio").glob("scene-*-*.wav"))
        assert len(audio_files) == 4
        assert (workspace / "storyboard.json").is_file()
        assert ledger.render_calls == []

        # SQLite WAL contiene el registro huérfano en estado ``running``.
        assert db_path.is_file()
        assert _sqlite_journal_mode(db_path) == "wal"
        assert _sqlite_job_row(db_path, job_id) == ("running", 1, None)

        # El WebSocket real recibió progreso granular del trabajo.
        ws1.wait_for(
            lambda events: any(
                event.get("type") == "job.scene_completed"
                and event.get("phase") == "transcribe"
                and event.get("scene_id") == "scene-01"
                for event in events
            ),
            timeout=5.0,
            message="El WebSocket no recibió el progreso de transcripción",
        )

        # Apagado ordenado del proceso: el trabajo muerto permanece ``running``.
        shutdown_response = client1.post("/shutdown", headers=HEADERS)
        assert shutdown_response.status_code == 202
        validate_openapi_response(shutdown_response, "/shutdown", "post")
        assert shutdown_response.json()["accepted"] is True
    finally:
        if client1 is not None:
            client1.close()
        if ws1 is not None:
            ws1.stop()
        server1.stop()

    assert server1.stopped
    assert _sqlite_job_row(db_path, job_id) == ("running", 1, None)

    # Eventos de la instancia 1 (bus interno + WebSocket) conformes y monótonos.
    events1 = assert_monotonic_event_stream(bus1.recorded, "bus instancia 1")
    event_types1 = {event.type.value for event in events1}
    assert {"job.created", "job.started", "job.phase_changed", "job.scene_completed"} <= event_types1
    assert "engine.shutting_down" in event_types1
    assert "job.completed" not in event_types1
    ws1_raw = ws1.snapshot() if ws1 is not None else []
    assert ws1_raw, "El WebSocket debe haber recibido eventos reales"
    ws1_events = assert_monotonic_event_stream(ws1_raw, "WebSocket instancia 1")
    assert all(event.job_id == job_id for event in ws1_events if event.job_id is not None)
    assert any(
        event.job_id == job_id and event.type.value == "job.created"
        for event in ws1_events
    )
    assert any(
        event.job_id == job_id and event.scene_id == "scene-01"
        for event in ws1_events
    )

    # -- Instancia 2: misma LAINA_DATA_DIR; recupera y reutiliza la caché -----
    bus2 = RecordingEventBus(heartbeat_interval_sec=60.0)
    gate2 = threading.Event()
    factory2 = FakeProviderFactory(
        ledger=ledger,
        label="instance-2",
        storyboard=storyboard,
        gate=gate2,
    )
    app2 = build_live_app(
        monkeypatch, make_settings(tmp_path, data_dir), bus2, factory2
    )
    server2 = LiveEngineServer(app2)
    ws2: EventStreamCollector | None = None
    client2: httpx.Client | None = None
    try:
        server2.start()
        client2 = httpx.Client(
            base_url=server2.base_url, trust_env=False, timeout=10.0
        )
        ws2 = EventStreamCollector(
            f"{server2.ws_events_url}?token={TOKEN}&job_id={job_id}"
        ).start()
        # Libera el worker para que el WebSocket ya esté suscrito al trabajo.
        gate2.set()

        ws2.wait_for(
            lambda events: any(
                event.get("type") == "job.completed" and event.get("job_id") == job_id
                for event in events
            ),
            timeout=15.0,
            message="La instancia 2 no emitió job.completed por WebSocket",
        )

        # ``job.completed`` se emite justo antes de persistir ``done``: se sondea REST.
        def _job_done() -> dict[str, Any] | None:
            response = client2.get(f"/jobs/{job_id}", headers=HEADERS)
            assert response.status_code == 200
            body = validate_openapi_response(response, "/jobs/{job_id}", "get")
            return body if body["status"] == "done" else None

        done_job = wait_until(_job_done, timeout=10.0, message="El trabajo no llegó a done")
        assert done_job["phase"] == "completed"
        assert done_job["progress"] == 1.0
        assert done_job["attempt"] == 2
        assert done_job["error"] is None
        assert done_job["oom_retried"] is False
        assert done_job["artifacts"]["storyboard_path"] == "storyboard.json"
        assert done_job["artifacts"]["output_video_path"] == "output/video.mp4"
        assert len(done_job["artifacts"]["audio_paths"]) == 4
        assert all(
            path.startswith("audio/scene-") for path in done_job["artifacts"]["audio_paths"]
        )
        Job.model_validate(done_job)

        project_response = client2.get(
            f"/projects/{project_id}", headers=HEADERS
        )
        assert project_response.status_code == 200
        final_project = validate_openapi_response(
            project_response, "/projects/{project_id}", "get"
        )
        assert final_project["status"] == "done"
        assert final_project["output_video_path"] == "output/video.mp4"
        final_storyboard = Storyboard.model_validate(final_project["storyboard"])
        assert final_storyboard.schema_version == "1.0.0"
        for scene in final_storyboard.scenes:
            assert scene.audio is not None
            assert scene.audio.contentHash
            assert scene.actualDurationSec == scene.audio.durationSec
            assert scene.captions
        assert (workspace / "output" / "video.mp4").is_file()

        scenes_response = client2.get(
            f"/projects/{project_id}/scenes", headers=HEADERS
        )
        assert scenes_response.status_code == 200
        scenes_body = validate_openapi_response(
            scenes_response, "/projects/{project_id}/scenes", "get"
        )
        assert [item["id"] for item in scenes_body["items"]] == SCENE_IDS
    finally:
        if client2 is not None:
            client2.close()
        if ws2 is not None:
            ws2.stop()
        server2.stop()

    assert server2.stopped
    assert _sqlite_journal_mode(db_path) == "wal"
    final_row = _sqlite_job_row(db_path, job_id)
    assert final_row is not None
    assert final_row[0] == "done"
    assert final_row[1] == 2
    assert final_row[2] is not None

    # Eventos de la instancia 2 conformes a event.schema.json y con seq monótono.
    events2 = assert_monotonic_event_stream(bus2.recorded, "bus instancia 2")
    types2 = [event.type.value for event in events2]
    assert "job.started" in types2
    assert "job.completed" in types2
    assert "job.failed" not in types2
    completed_events = [
        event for event in events2 if event.type.value == "job.completed"
    ]
    assert len(completed_events) == 1
    completed = completed_events[0]
    assert completed.job_id == job_id
    assert completed.project_id == project_id
    assert completed.progress == 1.0
    assert completed.phase is not None and completed.phase.value == "completed"
    assert completed.payload is not None
    assert completed.payload.output_video_path is not None
    assert completed.payload.output_video_path.replace("\\", "/").endswith(
        "/output/video.mp4"
    )
    assert all(event.seq >= 0 for event in events2)

    ws2_raw = ws2.snapshot() if ws2 is not None else []
    assert ws2_raw
    ws2_events = assert_monotonic_event_stream(ws2_raw, "WebSocket instancia 2")
    assert all(event.job_id == job_id for event in ws2_events)
    assert any(event.type.value == "job.completed" for event in ws2_events)

    # -- Caché incremental: no se re-sintetiza ni se re-transcribe lo ya hecho -
    tts1 = [(scene, outcome) for label, scene, outcome, _ in ledger.tts_events if label == "instance-1"]
    assert tts1 == [
        ("scene-01", "synthesized"),
        ("scene-02", "synthesized"),
        ("scene-03", "synthesized"),
        ("scene-04", "synthesized"),
    ]
    tts2 = [(scene, outcome) for label, scene, outcome, _ in ledger.tts_events if label == "instance-2"]
    assert tts2 == [
        ("scene-01", "cache_hit"),
        ("scene-02", "cache_hit"),
        ("scene-03", "cache_hit"),
        ("scene-04", "cache_hit"),
    ]

    transcribe1 = [
        (scene, outcome)
        for label, scene, _path, outcome in ledger.transcribe_events
        if label == "instance-1"
    ]
    assert transcribe1 == [("scene-01", "ok"), ("scene-02", "crash")]
    transcribe2 = [
        (scene, outcome)
        for label, scene, _path, outcome in ledger.transcribe_events
        if label == "instance-2"
    ]
    # scene-01 ya tenía subtítulos persistidos: no se vuelve a transcribir.
    assert transcribe2 == [
        ("scene-02", "ok"),
        ("scene-03", "ok"),
        ("scene-04", "ok"),
    ]
    assert ledger.render_calls == ["instance-2"]


# ===========================================================================
# E2E: POST /shutdown ordenado devuelve el trabajo a pending y se reanuda
# ===========================================================================


def test_post_shutdown_requeues_running_job_and_second_instance_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    monkeypatch.setenv("LAINA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("LAINA_SESSION_TOKEN", TOKEN)
    monkeypatch.setenv("LAINA_ENGINE_PORT", "0")

    ledger = ProviderLedger()
    storyboard = make_storyboard()
    db_path = data_dir / "laina.sqlite3"

    tts_started = threading.Event()
    tts_release = threading.Event()
    bus1 = RecordingEventBus(heartbeat_interval_sec=60.0)
    tts1 = BlockingFirstTTSProvider(
        ledger,
        "instance-1",
        started=tts_started,
        release=tts_release,
    )
    factory1 = FakeProviderFactory(
        ledger=ledger,
        label="instance-1",
        storyboard=storyboard,
        tts_provider=tts1,
    )
    app1 = build_live_app(
        monkeypatch, make_settings(tmp_path, data_dir), bus1, factory1
    )
    server1 = LiveEngineServer(app1)
    client1: httpx.Client | None = None
    shutdown_result: dict[str, Any] = {}
    try:
        server1.start()
        client1 = httpx.Client(
            base_url=server1.base_url, trust_env=False, timeout=10.0
        )
        project = _create_project(client1)
        project_id = project["id"]
        job_payload = _enqueue_full_pipeline(client1, project_id)
        job_id = job_payload["id"]

        assert tts_started.wait(timeout=15.0), "La síntesis de voz no inició"
        running_response = client1.get(f"/jobs/{job_id}", headers=HEADERS)
        assert running_response.status_code == 200
        running = validate_openapi_response(
            running_response, "/jobs/{job_id}", "get"
        )
        assert running["status"] == "running"

        def _request_shutdown() -> None:
            with httpx.Client(
                base_url=server1.base_url, trust_env=False, timeout=15.0
            ) as client:
                shutdown_result["response"] = client.post(
                    "/shutdown", headers=HEADERS
                )

        shutdown_thread = threading.Thread(
            target=_request_shutdown, name="shutdown-test", daemon=True
        )
        shutdown_thread.start()
        wait_until(
            lambda: bool(getattr(app1.state.job_worker, "_shutting_down", False)),
            timeout=10.0,
            message="El worker no recibió la señal de apagado ordenado",
        )
        tts_release.set()
        shutdown_thread.join(timeout=15.0)
        assert not shutdown_thread.is_alive()

        shutdown_response = shutdown_result.get("response")
        assert shutdown_response is not None
        assert shutdown_response.status_code == 202
        validate_openapi_response(shutdown_response, "/shutdown", "post")
        assert shutdown_response.json()["accepted"] is True
    finally:
        tts_release.set()
        if client1 is not None:
            client1.close()
        server1.stop()

    assert server1.stopped
    assert _sqlite_journal_mode(db_path) == "wal"
    row = _sqlite_job_row(db_path, job_id)
    assert row is not None
    # Apagado ordenado: el trabajo vuelve a ``pending`` sin marcarse cancelled.
    assert row == ("pending", 1, None)
    workspace = data_dir / "projects" / project_id
    assert len(list((workspace / "audio").glob("scene-01-*.wav"))) == 1
    assert ledger.render_calls == []

    events1 = assert_monotonic_event_stream(bus1.recorded, "bus apagado ordenado")
    assert any(
        event.type.value == "engine.shutting_down" for event in events1
    )
    assert all(event.type.value != "job.cancelled" for event in events1)

    # Segunda instancia sobre el mismo LAINA_DATA_DIR: completa el trabajo.
    bus2 = RecordingEventBus(heartbeat_interval_sec=60.0)
    gate2 = threading.Event()
    factory2 = FakeProviderFactory(
        ledger=ledger,
        label="instance-2",
        storyboard=storyboard,
        gate=gate2,
    )
    app2 = build_live_app(
        monkeypatch, make_settings(tmp_path, data_dir), bus2, factory2
    )
    server2 = LiveEngineServer(app2)
    ws2: EventStreamCollector | None = None
    client2: httpx.Client | None = None
    try:
        server2.start()
        client2 = httpx.Client(
            base_url=server2.base_url, trust_env=False, timeout=10.0
        )
        ws2 = EventStreamCollector(
            f"{server2.ws_events_url}?token={TOKEN}&job_id={job_id}"
        ).start()
        gate2.set()
        ws2.wait_for(
            lambda events: any(
                event.get("type") == "job.completed" and event.get("job_id") == job_id
                for event in events
            ),
            timeout=15.0,
            message="La segunda instancia no completó el trabajo tras shutdown",
        )

        def _job_done() -> dict[str, Any] | None:
            response = client2.get(f"/jobs/{job_id}", headers=HEADERS)
            assert response.status_code == 200
            body = validate_openapi_response(response, "/jobs/{job_id}", "get")
            return body if body["status"] == "done" else None

        done_job = wait_until(_job_done, timeout=10.0, message="El trabajo no llegó a done")
        assert done_job["attempt"] == 1
        assert done_job["phase"] == "completed"
        assert done_job["progress"] == 1.0
        assert done_job["artifacts"]["output_video_path"] == "output/video.mp4"
        Job.model_validate(done_job)

        project_response = client2.get(
            f"/projects/{project_id}", headers=HEADERS
        )
        assert project_response.status_code == 200
        final_project = validate_openapi_response(
            project_response, "/projects/{project_id}", "get"
        )
        assert final_project["status"] == "done"
        assert final_project["output_video_path"] == "output/video.mp4"
        Storyboard.model_validate(final_project["storyboard"])
        assert (workspace / "output" / "video.mp4").is_file()
    finally:
        if client2 is not None:
            client2.close()
        if ws2 is not None:
            ws2.stop()
        server2.stop()

    assert server2.stopped
    final_row = _sqlite_job_row(db_path, job_id)
    assert final_row is not None
    assert final_row[0] == "done"
    assert final_row[1] == 1
    assert final_row[2] is not None

    events2 = assert_monotonic_event_stream(bus2.recorded, "bus segunda instancia")
    assert any(event.type.value == "job.completed" for event in events2)
    assert all(event.type.value != "job.failed" for event in events2)
    ws2_raw = ws2.snapshot() if ws2 is not None else []
    assert ws2_raw
    assert_monotonic_event_stream(ws2_raw, "WebSocket segunda instancia")

    # scene-01 ya estaba sintetizada: la segunda instancia la reutiliza.
    tts1 = [(scene, outcome) for label, scene, outcome, _ in ledger.tts_events if label == "instance-1"]
    assert tts1 == [("scene-01", "synthesized")]
    tts2 = [(scene, outcome) for label, scene, outcome, _ in ledger.tts_events if label == "instance-2"]
    assert tts2 == [
        ("scene-01", "cache_hit"),
        ("scene-02", "synthesized"),
        ("scene-03", "synthesized"),
        ("scene-04", "synthesized"),
    ]
    transcribe2 = [
        (scene, outcome)
        for label, scene, _path, outcome in ledger.transcribe_events
        if label == "instance-2"
    ]
    assert transcribe2 == [
        ("scene-01", "ok"),
        ("scene-02", "ok"),
        ("scene-03", "ok"),
        ("scene-04", "ok"),
    ]
    assert ledger.render_calls == ["instance-2"]


# ===========================================================================
# Conformidad con contracts/openapi.yaml y JSON Schema
# ===========================================================================


class StubWorker:
    """Worker inerte con la superficie usada por los routers REST."""

    gpu_busy = False

    def __init__(self) -> None:
        self.wake_calls = 0
        self.cancelled_ids: list[str] = []

    def wake(self) -> None:
        self.wake_calls += 1

    def request_cancel(self, job_id: str) -> None:
        self.cancelled_ids.append(job_id)

    async def stop(self) -> None:
        return None


def _collect_app_operations(routes: list[Any]) -> set[tuple[str, str]]:
    operations: set[tuple[str, str]] = set()
    excluded = {"/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}
    for route in routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            operations |= _collect_app_operations(list(original.routes))
            continue
        path = getattr(route, "path", None)
        if not path or path in excluded:
            continue
        if type(route).__name__ == "APIWebSocketRoute":
            # Contrato OpenAPI 3.1 describe el upgrade WebSocket como GET.
            operations.add(("GET", path))
            continue
        for method in getattr(route, "methods", None) or ():
            operations.add((str(method).upper(), path))
    return operations


def test_contracts_declare_schema_version_and_closed_objects() -> None:
    for filename in (
        "event.schema.json",
        "job.schema.json",
        "storyboard.schema.json",
    ):
        schema = json.loads((CONTRACTS_DIR / filename).read_text(encoding="utf-8"))
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        assert schema.get("additionalProperties") is False
        assert "schema_version" in schema.get("required", [])
        assert schema["properties"]["schema_version"].get("const") == "1.0.0"

    openapi = _load_openapi()
    assert openapi.get("openapi") == "3.1.0"
    assert openapi["info"]["version"] == "1.0.0"
    assert openapi["servers"][0]["url"].startswith("http://127.0.0.1:")

    # Todos los objetos con ``properties`` en OpenAPI son cerrados salvo
    # CatalogResponse, que por contrato admite los campos extra del catálogo.
    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if "properties" in node and not path.endswith("/CatalogResponse"):
                assert node.get("additionalProperties") is False, path
            for key, value in node.items():
                _walk(value, f"{path}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                _walk(value, f"{path}[{index}]")

    _walk(openapi, "")


def test_openapi_routes_and_methods_match_app_router(tmp_path: Path) -> None:
    openapi = _load_openapi()
    contract_ops: set[tuple[str, str]] = set()
    for path, path_item in openapi["paths"].items():
        for method in path_item:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                contract_ops.add((method.upper(), path))

    app = create_app(
        settings=make_settings(tmp_path),
        job_worker=StubWorker(),
    )
    app_ops = _collect_app_operations(list(app.routes))
    assert app_ops == contract_ops

    generated = app.openapi()
    contract_http_paths = set(openapi["paths"]) - {"/ws/events"}
    assert set(generated["paths"]) == contract_http_paths
    for path, path_item in openapi["paths"].items():
        if path == "/ws/events":
            continue
        assert set(generated["paths"][path]) == {
            method
            for method in path_item
            if method.lower() in {"get", "post", "put", "patch", "delete"}
        }


def test_openapi_endpoints_status_codes_and_closed_payloads(
    tmp_path: Path,
) -> None:
    app = create_app(
        settings=make_settings(tmp_path),
        job_worker=StubWorker(),
    )
    exercised: set[tuple[str, str]] = set()

    def check(response: Any, path: str, method: str) -> Any:
        exercised.add((method.lower(), path))
        return validate_openapi_response(response, path, method)

    with TestClient(app) as client:
        # -- Sistema y catálogo -------------------------------------------------
        health = client.get("/health")
        assert health.status_code == 200
        check(health, "/health", "get")
        assert check(
            client.get("/health", headers={"Authorization": "Bearer incorrecto"}),
            "/health",
            "get",
        )["schema_version"] == "1.0.0"

        unauthorized = client.get("/projects")
        assert unauthorized.status_code == 401
        body = check(unauthorized, "/projects", "get")
        assert body["schema_version"] == "1.0.0"
        assert body["code"] == "UNAUTHORIZED"
        assert TOKEN not in unauthorized.text

        bad_catalog_auth = client.get(
            "/catalog", headers={"Authorization": "Bearer incorrecto"}
        )
        assert bad_catalog_auth.status_code == 401
        check(bad_catalog_auth, "/catalog", "get")

        catalog = client.get("/catalog", headers=HEADERS)
        assert catalog.status_code == 200
        assert check(catalog, "/catalog", "get")["schema_version"] == "1.0.0"

        # -- Proyectos ---------------------------------------------------------
        project_payload = {
            "topic": TOPIC,
            "title": "Proyecto de contrato",
            "stylePack": "editorial",
            "targetDurationSec": 40,
            "fps": 30,
            "voice": {"provider": "kokoro", "voiceId": "em_santa", "speed": 1.0},
        }
        validate_openapi_request(project_payload, "/projects", "post")
        bad_project_payload = dict(project_payload)
        bad_project_payload["campoExtra"] = True
        with pytest.raises(ContractViolation):
            validate_openapi_request(bad_project_payload, "/projects", "post")

        created = client.post("/projects", json=project_payload, headers=HEADERS)
        assert created.status_code == 201
        project = check(created, "/projects", "post")
        assert project["schema_version"] == "1.0.0"
        project_id = project["id"]

        extra_field = client.post(
            "/projects",
            json={"topic": TOPIC, "campoExtra": True},
            headers=HEADERS,
        )
        assert extra_field.status_code == 422
        assert check(extra_field, "/projects", "post")["code"] == "VALIDATION_ERROR"

        invalid_style = client.post(
            "/projects",
            json={"topic": TOPIC, "stylePack": "estilo-inexistente"},
            headers=HEADERS,
        )
        assert invalid_style.status_code == 422
        assert (
            check(invalid_style, "/projects", "post")["code"]
            == "CATALOG_VALIDATION_ERROR"
        )

        listing = client.get("/projects", headers=HEADERS)
        assert listing.status_code == 200
        assert check(listing, "/projects", "get")["schema_version"] == "1.0.0"

        fetched = client.get(f"/projects/{project_id}", headers=HEADERS)
        assert fetched.status_code == 200
        assert check(fetched, "/projects/{project_id}", "get")["id"] == project_id

        missing_project = client.get("/projects/no-existe", headers=HEADERS)
        assert missing_project.status_code == 404
        assert (
            check(missing_project, "/projects/{project_id}", "get")["code"]
            == "NOT_FOUND"
        )

        # -- Medios del proyecto: streaming con Range y contención ------------
        media_workspace = (
            Path(app.state.settings.laina_data_dir) / "projects" / project_id
        )
        (media_workspace / "audio").mkdir(parents=True, exist_ok=True)
        (media_workspace / "output").mkdir(parents=True, exist_ok=True)
        media_wav = b"RIFF" + bytes(range(128))
        media_mp4 = b"\x00\x00\x00\x18ftypmp42" + bytes(range(128))
        (media_workspace / "audio" / "scene-contract.wav").write_bytes(media_wav)
        (media_workspace / "output" / "video.mp4").write_bytes(media_mp4)
        media_path = "/projects/{project_id}/media"
        media_url = f"/projects/{project_id}/media"

        media_unauthorized = client.get(
            media_url, params={"path": "audio/scene-contract.wav"}
        )
        assert media_unauthorized.status_code == 401
        assert (
            check(media_unauthorized, media_path, "get")["code"] == "UNAUTHORIZED"
        )

        media_bad_path = client.get(
            media_url,
            params={"path": "../storyboard.json"},
            headers=HEADERS,
        )
        assert media_bad_path.status_code == 400
        assert check(media_bad_path, media_path, "get")["code"] == "BAD_REQUEST"

        media_missing = client.get(
            media_url,
            params={"path": "audio/no-existe.wav"},
            headers=HEADERS,
        )
        assert media_missing.status_code == 404
        assert check(media_missing, media_path, "get")["code"] == "NOT_FOUND"

        media_operation = _load_openapi()["paths"][media_path]["get"]
        media_ok = client.get(
            media_url,
            params={"path": "audio/scene-contract.wav"},
            headers=HEADERS,
        )
        assert media_ok.status_code == 200
        assert "200" in media_operation["responses"]
        assert media_ok.content == media_wav
        assert media_ok.headers["content-type"].startswith("audio/wav")
        assert media_ok.headers.get("accept-ranges") == "bytes"
        exercised.add(("get", media_path))

        media_range = client.get(
            media_url,
            params={"path": "output/video.mp4", "token": TOKEN},
            headers={"Range": "bytes=0-9"},
        )
        assert media_range.status_code == 206
        assert "206" in media_operation["responses"]
        assert media_range.content == media_mp4[:10]
        assert (
            media_range.headers.get("content-range")
            == f"bytes 0-9/{len(media_mp4)}"
        )
        assert media_range.headers.get("accept-ranges") == "bytes"
        assert media_range.headers["content-type"].startswith("video/mp4")
        exercised.add(("get", media_path))

        patch_payload = {"title": "Título actualizado"}
        validate_openapi_request(patch_payload, "/projects/{project_id}", "patch")
        patched = client.patch(
            f"/projects/{project_id}", json=patch_payload, headers=HEADERS
        )
        assert patched.status_code == 200
        assert check(patched, "/projects/{project_id}", "patch")["title"] == "Título actualizado"

        assert client.patch(
            "/projects/no-existe", json=patch_payload, headers=HEADERS
        ).status_code == 404
        check(
            client.patch(
                "/projects/no-existe", json=patch_payload, headers=HEADERS
            ),
            "/projects/{project_id}",
            "patch",
        )

        scenes_empty = client.get(
            f"/projects/{project_id}/scenes", headers=HEADERS
        )
        assert scenes_empty.status_code == 200
        assert check(scenes_empty, "/projects/{project_id}/scenes", "get")["items"] == []
        assert (
            client.get("/projects/no-existe/scenes", headers=HEADERS).status_code
            == 404
        )

        # -- Trabajos y cola persistente --------------------------------------
        script_job_response = client.post(
            f"/projects/{project_id}/script:generate",
            json={"instructions": "Tono cercano"},
            headers=HEADERS,
        )
        assert script_job_response.status_code == 202
        script_job = check(
            script_job_response,
            "/projects/{project_id}/script:generate",
            "post",
        )
        assert script_job["schema_version"] == "1.0.0"
        assert script_job["status"] == "pending"
        assert script_job["type"] == "script"
        assert "payload_json" not in script_job

        duplicate_active = client.post(
            f"/projects/{project_id}/script:generate", headers=HEADERS
        )
        assert duplicate_active.status_code == 409
        assert (
            check(
                duplicate_active,
                "/projects/{project_id}/script:generate",
                "post",
            )["code"]
            == "CONFLICT"
        )

        blocked_delete = client.delete(
            f"/projects/{project_id}", headers=HEADERS
        )
        assert blocked_delete.status_code == 409
        check(blocked_delete, "/projects/{project_id}", "delete")

        jobs_list = client.get(
            f"/jobs?project_id={project_id}&status=pending", headers=HEADERS
        )
        assert jobs_list.status_code == 200
        jobs_body = check(jobs_list, "/jobs", "get")
        assert [item["id"] for item in jobs_body["items"]] == [script_job["id"]]

        job_detail = client.get(f"/jobs/{script_job['id']}", headers=HEADERS)
        assert job_detail.status_code == 200
        assert check(job_detail, "/jobs/{job_id}", "get")["id"] == script_job["id"]
        assert client.get("/jobs/no-existe", headers=HEADERS).status_code == 404
        check(
            client.get("/jobs/no-existe", headers=HEADERS),
            "/jobs/{job_id}",
            "get",
        )

        cancelled = client.post(
            f"/jobs/{script_job['id']}/cancel", headers=HEADERS
        )
        assert cancelled.status_code == 200
        assert check(cancelled, "/jobs/{job_id}/cancel", "post")["status"] == "cancelled"

        cancel_terminal = client.post(
            f"/jobs/{script_job['id']}/cancel", headers=HEADERS
        )
        assert cancel_terminal.status_code == 409
        check(cancel_terminal, "/jobs/{job_id}/cancel", "post")

        retried = client.post(
            f"/jobs/{script_job['id']}/retry", headers=HEADERS
        )
        assert retried.status_code == 202
        retried_body = check(retried, "/jobs/{job_id}/retry", "post")
        assert retried_body["status"] == "pending"
        assert retried_body["attempt"] == 2

        retry_active = client.post(
            f"/jobs/{script_job['id']}/retry", headers=HEADERS
        )
        assert retry_active.status_code == 409
        check(retry_active, "/jobs/{job_id}/retry", "post")

        # Deja el proyecto sin trabajo activo para editar escenas y borrar.
        assert (
            client.post(
                f"/jobs/{script_job['id']}/cancel", headers=HEADERS
            ).status_code
            == 200
        )

        # -- Importación manual de guion (script:import) ----------------------
        script_import_path = "/projects/{project_id}/script:import"
        import_payload = make_storyboard().model_dump(mode="json")
        validate_openapi_request(import_payload, script_import_path, "post")

        import_unauthorized = client.post(
            f"/projects/{project_id}/script:import", json=import_payload
        )
        assert import_unauthorized.status_code == 401
        check(import_unauthorized, script_import_path, "post")

        import_missing = client.post(
            "/projects/no-existe/script:import", json=import_payload, headers=HEADERS
        )
        assert import_missing.status_code == 404
        check(import_missing, script_import_path, "post")

        invalid_import_schema = json.loads(json.dumps(import_payload))
        invalid_import_schema.pop("title")
        import_schema_error = client.post(
            f"/projects/{project_id}/script:import",
            json=invalid_import_schema,
            headers=HEADERS,
        )
        assert import_schema_error.status_code == 422
        assert (
            check(import_schema_error, script_import_path, "post")["code"]
            == "VALIDATION_ERROR"
        )

        invalid_import_catalog = json.loads(json.dumps(import_payload))
        invalid_import_catalog["scenes"][0]["composition"]["template"] = (
            "plantilla-inexistente"
        )
        import_catalog_error = client.post(
            f"/projects/{project_id}/script:import",
            json=invalid_import_catalog,
            headers=HEADERS,
        )
        assert import_catalog_error.status_code == 422
        assert (
            check(import_catalog_error, script_import_path, "post")["code"]
            == "CATALOG_VALIDATION_ERROR"
        )

        imported_response = client.post(
            f"/projects/{project_id}/script:import",
            json=import_payload,
            headers=HEADERS,
        )
        assert imported_response.status_code == 200
        imported = check(imported_response, script_import_path, "post")
        assert imported["status"] == "ready"
        assert imported["title"] == import_payload["title"]
        assert imported["topic"] == import_payload["topic"]
        assert imported["storyboard"]["id"] == import_payload["id"]

        import_conflict_job = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "script"},
            headers=HEADERS,
        )
        assert import_conflict_job.status_code == 202
        check(import_conflict_job, "/jobs", "post")
        import_conflict = client.post(
            f"/projects/{project_id}/script:import",
            json=import_payload,
            headers=HEADERS,
        )
        assert import_conflict.status_code == 409
        assert check(import_conflict, script_import_path, "post")["code"] == "CONFLICT"
        assert (
            client.post(
                f"/jobs/{import_conflict_job.json()['id']}/cancel", headers=HEADERS
            ).status_code
            == 200
        )

        pipeline_job_response = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "full_pipeline"},
            headers=HEADERS,
        )
        assert pipeline_job_response.status_code == 202
        pipeline_job = check(pipeline_job_response, "/jobs", "post")
        stored_project = app.state.project_repo.get(project_id)
        stored_pipeline_job = app.state.job_repo.get(pipeline_job["id"])
        assert stored_project is not None and stored_pipeline_job is not None
        pipeline_phases, _ = JobWorker._resolve_phases(
            JobType.full_pipeline,
            stored_project.storyboard(),
            stored_pipeline_job.payload() or {},
        )
        assert pipeline_phases == [
            JobPhase.tts,
            JobPhase.transcribe,
            JobPhase.render,
        ]
        assert (
            client.post(
                f"/jobs/{pipeline_job['id']}/cancel", headers=HEADERS
            ).status_code
            == 200
        )

        # -- Escenas: edición validada y regeneración -------------------------
        storyboard = make_storyboard()
        app.state.project_repo.update(
            project_id, storyboard_json=storyboard.model_dump_json()
        )
        workspace = (
            Path(app.state.settings.laina_data_dir) / "projects" / project_id
        )
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "storyboard.json").write_text(
            storyboard.model_dump_json(), encoding="utf-8"
        )
        scene_id = storyboard.scenes[0].id

        scene_payload = {
            "narration": "Narración actualizada para validar la edición de escena."
        }
        validate_openapi_request(
            scene_payload,
            "/projects/{project_id}/scenes/{scene_id}",
            "patch",
        )
        scene_updated = client.patch(
            f"/projects/{project_id}/scenes/{scene_id}",
            json=scene_payload,
            headers=HEADERS,
        )
        assert scene_updated.status_code == 200
        updated_scene = check(
            scene_updated,
            "/projects/{project_id}/scenes/{scene_id}",
            "patch",
        )
        assert updated_scene["id"] == scene_id
        assert updated_scene["narration"] == scene_payload["narration"]

        invalid_scene = client.patch(
            f"/projects/{project_id}/scenes/{scene_id}",
            json={"narration": ""},
            headers=HEADERS,
        )
        assert invalid_scene.status_code == 422
        assert (
            check(
                invalid_scene,
                "/projects/{project_id}/scenes/{scene_id}",
                "patch",
            )["code"]
            == "VALIDATION_ERROR"
        )

        missing_scene = client.patch(
            f"/projects/{project_id}/scenes/no-existe",
            json=scene_payload,
            headers=HEADERS,
        )
        assert missing_scene.status_code == 404
        check(missing_scene, "/projects/{project_id}/scenes/{scene_id}", "patch")

        missing_regen_scene = client.post(
            f"/projects/{project_id}/scenes/no-existe/regenerate",
            json={},
            headers=HEADERS,
        )
        assert missing_regen_scene.status_code == 404
        check(
            missing_regen_scene,
            "/projects/{project_id}/scenes/{scene_id}/regenerate",
            "post",
        )

        regen_payload = {"steps": ["tts"]}
        validate_openapi_request(
            regen_payload,
            "/projects/{project_id}/scenes/{scene_id}/regenerate",
            "post",
        )
        regen_response = client.post(
            f"/projects/{project_id}/scenes/{scene_id}/regenerate",
            json=regen_payload,
            headers=HEADERS,
        )
        assert regen_response.status_code == 202
        regen_job = check(
            regen_response,
            "/projects/{project_id}/scenes/{scene_id}/regenerate",
            "post",
        )
        assert regen_job["type"] == "scene_regenerate"
        assert regen_job["scene_ids"] == [scene_id]

        regen_conflict = client.post(
            f"/projects/{project_id}/scenes/{scene_id}/regenerate",
            json={},
            headers=HEADERS,
        )
        assert regen_conflict.status_code == 409
        check(
            regen_conflict,
            "/projects/{project_id}/scenes/{scene_id}/regenerate",
            "post",
        )
        assert (
            client.post(
                f"/jobs/{regen_job['id']}/cancel", headers=HEADERS
            ).status_code
            == 200
        )

        # -- POST /jobs: validaciones y prerrequisitos ------------------------
        invalid_job_type = client.post(
            "/jobs",
            json={"project_id": project_id, "type": "no-existe"},
            headers=HEADERS,
        )
        assert invalid_job_type.status_code == 422
        assert check(invalid_job_type, "/jobs", "post")["code"] == "VALIDATION_ERROR"

        missing_job_project = client.post(
            "/jobs",
            json={"project_id": "no-existe", "type": "script"},
            headers=HEADERS,
        )
        assert missing_job_project.status_code == 404
        check(missing_job_project, "/jobs", "post")

        second_project = client.post(
            "/projects", json={"topic": TOPIC}, headers=HEADERS
        )
        assert second_project.status_code == 201
        second_id = check(second_project, "/projects", "post")["id"]

        prereq_error = client.post(
            "/jobs",
            json={"project_id": second_id, "type": "tts"},
            headers=HEADERS,
        )
        assert prereq_error.status_code == 409
        check(prereq_error, "/jobs", "post")

        valid_job_payload = {"project_id": second_id, "type": "script"}
        validate_openapi_request(valid_job_payload, "/jobs", "post")
        second_job_response = client.post(
            "/jobs", json=valid_job_payload, headers=HEADERS
        )
        assert second_job_response.status_code == 202
        second_job = check(second_job_response, "/jobs", "post")

        active_delete = client.delete(f"/projects/{second_id}", headers=HEADERS)
        assert active_delete.status_code == 409
        check(active_delete, "/projects/{project_id}", "delete")
        assert (
            client.post(
                f"/jobs/{second_job['id']}/cancel", headers=HEADERS
            ).status_code
            == 200
        )

        deleted = client.delete(f"/projects/{second_id}", headers=HEADERS)
        assert deleted.status_code == 204
        assert deleted.content == b""
        check(deleted, "/projects/{project_id}", "delete")

        missing_delete = client.delete(f"/projects/{second_id}", headers=HEADERS)
        assert missing_delete.status_code == 404
        check(missing_delete, "/projects/{project_id}", "delete")

        # -- WebSocket: rechazo 401 conforme a ErrorResponse ------------------
        with pytest.raises(WebSocketDenialResponse) as exc_info:
            with client.websocket_connect("/ws/events"):
                pass
        denial = exc_info.value
        assert denial.status_code == 401
        exercised.add(("get", "/ws/events"))
        validate_openapi_response_body(
            denial.json(), "/ws/events", "get", denial.status_code
        )

        # -- Shutdown ---------------------------------------------------------
        unauth_shutdown = client.post("/shutdown")
        assert unauth_shutdown.status_code == 401
        check(unauth_shutdown, "/shutdown", "post")

        shutdown = client.post("/shutdown", headers=HEADERS)
        assert shutdown.status_code == 202
        shutdown_body = check(shutdown, "/shutdown", "post")
        assert shutdown_body["schema_version"] == "1.0.0"
        assert shutdown_body["accepted"] is True

    # Todas las operaciones declaradas en OpenAPI fueron ejercitadas.
    contract_ops: set[tuple[str, str]] = set()
    for path, path_item in _load_openapi()["paths"].items():
        for method in path_item:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                contract_ops.add((method.lower(), path))
    assert exercised == contract_ops

"""Pruebas de ``MockScriptProvider`` y ``GeminiScriptProvider``."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from pathlib import Path
from typing import Any

import pytest
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError

from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import CatalogValidationError
from engine.core.models.storyboard import Storyboard
from engine.providers import script_gemini as script_gemini_module
from engine.providers.script_gemini import GeminiScriptProvider, ScriptGenerationError
from engine.providers.script_mock import MockScriptProvider

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"
TOPIC = "Cómo ahorrar energía en casa"


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def valid_storyboard_dict(topic: str = TOPIC) -> dict[str, Any]:
    storyboard = run(MockScriptProvider().generate(topic=topic))
    return storyboard.model_dump(mode="json")


class FakeResponse:
    def __init__(self, *, parsed: Any = None, text: str | None = None) -> None:
        self.parsed = parsed
        self.text = text


class FakeModels:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._response = response
        self._error = error

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._response


class FakeAio:
    def __init__(self, models: FakeModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, response: Any = None, error: Exception | None = None) -> None:
        self.models = FakeModels(response=response, error=error)
        self.aio = FakeAio(self.models)

    @property
    def calls(self) -> list[dict[str, Any]]:
        return self.models.calls


class HangingModels:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        await asyncio.Event().wait()


class HangingClient:
    def __init__(self) -> None:
        self.models = HangingModels()
        self.aio = FakeAio(self.models)  # type: ignore[arg-type]

    @property
    def calls(self) -> list[dict[str, Any]]:
        return self.models.calls


# -- MockScriptProvider ------------------------------------------------


def test_mock_provider_generates_valid_storyboard_against_schema_and_catalog() -> None:
    provider = MockScriptProvider()
    storyboard = run(provider.generate(topic=TOPIC))

    assert isinstance(storyboard, Storyboard)
    assert storyboard.schema_version == "1.0.0"
    assert storyboard.topic == TOPIC
    assert storyboard.language.value == "es"
    assert storyboard.fps.value == 30
    assert storyboard.resolution.width == 1080
    assert storyboard.resolution.height == 1920
    assert 30.0 <= storyboard.targetDurationSec <= 60.0
    assert 1 <= len(storyboard.scenes) <= 20
    assert [scene.order for scene in storyboard.scenes] == list(
        range(len(storyboard.scenes))
    )
    assert all(1.0 <= scene.durationSec <= 30.0 for scene in storyboard.scenes)

    # Revalidación estricta contra el contrato generado y contra catalog.json.
    Storyboard.model_validate(storyboard.model_dump(mode="json"))
    CatalogValidator.from_catalog_file(CATALOG_PATH).validate_storyboard(storyboard)


def test_mock_provider_is_deterministic() -> None:
    provider = MockScriptProvider()
    first = run(provider.generate(topic=TOPIC))
    second = run(MockScriptProvider().generate(topic=TOPIC))
    other = run(provider.generate(topic="Otro tema distinto"))

    assert first == second
    assert first.model_dump() == second.model_dump()
    assert first.id != other.id


def test_mock_provider_offline_and_valid_for_minimal_topic() -> None:
    storyboard = run(MockScriptProvider().generate(topic="Sol"))
    CatalogValidator.from_catalog_file(CATALOG_PATH).validate_storyboard(storyboard)
    assert storyboard.topic == "Sol"


# -- GeminiScriptProvider ----------------------------------------------


def test_gemini_uses_env_model_and_structured_response_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    payload = valid_storyboard_dict(TOPIC)
    client = FakeClient(response=FakeResponse(parsed=payload))

    provider = GeminiScriptProvider(client=client)
    storyboard = run(provider.generate(topic=TOPIC))

    assert provider.model == "gemini-flash-test-id"
    assert storyboard.id == payload["id"]
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["model"] == "gemini-flash-test-id"
    assert TOPIC in call["contents"]

    config = call["config"]
    assert config.response_mime_type == "application/json"
    assert isinstance(config.response_schema, dict)
    assert "scenes" in config.response_schema["properties"]
    # El prompt del sistema inyecta el catálogo oficial.
    assert "CATÁLOGO OFICIAL" in config.system_instruction
    assert "vertical-explainer" in config.system_instruction
    assert "em_santa" not in config.system_instruction  # no debe fijar voces ajenas
    assert "lightbulb" in config.system_instruction
    assert "colorTokens" in config.system_instruction


def test_gemini_requires_laina_gemini_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.delenv("LAINA_GEMINI_MODEL", raising=False)
    client = FakeClient(response=FakeResponse(parsed=valid_storyboard_dict()))

    provider = GeminiScriptProvider(client=client)
    with pytest.raises(ScriptGenerationError) as exc:
        run(provider.generate(topic=TOPIC))

    assert exc.value.code == "SCRIPT_CONFIG_ERROR"
    assert "LAINA_GEMINI_MODEL" in str(exc.value)
    assert client.calls == []


def test_gemini_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    provider = GeminiScriptProvider()

    with pytest.raises(ScriptGenerationError) as exc:
        run(provider.generate(topic=TOPIC))

    assert exc.value.code == "SCRIPT_CONFIG_ERROR"
    assert "GEMINI_API_KEY" in str(exc.value)


def test_gemini_parses_json_text_when_parsed_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    payload = valid_storyboard_dict(TOPIC)
    client = FakeClient(
        response=FakeResponse(parsed=None, text=json.dumps(payload, ensure_ascii=False))
    )

    storyboard = run(GeminiScriptProvider(client=client).generate(topic=TOPIC))
    assert storyboard.id == payload["id"]


def test_gemini_rejects_catalog_assets_with_catalog_validation_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    payload = copy.deepcopy(valid_storyboard_dict(TOPIC))
    payload["scenes"][0]["composition"]["template"] = "plantilla-inexistente"
    client = FakeClient(response=FakeResponse(parsed=payload))

    with pytest.raises(CatalogValidationError) as exc:
        run(GeminiScriptProvider(client=client).generate(topic=TOPIC))

    assert any("plantilla" in issue for issue in exc.value.issues)


def test_gemini_wraps_schema_violations_as_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    payload = valid_storyboard_dict(TOPIC)
    payload["targetDurationSec"] = 5.0  # viola el rango 30-60 s
    payload.pop("title")
    client = FakeClient(response=FakeResponse(parsed=payload))

    with pytest.raises(ScriptGenerationError) as exc:
        run(GeminiScriptProvider(client=client).generate(topic=TOPIC))

    assert exc.value.code == "SCRIPT_INVALID_RESPONSE"
    assert "Storyboard" in str(exc.value)


def test_gemini_wraps_invalid_json_as_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    client = FakeClient(response=FakeResponse(parsed=None, text="{no es json"))

    with pytest.raises(ScriptGenerationError) as exc:
        run(GeminiScriptProvider(client=client).generate(topic=TOPIC))

    assert exc.value.code == "SCRIPT_INVALID_RESPONSE"


def test_gemini_wraps_api_errors_and_never_leaks_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    api_error = genai_errors.APIError(
        429,
        {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "message": "límite excedido; clave super-secret-api-key",
            }
        },
    )
    client = FakeClient(error=api_error)

    with pytest.raises(ScriptGenerationError) as exc:
        run(GeminiScriptProvider(client=client).generate(topic=TOPIC))

    error = exc.value
    assert error.code == "SCRIPT_API_ERROR"
    assert "429" in str(error)
    assert "super-secret-api-key" not in str(error)
    assert "super-secret-api-key" not in (error.details or "")


def test_gemini_timeout_cuts_hanging_client_and_never_leaks_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    client = HangingClient()
    provider = GeminiScriptProvider(client=client, timeout_sec=0.05)

    started = time.monotonic()
    with pytest.raises(ScriptGenerationError) as exc:
        run(provider.generate(topic=TOPIC))
    elapsed = time.monotonic() - started

    error = exc.value
    assert error.code == "SCRIPT_TIMEOUT"
    assert "timeout" in str(error).lower()
    assert elapsed < 2.0
    assert len(client.calls) == 1
    assert "super-secret-api-key" not in str(error)
    assert "super-secret-api-key" not in (error.details or "")


def test_gemini_reads_timeout_from_env_and_passes_http_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    monkeypatch.setenv("LAINA_GEMINI_TIMEOUT_SEC", "45")
    payload = valid_storyboard_dict(TOPIC)
    fake_client = FakeClient(response=FakeResponse(parsed=payload))
    captured: dict[str, Any] = {}

    def fake_client_factory(**kwargs: Any) -> FakeClient:
        captured.update(kwargs)
        return fake_client

    monkeypatch.setattr(script_gemini_module.genai, "Client", fake_client_factory)

    provider = GeminiScriptProvider()
    assert provider.timeout_sec == 45.0
    storyboard = run(provider.generate(topic=TOPIC))
    assert storyboard.id == payload["id"]
    assert captured["api_key"] == "test-api-key"
    http_options = captured["http_options"]
    assert isinstance(http_options, types.HttpOptions)
    assert http_options.timeout == 45000


def test_gemini_timeout_defaults_and_rejects_non_positive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.setenv("LAINA_GEMINI_MODEL", "gemini-flash-test-id")
    monkeypatch.delenv("LAINA_GEMINI_TIMEOUT_SEC", raising=False)
    client = FakeClient(response=FakeResponse(parsed=valid_storyboard_dict(TOPIC)))

    provider = GeminiScriptProvider(client=client)
    assert provider.timeout_sec == 90.0

    monkeypatch.setenv("LAINA_GEMINI_TIMEOUT_SEC", "0")
    with pytest.raises(ValidationError):
        GeminiScriptProvider(client=client)

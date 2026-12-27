"""Composition root de la API: fábrica de proveedores del ``Pipeline``.

Análogo a ``engine/cli.py``, pero para el ``JobWorker``: construye las
implementaciones concretas de los protocolos de ``engine/core/interfaces.py`` y
las inyecta en un ``Pipeline`` por trabajo. El resto del motor nunca importa
proveedores concretos (Regla 1 de ``AGENTS.md``).

- **Producción:** ``GeminiScriptProvider`` (o ``MockScriptProvider`` si
  ``LAINA_USE_MOCK_SCRIPT`` está activo), ``KokoroTTSProvider`` (o
  ``EdgeTTSProvider`` si el storyboard pide ``voice.provider == "edge_tts"``),
  ``FasterWhisperTranscriber`` y ``RemotionRenderer``.
- **Pruebas:** permite inyectar los cuatro proveedores (o un validador de
  catálogo) para ejecutar el worker de forma determinista sin GPU ni red.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from engine.config import Settings
from engine.core.catalog_validator import CatalogValidator
from engine.core.interfaces import Renderer, ScriptProvider, TTSProvider, Transcriber
from engine.core.models.storyboard import Storyboard
from engine.core.pipeline import CheckpointCallback, Pipeline, VramSampler
from engine.providers.renderer_remotion import RemotionRenderer
from engine.providers.script_gemini import GeminiScriptProvider
from engine.providers.script_mock import MockScriptProvider
from engine.providers.transcriber_whisper import FasterWhisperTranscriber
from engine.providers.tts_edge import EdgeTTSProvider
from engine.providers.tts_kokoro import KokoroTTSProvider

_TRUTHY_VALUES = ("1", "true", "yes", "on")


def _env_flag(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY_VALUES


def default_catalog_path() -> Path:
    """Ruta relativa al checkout del catálogo visual canónico (cero rutas fijas)."""
    from engine.api.routes.catalog import resolve_catalog_path

    return resolve_catalog_path()


class ProviderFactory:
    """Construye un ``Pipeline`` con los proveedores concretos del motor."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        script_provider: ScriptProvider | None = None,
        tts_provider: TTSProvider | None = None,
        transcriber: Transcriber | None = None,
        renderer: Renderer | None = None,
        catalog_validator: CatalogValidator | None = None,
        catalog_path: str | Path | None = None,
    ) -> None:
        self._settings = settings if settings is not None else Settings()
        self._script_provider = script_provider
        self._tts_provider = tts_provider
        self._transcriber = transcriber
        self._renderer = renderer
        self._catalog_validator = catalog_validator
        self._catalog_path = (
            Path(catalog_path) if catalog_path is not None else default_catalog_path()
        )
        self._use_mock_script = _env_flag(os.environ.get("LAINA_USE_MOCK_SCRIPT"))

    def build_pipeline(
        self,
        *,
        workspace: Path,
        storyboard: Storyboard | None = None,
        on_event: Any = None,
        cancel_check: Any = None,
        on_checkpoint: CheckpointCallback | None = None,
        job_id: str | None = None,
        project_id: str | None = None,
        vram_sampler: VramSampler | None = None,
    ) -> Pipeline:
        """Construye un ``Pipeline`` inyectando los proveedores resueltos."""
        return Pipeline(
            script_provider=self._resolve_script_provider(),
            tts_provider=self._resolve_tts_provider(storyboard),
            transcriber=self._resolve_transcriber(workspace),
            renderer=self._resolve_renderer(workspace),
            workspace=workspace,
            validator=self._resolve_validator(),
            on_event=on_event,
            cancel_check=cancel_check,
            on_checkpoint=on_checkpoint,
            job_id=job_id,
            project_id=project_id,
            vram_sampler=vram_sampler,
        )

    # -- Resolución de proveedores ---------------------------------------

    def _resolve_script_provider(self) -> ScriptProvider:
        if self._script_provider is not None:
            return self._script_provider
        if self._use_mock_script:
            return MockScriptProvider(catalog_path=self._catalog_path)
        return GeminiScriptProvider(settings=self._settings, catalog_path=self._catalog_path)

    def _resolve_tts_provider(self, storyboard: Storyboard | None) -> TTSProvider:
        if self._tts_provider is not None:
            return self._tts_provider
        if storyboard is not None and storyboard.voice.provider.value == "edge_tts":
            return EdgeTTSProvider()
        return KokoroTTSProvider(settings=self._settings)

    def _resolve_transcriber(self, workspace: Path) -> Transcriber:
        if self._transcriber is not None:
            return self._transcriber
        return FasterWhisperTranscriber(
            settings=self._settings,
            audio_root=workspace,
        )

    def _resolve_renderer(self, workspace: Path) -> Renderer:
        if self._renderer is not None:
            return self._renderer
        return RemotionRenderer(audio_base_dir=workspace)

    def _resolve_validator(self) -> CatalogValidator | None:
        if self._catalog_validator is not None:
            return self._catalog_validator
        try:
            return CatalogValidator.from_catalog_file(self._catalog_path)
        except OSError:
            # Sin catálogo no se puede validar; el pipeline tolera validator=None.
            return None


__all__ = [
    "ProviderFactory",
    "default_catalog_path",
]

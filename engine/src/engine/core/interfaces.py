"""Protocolos de dominio del motor (interfaces).

``engine/core/`` nunca importa proveedores concretos: define estos protocolos
(``typing.Protocol``) que ``engine/providers/`` implementa y que el composition
root (``api/`` o un futuro ``cli.py``) inyecta. Ver ``docs/architecture.md`` §3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from engine.core.models.storyboard import (
    CaptionWord,
    Scene,
    SceneAudio,
    Storyboard,
    VoiceConfig,
)


class ScriptProvider(Protocol):
    """Genera un ``Storyboard`` estructurado restringido a ``catalog.json``."""

    async def generate(self, *, topic: str) -> Storyboard:
        """Genera el guion y la composición visual a partir de un tema."""
        ...


class TTSProvider(Protocol):
    """Sintetiza la locución por escena en WAV 24 kHz y mide su duración real."""

    async def synthesize(
        self,
        *,
        scene: Scene,
        voice: VoiceConfig,
        output_dir: Path,
    ) -> SceneAudio:
        """Genera el WAV de la escena y devuelve sus metadatos (con ``contentHash``)."""
        ...


class Transcriber(Protocol):
    """Genera subtítulos palabra por palabra por escena en un subproceso aislado."""

    async def transcribe(self, *, audio: SceneAudio) -> list[CaptionWord]:
        """Devuelve los ``CaptionWord`` alineados temporalmente para una escena."""
        ...


class Renderer(Protocol):
    """Compone y codifica el video final MP4 1080×1920."""

    async def render(self, *, storyboard: Storyboard, output_path: Path) -> str:
        """Renderiza el storyboard completo y devuelve la ruta del MP4 generado."""
        ...


__all__ = ["Renderer", "ScriptProvider", "TTSProvider", "Transcriber"]

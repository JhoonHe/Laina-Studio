"""Proveedor TTS opcional en línea basado en ``edge-tts``.

.. warning::
   ``edge-tts`` usa un endpoint **no oficial** de Microsoft Edge (Read Aloud),
   con licencia LGPL-3.0 y riesgo de incumplimiento de ToS en uso comercial o
   monetizado. En Laina Studio queda restringido a **solo pruebas o uso
   personal** y **nunca** es el proveedor predeterminado (ver
   ``docs/architecture.md`` §9 y ``presets/voices.json`` ``alternatives``).

``EdgeTTSProvider`` implementa el protocolo ``TTSProvider``. Recibe el audio en
MP3 desde ``edge-tts``, lo decodifica y lo normaliza a WAV 24 kHz mono PCM
16-bit, mide la duración exacta del archivo resultante y reutiliza la caché
incremental por ``contentHash`` igual que el proveedor local.
"""

from __future__ import annotations

import asyncio
import inspect
import io
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from engine.core.models.storyboard import Scene, SceneAudio, VoiceConfig
from engine.providers.tts_kokoro import (
    SAMPLE_RATE,
    TTSError,
    attach_audio_to_scene,
    build_scene_audio,
    cache_filename,
    compute_content_hash,
    find_cached_audio,
    measure_wav,
    provider_value,
    write_wav_pcm16,
)


class EdgeTTSError(TTSError):
    """Error específico del proveedor opcional Edge TTS."""

    code = "TTS_EDGE_ERROR"


def speed_to_edge_rate(speed: float) -> str:
    """Convierte el multiplicador ``speed`` (0.5–2.0) al formato ``rate`` de Edge."""
    pct = int(round((float(speed) - 1.0) * 100.0))
    return f"{pct:+d}%"


AudioFetcher = Callable[[str, str, float], bytes | Awaitable[bytes]]


class EdgeTTSProvider:
    """Sintetiza locución con ``edge-tts`` (opcional, solo pruebas/uso personal)."""

    provider_id = "edge_tts"
    optional = True

    def __init__(self, *, audio_fetcher: AudioFetcher | None = None) -> None:
        self._audio_fetcher = audio_fetcher

    async def synthesize(
        self,
        *,
        scene: Scene,
        voice: VoiceConfig,
        output_dir: Path,
    ) -> SceneAudio:
        """Sintetiza la escena en WAV 24 kHz o reutiliza la caché por hash."""
        if provider_value(voice.provider) != self.provider_id:
            raise EdgeTTSError(
                "EdgeTTSProvider solo admite VoiceConfig.provider='edge_tts' "
                f"(recibido '{provider_value(voice.provider)}').",
                code="TTS_PROVIDER_MISMATCH",
            )

        output_dir = Path(output_dir)
        content_hash = compute_content_hash(scene=scene, voice=voice)

        cached = find_cached_audio(
            scene=scene, output_dir=output_dir, content_hash=content_hash
        )
        if cached is not None:
            attach_audio_to_scene(scene, cached)
            return cached

        raw_audio = await self._fetch_audio(
            text=scene.narration, voice_id=voice.voiceId, speed=voice.speed
        )
        if not raw_audio:
            raise EdgeTTSError(
                f"Edge TTS no devolvió audio para la escena '{scene.id}'.",
                code="TTS_API_ERROR",
            )

        samples = await asyncio.to_thread(self._decode_to_mono_24k, raw_audio)

        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / cache_filename(
            scene_id=scene.id, content_hash=content_hash
        )
        await asyncio.to_thread(write_wav_pcm16, target, samples, SAMPLE_RATE)
        measured_rate, duration = measure_wav(target)
        scene_audio = build_scene_audio(
            path=target,
            output_dir=output_dir,
            content_hash=content_hash,
            sample_rate=measured_rate,
            duration_sec=duration,
        )
        attach_audio_to_scene(scene, scene_audio)
        return scene_audio

    async def _fetch_audio(self, *, text: str, voice_id: str, speed: float) -> bytes:
        if self._audio_fetcher is not None:
            result = self._audio_fetcher(text, voice_id, speed)
            if inspect.isawaitable(result):
                result = await result
            return bytes(result)

        try:
            import edge_tts
        except ImportError as exc:
            raise EdgeTTSError(
                "Falta instalar edge-tts para usar el proveedor opcional. "
                "Ejecuta `uv sync` en engine/.",
                code="TTS_CONFIG_ERROR",
            ) from exc

        rate = speed_to_edge_rate(speed)
        chunks: list[bytes] = []
        try:
            communicate = edge_tts.Communicate(text, voice_id, rate=rate)
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    chunks.append(bytes(chunk["data"]))
        except Exception as exc:
            raise EdgeTTSError(
                "Edge TTS falló al sintetizar (servicio en línea no oficial, "
                f"solo pruebas/uso personal): {type(exc).__name__}: {exc}",
                code="TTS_API_ERROR",
            ) from exc
        return b"".join(chunks)

    @staticmethod
    def _decode_to_mono_24k(raw_audio: bytes) -> Any:
        """Decodifica MP3/WAV recibido y lo normaliza a mono Float32 24 kHz."""
        import numpy as np
        import soundfile as sf

        try:
            audio, sample_rate = sf.read(
                io.BytesIO(raw_audio), dtype="float32", always_2d=False
            )
        except Exception as exc:
            raise EdgeTTSError(
                "No se pudo decodificar el audio recibido de Edge TTS: "
                f"{type(exc).__name__}: {exc}",
                code="TTS_INVALID_AUDIO",
            ) from exc

        samples = np.asarray(audio, dtype=np.float32)
        if samples.ndim == 2:
            samples = samples.mean(axis=1)
        elif samples.ndim != 1:
            raise EdgeTTSError(
                f"Formato de audio inesperado de Edge TTS (dim={samples.ndim}).",
                code="TTS_INVALID_AUDIO",
            )
        if samples.size == 0:
            raise EdgeTTSError(
                "Edge TTS devolvió un audio vacío.",
                code="TTS_INVALID_AUDIO",
            )

        source_rate = int(sample_rate)
        if source_rate <= 0:
            raise EdgeTTSError(
                f"Frecuencia de muestreo inválida en el audio de Edge TTS: {source_rate}.",
                code="TTS_INVALID_AUDIO",
            )
        if source_rate != SAMPLE_RATE:
            target_length = max(1, int(round(samples.size * SAMPLE_RATE / source_rate)))
            old_axis = np.linspace(0.0, 1.0, num=samples.size, endpoint=False)
            new_axis = np.linspace(0.0, 1.0, num=target_length, endpoint=False)
            samples = np.interp(new_axis, old_axis, samples).astype(np.float32)
        return samples


__all__ = ["EdgeTTSError", "EdgeTTSProvider", "speed_to_edge_rate"]

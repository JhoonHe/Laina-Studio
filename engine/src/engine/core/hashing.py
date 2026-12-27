"""Utilidades de hash SHA-256 para caché incremental por escena.

El pipeline reutiliza artefactos por escena comparando hashes deterministas:

- **Audio:** hash de ``(narration, provider, voiceId, speed)``.
- **Subtítulos:** hash de ``(audio.contentHash, whisper_model)``.

Los hashes devueltos son el digest SHA-256 completo en hexadecimal minúscula
(64 caracteres), compatible con el patrón ``^[a-f0-9]{16,64}$`` de
``contracts/storyboard.schema.json`` (``SceneAudio.contentHash``).
"""

from __future__ import annotations

import hashlib
import json


def stable_hash(*parts: object, length: int | None = None) -> str:
    """Calcula un hash SHA-256 determinista de las ``parts`` dadas.

    Los argumentos se serializan a JSON canónico (claves ordenadas, separadores
    compactos y ASCII escapado) antes de aplicar SHA-256, de modo que el
    resultado es estable entre procesos y no depende del orden de inserción en
    diccionarios.
    """
    payload = json.dumps(
        parts,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=str,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return digest if length is None else digest[:length]


def hash_audio(
    *,
    narration: str,
    provider: str,
    voice_id: str,
    speed: float,
) -> str:
    """Hash de la locución, proveedor, voz y velocidad para caché de audio."""
    return stable_hash(narration, provider, voice_id, speed)


def hash_captions(
    *,
    audio_content_hash: str,
    whisper_model: str,
) -> str:
    """Hash de subtítulos derivado del hash de audio y del modelo de transcripción."""
    return stable_hash(audio_content_hash, whisper_model)


__all__ = ["hash_audio", "hash_captions", "stable_hash"]

"""Pruebas de las utilidades de hash SHA-256 para caché por escena."""

from __future__ import annotations

import re

from engine.core.hashing import hash_audio, hash_captions, stable_hash

SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def test_stable_hash_is_deterministic() -> None:
    assert stable_hash("a", "b", 3) == stable_hash("a", "b", 3)


def test_stable_hash_differs_by_input() -> None:
    assert stable_hash("a", "b", 3) != stable_hash("a", "b", 4)


def test_stable_hash_is_full_sha256_hex_lowercase() -> None:
    digest = stable_hash("x")
    assert SHA256_RE.match(digest)
    assert digest == digest.lower()


def test_stable_hash_prefix_length() -> None:
    assert len(stable_hash("x", length=16)) == 16
    assert SHA256_RE.match(stable_hash("x"))


def test_hash_audio_is_deterministic() -> None:
    args = {"narration": "Hola", "provider": "kokoro", "voice_id": "ef_dora", "speed": 1.0}
    assert hash_audio(**args) == hash_audio(**args)
    assert SHA256_RE.match(hash_audio(**args))


def test_hash_audio_depends_on_each_input() -> None:
    base = {"narration": "Hola", "provider": "kokoro", "voice_id": "ef_dora", "speed": 1.0}
    reference = hash_audio(**base)
    assert hash_audio(**{**base, "narration": "Adiós"}) != reference
    assert hash_audio(**{**base, "provider": "edge_tts"}) != reference
    assert hash_audio(**{**base, "voice_id": "em_alex"}) != reference
    assert hash_audio(**{**base, "speed": 1.1}) != reference


def test_hash_captions_is_deterministic_and_dependent() -> None:
    audio_hash = hash_audio(
        narration="Hola", provider="kokoro", voice_id="ef_dora", speed=1.0
    )
    first = hash_captions(audio_content_hash=audio_hash, whisper_model="large-v3-turbo")
    assert first == hash_captions(audio_content_hash=audio_hash, whisper_model="large-v3-turbo")
    assert SHA256_RE.match(first)
    # Depende del modelo de transcripción...
    assert hash_captions(audio_content_hash=audio_hash, whisper_model="small") != first
    # ...y del hash de audio de entrada.
    assert hash_captions(audio_content_hash="0" * 64, whisper_model="large-v3-turbo") != first

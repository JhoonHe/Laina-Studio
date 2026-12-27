"""Proveedor de guion determinista para pruebas offline de integración.

``MockScriptProvider`` implementa ``ScriptProvider`` sin realizar llamadas de
red: construye un ``Storyboard`` válido usando exclusivamente IDs, variantes,
ángulos y tokens presentes en ``render/src/remotion/catalog.json`` y lo valida
con ``CatalogValidator`` antes de devolverlo.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.core.catalog_validator import Catalog, CatalogValidator
from engine.core.hashing import stable_hash
from engine.core.models.storyboard import Storyboard

_MOCK_SCENE_COUNT = 4
_MOCK_SCENE_DURATION_SEC = 10.0
_MOCK_TARGET_DURATION_SEC = _MOCK_SCENE_COUNT * _MOCK_SCENE_DURATION_SEC


def _default_catalog_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "render"
        / "src"
        / "remotion"
        / "catalog.json"
    )


def _truncate(text: str, max_length: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_length:
        return cleaned
    return cleaned[: max(0, max_length - 1)].rstrip() + "…"


class MockScriptProvider:
    """Genera un storyboard válido y determinista para un tema dado."""

    def __init__(
        self,
        *,
        catalog_path: str | Path | None = None,
        style_pack: str | None = None,
    ) -> None:
        self._catalog_path = (
            Path(catalog_path) if catalog_path is not None else _default_catalog_path()
        )
        data = json.loads(self._catalog_path.read_text(encoding="utf-8"))
        self._catalog = Catalog(data)
        self._validator = CatalogValidator(self._catalog)
        self._style_pack = style_pack

    async def generate(self, *, topic: str) -> Storyboard:
        """Devuelve un ``Storyboard`` válido contra el esquema y el catálogo."""
        topic_clean = topic.strip()
        style_pack = self._resolve_style_pack()
        tokens = self._color_tokens(style_pack)
        template_id, template_def = self._resolve_template()
        card_id = self._resolve_card_id(template_def)
        character_id = self._resolve_character_id(template_def)
        prop_slots = self._resolve_prop_slots(template_def)

        scenes = [
            self._build_scene(
                index=index,
                topic=topic_clean,
                style_pack=style_pack,
                tokens=tokens,
                template_id=template_id,
                character_id=character_id,
                card_id=card_id,
                prop_slots=prop_slots,
            )
            for index in range(_MOCK_SCENE_COUNT)
        ]

        digest = stable_hash(topic_clean, length=12)
        storyboard = Storyboard.model_validate(
            {
                "schema_version": "1.0.0",
                "id": f"mock-{digest}",
                "topic": topic_clean,
                "title": _truncate(topic_clean, 140),
                "language": "es",
                "fps": 30,
                "resolution": {"width": 1080, "height": 1920},
                "stylePack": style_pack,
                "voice": {"provider": "kokoro", "voiceId": "em_santa", "speed": 1.0},
                "targetDurationSec": _MOCK_TARGET_DURATION_SEC,
                "scenes": scenes,
            }
        )
        self._validator.validate_storyboard(storyboard)
        return storyboard

    # -- Resolución de catálogo ----------------------------------------

    def _resolve_style_pack(self) -> str:
        style_packs = self._catalog.style_packs
        if self._style_pack is not None:
            return self._style_pack
        if "editorial" in style_packs:
            return "editorial"
        if not style_packs:
            return "editorial"
        return sorted(style_packs)[0]

    def _color_tokens(self, style_pack: str) -> list[str]:
        pack = self._catalog.style_packs.get(style_pack, {})
        tokens = list(pack.get("colorTokens", [])) or self._catalog.color_tokens
        return tokens or ["primary"]

    def _resolve_template(self) -> tuple[str, dict[str, Any]]:
        templates = self._catalog.templates
        if not templates:
            raise ValueError("catalog.json no define plantillas")
        template_id = sorted(templates)[0]
        return template_id, dict(templates[template_id])

    def _resolve_card_id(self, template_def: dict[str, Any]) -> str | None:
        slot = template_def.get("slots", {}).get("card")
        if not slot:
            return None
        accepts = slot.get("accepts") or []
        candidates = [card_id for card_id in accepts if card_id in self._catalog.cards]
        if not candidates:
            candidates = sorted(self._catalog.cards)
        return candidates[0] if candidates else None

    def _resolve_character_id(self, template_def: dict[str, Any]) -> str | None:
        slot = template_def.get("slots", {}).get("character")
        if not slot:
            return None
        accepts = slot.get("accepts") or []
        candidates = [
            char_id for char_id in accepts if char_id in self._catalog.characters
        ]
        if not candidates:
            candidates = sorted(self._catalog.characters)
        return candidates[0] if candidates else None

    def _resolve_prop_slots(
        self, template_def: dict[str, Any]
    ) -> list[tuple[str, list[str]]]:
        resolved: list[tuple[str, list[str]]] = []
        for slot_name, slot_def in template_def.get("slots", {}).items():
            if slot_name in {"character", "card", "captions"}:
                continue
            accepts = slot_def.get("accepts") or []
            candidates = [pid for pid in accepts if pid in self._catalog.props]
            if candidates:
                resolved.append((slot_name, candidates))
        return resolved

    # -- Construcción de escenas ---------------------------------------

    def _build_scene(
        self,
        *,
        index: int,
        topic: str,
        style_pack: str,
        tokens: list[str],
        template_id: str,
        character_id: str | None,
        card_id: str | None,
        prop_slots: list[tuple[str, list[str]]],
    ) -> dict[str, Any]:
        composition = self._build_composition(
            index=index,
            topic=topic,
            style_pack=style_pack,
            tokens=tokens,
            template_id=template_id,
            character_id=character_id,
            card_id=card_id,
            prop_slots=prop_slots,
        )
        short_topic = _truncate(topic, 90)
        narrations = [
            f"¿Alguna vez te has preguntado sobre {short_topic}? Hoy lo explicamos de forma clara y directa.",
            f"La clave de {short_topic} está en entender primero la idea principal y cómo se aplica.",
            f"Con un ejemplo sencillo verás que {short_topic} resulta más útil de lo que parece.",
            f"Ahora ya conoces lo esencial sobre {short_topic}. Ponlo en práctica y compártelo.",
        ]
        on_screen = [
            _truncate(topic, 200),
            "La idea clave",
            "Un ejemplo sencillo",
            "Ponlo en práctica",
        ]
        return {
            "id": f"scene-{index + 1:02d}",
            "order": index,
            "narration": narrations[index % len(narrations)],
            "onScreenText": on_screen[index % len(on_screen)],
            "durationSec": _MOCK_SCENE_DURATION_SEC,
            "composition": composition,
        }

    def _build_composition(
        self,
        *,
        index: int,
        topic: str,
        style_pack: str,
        tokens: list[str],
        template_id: str,
        character_id: str | None,
        card_id: str | None,
        prop_slots: list[tuple[str, list[str]]],
    ) -> dict[str, Any]:
        character_fields: dict[str, Any] = {
            "character": None,
            "angle": None,
            "expression": None,
            "pose": None,
            "characterVariant": None,
            "characterColorToken": None,
        }
        if character_id is not None:
            char_def = self._catalog.characters.get(character_id, {})
            angles = list(char_def.get("angles") or self._catalog.angles)
            expressions = list(
                char_def.get("expressions") or self._catalog.expressions
            )
            poses = list(char_def.get("poses") or self._catalog.poses)
            variants = list(char_def.get("variants") or [])
            character_fields = {
                "character": character_id,
                "angle": angles[index % len(angles)] if angles else None,
                "expression": (
                    expressions[index % len(expressions)] if expressions else None
                ),
                "pose": poses[index % len(poses)] if poses else None,
                "characterVariant": (
                    variants[index % len(variants)] if variants else None
                ),
                "characterColorToken": (
                    tokens[index % len(tokens)] if tokens else None
                ),
            }

        props: list[dict[str, Any]] = []
        for slot_offset, (slot_name, candidates) in enumerate(prop_slots):
            prop_id = candidates[(index + slot_offset) % len(candidates)]
            prop_def = self._catalog.props.get(prop_id, {})
            prop_angles = list(prop_def.get("angles") or self._catalog.angles)
            prop_variants = list(prop_def.get("variants") or [])
            if not prop_variants or not prop_angles:
                continue
            props.append(
                {
                    "id": prop_id,
                    "variant": prop_variants[(index + slot_offset) % len(prop_variants)],
                    "angle": prop_angles[(index + slot_offset) % len(prop_angles)],
                    "color": tokens[(index + slot_offset) % len(tokens)],
                    "slot": slot_name,
                }
            )

        card: dict[str, Any] | None = None
        if card_id is not None:
            card_def = self._catalog.cards.get(card_id, {})
            card_variants = list(card_def.get("variants") or [])
            if card_variants:
                card = {
                    "id": card_id,
                    "variant": card_variants[index % len(card_variants)],
                    "color": tokens[index % len(tokens)],
                    "headline": _truncate(f"Idea clave: {topic}", 120),
                    "body": _truncate(
                        f"Resumen práctico sobre {topic}", 240
                    ),
                    "badge": "EN 40 SEGUNDOS",
                }

        return {
            "stylePack": style_pack,
            "template": template_id,
            **character_fields,
            "props": props,
            "card": card,
        }


__all__ = ["MockScriptProvider"]

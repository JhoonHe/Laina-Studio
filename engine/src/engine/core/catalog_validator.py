"""Validación de un ``Storyboard`` contra ``render/src/remotion/catalog.json``.

``CatalogValidator`` garantiza que toda referencia a Style Packs, plantillas,
personajes, ángulos, expresiones, poses, variantes, props, tarjetas y tokens de
color exista en el catálogo y que ningún color sea un literal ``#hex``. Lanza
``CatalogValidationError`` con la lista completa de problemas encontrados.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from engine.core.errors import CatalogValidationError
from engine.core.models.storyboard import Scene, Storyboard


class Catalog:
    """Snapshot de solo lectura del contenido de ``catalog.json``."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        self._data = dict(data)

    @classmethod
    def load(cls, path: str | Path) -> "Catalog":
        with open(path, "r", encoding="utf-8") as fh:
            return cls(json.load(fh))

    @property
    def schema_version(self) -> str:
        return str(self._data.get("schema_version", ""))

    @property
    def style_packs(self) -> dict[str, Any]:
        return self._data.get("stylePacks", {})

    @property
    def color_tokens(self) -> list[str]:
        return list(self._data.get("colorTokens", []))

    @property
    def angles(self) -> list[str]:
        return list(self._data.get("angles", []))

    @property
    def expressions(self) -> list[str]:
        return list(self._data.get("expressions", []))

    @property
    def poses(self) -> list[str]:
        return list(self._data.get("poses", []))

    @property
    def templates(self) -> dict[str, Any]:
        return self._data.get("templates", {})

    @property
    def characters(self) -> dict[str, Any]:
        return self._data.get("characters", {})

    @property
    def props(self) -> dict[str, Any]:
        return self._data.get("props", {})

    @property
    def cards(self) -> dict[str, Any]:
        return self._data.get("cards", {})


class CatalogValidator:
    """Valida un storyboard completo o una escena individual contra el catálogo."""

    def __init__(self, catalog: Catalog | Mapping[str, Any]) -> None:
        self._catalog = catalog if isinstance(catalog, Catalog) else Catalog(catalog)

    @classmethod
    def from_catalog_file(cls, path: str | Path) -> "CatalogValidator":
        return cls(Catalog.load(path))

    # -- API pública ----------------------------------------------------

    def validate_storyboard(self, storyboard: Storyboard) -> None:
        """Valida todas las escenas y el Style Pack global del storyboard."""
        issues: list[str] = []
        self._validate_style_pack(storyboard.stylePack.value, "storyboard.stylePack", issues)
        for index, scene in enumerate(storyboard.scenes):
            self._collect_scene_issues(scene, f"scenes[{index}]", issues)
        if issues:
            raise CatalogValidationError(issues)

    def validate_scene(self, scene: Scene) -> None:
        """Valida una escena individual contra el catálogo."""
        issues: list[str] = []
        self._collect_scene_issues(scene, "scene", issues)
        if issues:
            raise CatalogValidationError(issues)

    def is_valid_storyboard(self, storyboard: Storyboard) -> bool:
        try:
            self.validate_storyboard(storyboard)
        except CatalogValidationError:
            return False
        return True

    def is_valid_scene(self, scene: Scene) -> bool:
        try:
            self.validate_scene(scene)
        except CatalogValidationError:
            return False
        return True

    # -- Validación por escena ------------------------------------------

    def _collect_scene_issues(self, scene: Scene, prefix: str, issues: list[str]) -> None:
        composition = scene.composition
        c = f"{prefix}.composition"

        self._validate_style_pack(composition.stylePack.value, f"{c}.stylePack", issues)
        self._validate_template(composition.template, c, issues)
        self._validate_character(composition, c, issues)
        self._validate_props(composition, c, issues)
        self._validate_card(composition, c, issues)

    def _validate_style_pack(self, value: str, context: str, issues: list[str]) -> None:
        if value not in self._catalog.style_packs:
            issues.append(f"{context}: Style Pack inexistente '{value}'")

    def _validate_template(self, template_id: str, context: str, issues: list[str]) -> None:
        if template_id not in self._catalog.templates:
            issues.append(f"{context}.template: plantilla inexistente '{template_id}'")

    def _validate_character(self, composition: Any, c: str, issues: list[str]) -> None:
        char_id = composition.character
        if char_id is None:
            self._validate_angle(composition.angle, None, f"{c}.angle", issues)
            self._validate_member(composition.expression, self._catalog.expressions, f"{c}.expression", "expresión", issues)
            self._validate_member(composition.pose, self._catalog.poses, f"{c}.pose", "pose", issues)
            return

        char = self._catalog.characters.get(char_id)
        if char is None:
            issues.append(f"{c}.character: personaje inexistente '{char_id}'")
            return

        self._validate_angle(composition.angle, char.get("angles"), f"{c}.angle", issues)
        self._validate_member(composition.expression, char.get("expressions", self._catalog.expressions), f"{c}.expression", "expresión", issues)
        self._validate_member(composition.pose, char.get("poses", self._catalog.poses), f"{c}.pose", "pose", issues)
        self._validate_member(composition.characterVariant, char.get("variants", []), f"{c}.characterVariant", "variante", issues)
        if composition.characterColorToken is not None:
            allowed = self._allowed_color_tokens(composition.stylePack.value)
            self._validate_color(composition.characterColorToken.root, allowed, f"{c}.characterColorToken", issues)

    def _validate_props(self, composition: Any, c: str, issues: list[str]) -> None:
        allowed = self._allowed_color_tokens(composition.stylePack.value)
        for index, prop in enumerate(composition.props):
            p = f"{c}.props[{index}]"
            prop_def = self._catalog.props.get(prop.id)
            if prop_def is None:
                issues.append(f"{p}.id: prop inexistente '{prop.id}'")
            else:
                self._validate_member(prop.variant, prop_def.get("variants", []), f"{p}.variant", "variante", issues)
                self._validate_angle(prop.angle, prop_def.get("angles"), f"{p}.angle", issues)
            self._validate_color(prop.color.root, allowed, f"{p}.color", issues)
            self._validate_prop_slot(composition.template, prop.id, prop.slot, p, issues)

    def _validate_card(self, composition: Any, c: str, issues: list[str]) -> None:
        card = composition.card
        if card is None:
            return
        card_def = self._catalog.cards.get(card.id)
        if card_def is None:
            issues.append(f"{c}.card.id: tarjeta inexistente '{card.id}'")
        else:
            self._validate_member(card.variant, card_def.get("variants", []), f"{c}.card.variant", "variante", issues)
        allowed = self._allowed_color_tokens(composition.stylePack.value)
        self._validate_color(card.color.root, allowed, f"{c}.card.color", issues)

    def _validate_prop_slot(
        self,
        template_id: str,
        prop_id: str,
        slot: str,
        context: str,
        issues: list[str],
    ) -> None:
        template = self._catalog.templates.get(template_id)
        if template is None:
            return  # la plantilla ya se reportó como inexistente
        slots = template.get("slots", {})
        if slot not in slots:
            issues.append(f"{context}.slot: slot inexistente '{slot}' en la plantilla '{template_id}'")
            return
        accepts = slots[slot].get("accepts")
        if accepts is not None and prop_id not in accepts:
            issues.append(
                f"{context}.id: el prop '{prop_id}' no está permitido en el slot '{slot}' "
                f"de la plantilla '{template_id}'"
            )

    # -- Helpers ---------------------------------------------------------

    def _validate_angle(
        self,
        angle: Any,
        entity_angles: Iterable[str] | None,
        context: str,
        issues: list[str],
    ) -> None:
        if angle is None:
            return
        value = angle.value
        if value not in self._catalog.angles:
            issues.append(f"{context}: ángulo inexistente '{value}'")
            return
        if entity_angles is not None and value not in set(entity_angles):
            issues.append(f"{context}: ángulo '{value}' no soportado por el asset")

    def _validate_member(
        self,
        value: Any,
        allowed: Iterable[str],
        context: str,
        kind: str,
        issues: list[str],
    ) -> None:
        if value is None:
            return
        if value not in set(allowed):
            issues.append(f"{context}: {kind} inexistente '{value}'")

    def _allowed_color_tokens(self, style_pack_id: str) -> set[str]:
        allowed = set(self._catalog.color_tokens)
        style_pack = self._catalog.style_packs.get(style_pack_id)
        if style_pack:
            allowed.update(style_pack.get("colorTokens", []))
        return allowed

    def _validate_color(
        self,
        token: str | None,
        allowed: set[str],
        context: str,
        issues: list[str],
    ) -> None:
        if token is None:
            return
        if token.startswith("#"):
            issues.append(
                f"{context}: color literal hexadecimal no permitido ('{token}'); "
                "usa un token del Style Pack activo"
            )
            return
        if token not in allowed:
            issues.append(f"{context}: token de color inexistente '{token}'")


__all__ = ["Catalog", "CatalogValidator"]

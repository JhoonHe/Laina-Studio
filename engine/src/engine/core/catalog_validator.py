"""Validación de un ``Storyboard`` contra ``render/src/remotion/catalog.json``.

``CatalogValidator`` garantiza que toda referencia a Style Packs, plantillas,
personajes, ángulos, expresiones, poses, variantes, props, tarjetas y tokens de
color exista en el catálogo y que ningún color sea un literal ``#hex``. Lanza
``CatalogValidationError`` con la lista completa de problemas encontrados.

Además, este módulo valida los paquetes locales ``style.json`` de
``<LAINA_DATA_DIR>/style-packs/<id>/style.json`` y fusiona los paquetes válidos
con el catálogo base para permitir Style Packs importables en caliente.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.core.errors import CatalogValidationError
from engine.core.models.storyboard import Scene, Storyboard

STYLE_PACK_SCHEMA_VERSION = "1.0.0"
USER_STYLE_PACKS_DIRNAME = "style-packs"
STYLE_PACK_FILENAME = "style.json"
MAX_STYLE_JSON_BYTES = 512 * 1024

REQUIRED_COLOR_TOKENS: tuple[str, ...] = (
    "background",
    "surface",
    "ink",
    "primary",
    "accent",
    "highlight",
    "muted",
)

_STYLE_PACK_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_ASSET_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_COLOR_VALUE_RE = re.compile(
    r"^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|(?:rgb|rgba|hsl|hsla)\([0-9.,%/\s-]+\)"
    r"|[a-zA-Z]{3,24})$"
)
_EXTERNAL_REFERENCE_RE = re.compile(
    r"(?:url\s*\(|https?:|@import|data:|javascript:|file:)",
    re.IGNORECASE,
)
_UNSAFE_FONT_RE = re.compile(r"[;{}<>]|\.\.|[\\/]")

# Carpeta de Style Packs de usuario asociada al catálogo base cargado. Permite
# que la ruta existente ``Catalog.load(catalog_path)`` use el catálogo combinado
# sin cambiar la firma de los consumidores ya existentes.
_REGISTERED_USER_STYLE_PACKS_DIRS: dict[str, Path] = {}


@dataclass(frozen=True)
class CatalogIssue:
    """Error o advertencia estructurada del catálogo visual."""

    path: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}


@dataclass
class StylePackValidation:
    """Resultado de validar un documento ``style.json``."""

    document: dict[str, Any] | None
    errors: list[CatalogIssue] = field(default_factory=list)
    warnings: list[CatalogIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and self.document is not None


@dataclass
class CombinedCatalogResult:
    """Catálogo base fusionado con los Style Packs locales válidos."""

    data: dict[str, Any]
    errors: list[CatalogIssue] = field(default_factory=list)
    warnings: list[CatalogIssue] = field(default_factory=list)
    loaded_style_packs: list[str] = field(default_factory=list)


class Catalog:
    """Snapshot de solo lectura del contenido de ``catalog.json``."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        self._data = dict(data)

    @classmethod
    def load(
        cls,
        path: str | Path,
        *,
        user_style_packs_dir: str | Path | None = None,
    ) -> "Catalog":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        resolved_user_dir: Path | None
        if user_style_packs_dir is not None:
            resolved_user_dir = Path(user_style_packs_dir)
        else:
            key = str(Path(path).resolve())
            resolved_user_dir = _REGISTERED_USER_STYLE_PACKS_DIRS.get(key)
        if resolved_user_dir is not None and isinstance(data, Mapping):
            data = build_combined_catalog(data, resolved_user_dir).data
        return cls(data)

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
    def from_catalog_file(
        cls,
        path: str | Path,
        *,
        user_style_packs_dir: str | Path | None = None,
    ) -> "CatalogValidator":
        return cls(Catalog.load(path, user_style_packs_dir=user_style_packs_dir))

    # -- API pública ----------------------------------------------------

    def validate_storyboard(self, storyboard: Storyboard) -> None:
        """Valida todas las escenas y el Style Pack global del storyboard."""
        issues: list[str] = []
        self._validate_style_pack(
            _style_pack_value(storyboard.stylePack),
            "storyboard.stylePack",
            issues,
        )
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

        self._validate_style_pack(
            _style_pack_value(composition.stylePack),
            f"{c}.stylePack",
            issues,
        )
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
            allowed = self._allowed_color_tokens(_style_pack_value(composition.stylePack))
            self._validate_color(composition.characterColorToken.root, allowed, f"{c}.characterColorToken", issues)

    def _validate_props(self, composition: Any, c: str, issues: list[str]) -> None:
        allowed = self._allowed_color_tokens(_style_pack_value(composition.stylePack))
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
        allowed = self._allowed_color_tokens(_style_pack_value(composition.stylePack))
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
            colors = style_pack.get("colors")
            if isinstance(colors, Mapping):
                allowed.update(str(name) for name in colors.keys())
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


def _style_pack_value(value: Any) -> str:
    """Extrae el identificador de un ``StylePackId`` (RootModel o str)."""
    if hasattr(value, "root") and isinstance(value.root, str):
        return value.root
    if hasattr(value, "value"):
        candidate = value.value
        if isinstance(candidate, str):
            return candidate
    return str(value)


def _issue(issues: list[CatalogIssue], source: str, field_name: str, message: str) -> None:
    prefix = f"{field_name}: " if field_name else ""
    issues.append(CatalogIssue(path=source, message=f"{prefix}{message}"))


def _has_external_reference(value: str) -> bool:
    return bool(_EXTERNAL_REFERENCE_RE.search(value))


def _has_path_traversal(value: str) -> bool:
    return ".." in value or value.startswith(("/", "\\")) or bool(re.match(r"^[A-Za-z]:", value))


def _validate_asset_list(
    raw: Any,
    field_name: str,
    *,
    source: str,
    warnings: list[CatalogIssue],
    errors: list[CatalogIssue],
) -> list[str] | None:
    if not isinstance(raw, list):
        _issue(errors, source, field_name, "debe ser una lista de identificadores.")
        return None
    result: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        item_field = f"{field_name}[{index}]"
        if not isinstance(item, str) or not _ASSET_ID_RE.match(item) or len(item) > 64:
            _issue(
                errors,
                source,
                item_field,
                "identificador inválido; no se permiten rutas, path traversal ni URLs.",
            )
            continue
        if item in seen:
            _issue(errors, source, item_field, f"identificador duplicado '{item}'.")
            continue
        seen.add(item)
        result.append(item)
    return result


def validate_style_pack_document(
    document: Any,
    *,
    base_catalog: Catalog | Mapping[str, Any] | None = None,
    source: str = STYLE_PACK_FILENAME,
    expected_id: str | None = None,
) -> StylePackValidation:
    """Valida estrictamente un documento ``style.json``.

    Comprueba esquema, metadatos, tokens obligatorios, tipografías locales y
    el mapa de assets/variantes compatible con el catálogo base. Rechaza path
    traversal, URLs y cualquier recurso externo.
    """
    errors: list[CatalogIssue] = []
    warnings: list[CatalogIssue] = []
    catalog = (
        base_catalog
        if isinstance(base_catalog, Catalog)
        else Catalog(base_catalog)
        if isinstance(base_catalog, Mapping)
        else None
    )

    if not isinstance(document, Mapping):
        _issue(errors, source, "", "style.json debe ser un objeto JSON.")
        return StylePackValidation(None, errors, warnings)

    allowed_top = {
        "schema_version",
        "id",
        "label",
        "description",
        "colors",
        # Alias de compatibilidad para paquetes que agrupan la paleta bajo
        # `tokens`; el contrato canónico documentado es `colors`.
        "tokens",
        "typography",
        "assets",
    }
    for key in document:
        if key not in allowed_top:
            _issue(errors, source, str(key), "propiedad no permitida en style.json.")

    if document.get("schema_version") != STYLE_PACK_SCHEMA_VERSION:
        _issue(
            errors,
            source,
            "schema_version",
            f"debe ser exactamente '{STYLE_PACK_SCHEMA_VERSION}'.",
        )

    pack_id = document.get("id")
    normalized_id: str | None = None
    if not isinstance(pack_id, str) or not _STYLE_PACK_ID_RE.match(pack_id) or len(pack_id) > 64:
        _issue(
            errors,
            source,
            "id",
            "identificador inválido; usa minúsculas, números, '_' o '-' (sin rutas ni '..').",
        )
    else:
        normalized_id = pack_id
        if _has_path_traversal(pack_id):
            _issue(errors, source, "id", "path traversal no permitido.")
        if expected_id is not None and pack_id != expected_id:
            _issue(
                errors,
                source,
                "id",
                f"no coincide con la carpeta del paquete ('{expected_id}').",
            )
        if catalog is not None and pack_id in catalog.style_packs:
            _issue(
                errors,
                source,
                "id",
                f"'{pack_id}' está reservado por un Style Pack integrado o existente.",
            )

    normalized_label: str | None = None
    label = document.get("label")
    if not isinstance(label, str) or not label.strip() or len(label.strip()) > 100:
        _issue(errors, source, "label", "texto obligatorio de 1 a 100 caracteres.")
    else:
        normalized_label = label.strip()
        if _has_external_reference(normalized_label):
            _issue(errors, source, "label", "no se permiten URLs ni referencias externas.")

    normalized_description: str | None = None
    description = document.get("description")
    if (
        not isinstance(description, str)
        or not description.strip()
        or len(description.strip()) > 500
    ):
        _issue(errors, source, "description", "texto obligatorio de 1 a 500 caracteres.")
    else:
        normalized_description = description.strip()
        if _has_external_reference(normalized_description):
            _issue(
                errors,
                source,
                "description",
                "no se permiten URLs ni referencias externas.",
            )

    raw_colors: Any = document.get("colors")
    if raw_colors is None and "tokens" in document:
        tokens_value = document.get("tokens")
        if isinstance(tokens_value, Mapping):
            if isinstance(tokens_value.get("colors"), Mapping):
                raw_colors = tokens_value.get("colors")
            elif all(token in tokens_value for token in REQUIRED_COLOR_TOKENS):
                raw_colors = tokens_value

    normalized_colors: dict[str, str] = {}
    if not isinstance(raw_colors, Mapping):
        _issue(
            errors,
            source,
            "colors",
            "objeto obligatorio con los tokens "
            + ", ".join(REQUIRED_COLOR_TOKENS)
            + ".",
        )
    else:
        for token in REQUIRED_COLOR_TOKENS:
            if token not in raw_colors:
                _issue(
                    errors,
                    source,
                    f"colors.{token}",
                    f"token de color obligatorio faltante ('{token}').",
                )
                continue
            value = raw_colors[token]
            if not isinstance(value, str) or not _COLOR_VALUE_RE.match(value.strip()):
                _issue(
                    errors,
                    source,
                    f"colors.{token}",
                    "color CSS inválido; usa hex, rgb/hsl o nombre de color local (sin url() ni recursos externos).",
                )
                continue
            normalized_colors[token] = value.strip()
        for token in raw_colors:
            if token not in REQUIRED_COLOR_TOKENS:
                _issue(
                    errors,
                    source,
                    f"colors.{str(token)}",
                    "token de color no permitido; la paleta debe tener exactamente los 7 tokens compartidos.",
                )

    normalized_typography: dict[str, str] | None = None
    if "typography" in document:
        typography = document.get("typography")
        if not isinstance(typography, Mapping):
            _issue(errors, source, "typography", "debe ser un objeto de fuentes locales.")
        else:
            normalized_typography = {}
            allowed_typography = {"headingFamily", "bodyFamily", "captionFamily"}
            for key in typography:
                if key not in allowed_typography:
                    _issue(
                        errors,
                        source,
                        f"typography.{str(key)}",
                        "propiedad de tipografía no permitida.",
                    )
            for key in ("headingFamily", "bodyFamily", "captionFamily"):
                if key not in typography:
                    continue
                value = typography.get(key)
                if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
                    _issue(
                        errors,
                        source,
                        f"typography.{key}",
                        "familia tipográfica inválida (1 a 120 caracteres).",
                    )
                    continue
                cleaned = value.strip()
                if _has_external_reference(cleaned) or _UNSAFE_FONT_RE.search(cleaned):
                    _issue(
                        errors,
                        source,
                        f"typography.{key}",
                        "fuentes locales únicamente; sin URLs, @import ni path traversal.",
                    )
                    continue
                normalized_typography[key] = cleaned

    normalized_assets: dict[str, Any] | None = None
    if "assets" in document:
        assets = document.get("assets")
        if not isinstance(assets, Mapping):
            _issue(errors, source, "assets", "debe ser un objeto de assets compatibles.")
        else:
            normalized_assets = {}
            allowed_assets = {"templates", "characters", "props", "cards", "variants"}
            for key in assets:
                if key not in allowed_assets:
                    _issue(
                        errors,
                        source,
                        f"assets.{str(key)}",
                        "propiedad de assets no permitida.",
                    )
            for section in ("templates", "characters", "props", "cards"):
                if section not in assets:
                    continue
                values = _validate_asset_list(
                    assets.get(section),
                    f"assets.{section}",
                    source=source,
                    warnings=warnings,
                    errors=errors,
                )
                if values is None:
                    continue
                normalized_assets[section] = values
                if catalog is not None:
                    known = getattr(catalog, section)
                    for value in values:
                        if value not in known:
                            warnings.append(
                                CatalogIssue(
                                    path=source,
                                    message=(
                                        f"assets.{section}: '{value}' no existe en el catálogo base; "
                                        "se ignorará hasta que el asset esté disponible."
                                    ),
                                )
                            )
            if "variants" in assets:
                variants = assets.get("variants")
                if not isinstance(variants, Mapping):
                    _issue(
                        errors,
                        source,
                        "assets.variants",
                        "debe ser un objeto {assetId: [variantes]}.",
                    )
                else:
                    normalized_variants: dict[str, list[str]] = {}
                    for asset_id, raw_variants in variants.items():
                        asset_field = f"assets.variants.{str(asset_id)}"
                        if (
                            not isinstance(asset_id, str)
                            or not _ASSET_ID_RE.match(asset_id)
                            or len(asset_id) > 64
                        ):
                            _issue(
                                errors,
                                source,
                                asset_field,
                                "identificador de asset inválido; sin rutas ni path traversal.",
                            )
                            continue
                        values = _validate_asset_list(
                            raw_variants,
                            asset_field,
                            source=source,
                            warnings=warnings,
                            errors=errors,
                        )
                        if values is None:
                            continue
                        normalized_variants[asset_id] = values
                        if catalog is not None:
                            entity = (
                                catalog.characters.get(asset_id)
                                or catalog.props.get(asset_id)
                                or catalog.cards.get(asset_id)
                            )
                            if entity is None:
                                warnings.append(
                                    CatalogIssue(
                                        path=source,
                                        message=(
                                            f"assets.variants: '{asset_id}' no existe en el catálogo base."
                                        ),
                                    )
                                )
                            else:
                                known_variants = set(entity.get("variants", []))
                                for variant in values:
                                    if variant not in known_variants:
                                        warnings.append(
                                            CatalogIssue(
                                                path=source,
                                                message=(
                                                    f"assets.variants.{asset_id}: la variante '{variant}' "
                                                    "no existe en el catálogo base."
                                                ),
                                            )
                                        )
                    normalized_assets["variants"] = normalized_variants

    if errors:
        return StylePackValidation(None, errors, warnings)

    normalized: dict[str, Any] = {
        "schema_version": STYLE_PACK_SCHEMA_VERSION,
        "id": normalized_id,
        "label": normalized_label,
        "description": normalized_description,
        "colors": normalized_colors,
    }
    if normalized_typography is not None:
        normalized["typography"] = normalized_typography
    if normalized_assets is not None:
        normalized["assets"] = normalized_assets
    return StylePackValidation(normalized, errors, warnings)


def build_style_pack_catalog_entry(
    document: Mapping[str, Any],
    *,
    base_catalog: Catalog | None = None,
) -> dict[str, Any]:
    """Construye la entrada de ``catalog.json`` para un ``style.json`` validado."""
    pack_id = str(document["id"])
    angles = list(base_catalog.angles) if base_catalog is not None else []
    if not angles:
        angles = ["front", "side", "3/4"]
    entry: dict[str, Any] = {
        "label": str(document["label"]),
        "description": str(document["description"]),
        "file": f"{USER_STYLE_PACKS_DIRNAME}/{pack_id}/{STYLE_PACK_FILENAME}",
        "source": "user",
        "colorTokens": list(REQUIRED_COLOR_TOKENS),
        "angles": angles,
        "colors": dict(document["colors"]),
    }
    if isinstance(document.get("typography"), Mapping):
        entry["typography"] = dict(document["typography"])
    if isinstance(document.get("assets"), Mapping):
        entry["assets"] = copy.deepcopy(dict(document["assets"]))
    return entry


def build_combined_catalog(
    base_data: Mapping[str, Any],
    user_style_packs_dir: str | Path | None,
) -> CombinedCatalogResult:
    """Fusiona el catálogo base con los ``style.json`` válidos del usuario."""
    data = copy.deepcopy(dict(base_data))
    style_packs = data.get("stylePacks")
    if not isinstance(style_packs, dict):
        style_packs = {}
        data["stylePacks"] = style_packs

    base_catalog = Catalog(data)
    errors: list[CatalogIssue] = []
    warnings: list[CatalogIssue] = []
    loaded: list[str] = []

    if user_style_packs_dir is None:
        return CombinedCatalogResult(data, errors, warnings, loaded)

    user_dir = Path(user_style_packs_dir)
    if not user_dir.exists():
        return CombinedCatalogResult(data, errors, warnings, loaded)
    if not user_dir.is_dir():
        errors.append(
            CatalogIssue(
                path=USER_STYLE_PACKS_DIRNAME,
                message="La ruta de Style Packs locales no es un directorio.",
            )
        )
        return CombinedCatalogResult(data, errors, warnings, loaded)

    try:
        resolved_user_dir = user_dir.resolve()
    except OSError as exc:
        errors.append(
            CatalogIssue(
                path=USER_STYLE_PACKS_DIRNAME,
                message=f"No se pudo resolver la carpeta de Style Packs: {exc}",
            )
        )
        return CombinedCatalogResult(data, errors, warnings, loaded)

    try:
        entries = sorted(user_dir.iterdir(), key=lambda item: item.name.lower())
    except OSError as exc:
        errors.append(
            CatalogIssue(
                path=USER_STYLE_PACKS_DIRNAME,
                message=f"No se pudo leer la carpeta de Style Packs: {exc}",
            )
        )
        return CombinedCatalogResult(data, errors, warnings, loaded)

    for entry_path in entries:
        if entry_path.name.startswith("."):
            continue
        rel_label = f"{USER_STYLE_PACKS_DIRNAME}/{entry_path.name}/{STYLE_PACK_FILENAME}"
        if not entry_path.is_dir():
            warnings.append(
                CatalogIssue(
                    path=rel_label,
                    message="Entrada ignorada: la carpeta de un Style Pack debe ser un directorio con style.json.",
                )
            )
            continue
        try:
            resolved_entry = entry_path.resolve()
        except OSError as exc:
            errors.append(CatalogIssue(path=rel_label, message=f"No se pudo resolver la carpeta: {exc}"))
            continue
        if resolved_entry.parent != resolved_user_dir:
            errors.append(
                CatalogIssue(
                    path=rel_label,
                    message="Path traversal detectado: la carpeta del paquete escapa de style-packs/.",
                )
            )
            continue

        style_path = entry_path / STYLE_PACK_FILENAME
        if not style_path.is_file():
            errors.append(
                CatalogIssue(path=rel_label, message="Falta style.json en la carpeta del Style Pack.")
            )
            continue
        try:
            resolved_style = style_path.resolve()
        except OSError as exc:
            errors.append(CatalogIssue(path=rel_label, message=f"No se pudo resolver style.json: {exc}"))
            continue
        if resolved_user_dir not in resolved_style.parents:
            errors.append(
                CatalogIssue(
                    path=rel_label,
                    message="Path traversal detectado en style.json.",
                )
            )
            continue

        try:
            size = resolved_style.stat().st_size
        except OSError as exc:
            errors.append(CatalogIssue(path=rel_label, message=f"No se pudo leer style.json: {exc}"))
            continue
        if size > MAX_STYLE_JSON_BYTES:
            errors.append(
                CatalogIssue(
                    path=rel_label,
                    message=f"style.json excede el tamaño máximo de {MAX_STYLE_JSON_BYTES} bytes.",
                )
            )
            continue

        try:
            raw_document = json.loads(resolved_style.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(CatalogIssue(path=rel_label, message=f"JSON inválido: {exc}"))
            continue

        validation = validate_style_pack_document(
            raw_document,
            base_catalog=base_catalog,
            source=rel_label,
            expected_id=entry_path.name,
        )
        warnings.extend(validation.warnings)
        if not validation.ok or validation.document is None:
            errors.extend(validation.errors)
            continue

        pack_id = validation.document["id"]
        style_packs[pack_id] = build_style_pack_catalog_entry(
            validation.document,
            base_catalog=base_catalog,
        )
        loaded.append(pack_id)

    return CombinedCatalogResult(data, errors, warnings, loaded)


def register_user_style_packs_dir(base_catalog_path: str | Path, user_style_packs_dir: str | Path) -> None:
    """Asocia la carpeta de packs locales con un ``catalog.json`` base concreto."""
    _REGISTERED_USER_STYLE_PACKS_DIRS[str(Path(base_catalog_path).resolve())] = Path(
        user_style_packs_dir
    )


def user_style_packs_dir_for(data_dir: str | Path) -> Path:
    """Devuelve ``<LAINA_DATA_DIR>/style-packs``."""
    return Path(data_dir) / USER_STYLE_PACKS_DIRNAME


__all__ = [
    "Catalog",
    "CatalogIssue",
    "CatalogValidator",
    "CombinedCatalogResult",
    "MAX_STYLE_JSON_BYTES",
    "REQUIRED_COLOR_TOKENS",
    "STYLE_PACK_FILENAME",
    "STYLE_PACK_SCHEMA_VERSION",
    "StylePackValidation",
    "USER_STYLE_PACKS_DIRNAME",
    "build_combined_catalog",
    "build_style_pack_catalog_entry",
    "register_user_style_packs_dir",
    "user_style_packs_dir_for",
    "validate_style_pack_document",
]

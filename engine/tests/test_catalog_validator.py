"""Pruebas de ``CatalogValidator`` contra ``render/src/remotion/catalog.json``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.core.catalog_validator import (
    Catalog,
    CatalogValidator,
    REQUIRED_COLOR_TOKENS,
    build_combined_catalog,
    validate_style_pack_document,
)
from engine.core.errors import CatalogValidationError
from engine.core.models.storyboard import ColorToken, Scene, Storyboard

REPO_ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"


def load_catalog_dict() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def validator() -> CatalogValidator:
    return CatalogValidator.from_catalog_file(CATALOG_PATH)


# -- Constructores de datos de prueba ----------------------------------


def make_prop(**overrides) -> dict:
    data = {
        "id": "lightbulb",
        "variant": "classic",
        "angle": "front",
        "color": "background",
        "slot": "prop-left",
    }
    data.update(overrides)
    return data


def make_card(**overrides) -> dict:
    data = {
        "id": "headline-card",
        "variant": "note",
        "color": "surface",
        "headline": "Idea clave",
    }
    data.update(overrides)
    return data


def make_composition(**overrides) -> dict:
    data = {
        "stylePack": "editorial",
        "template": "vertical-explainer",
        "character": "lumi",
        "angle": "front",
        "expression": "neutral",
        "pose": "standing",
        "characterVariant": "classic",
        "characterColorToken": "primary",
        "props": [make_prop()],
        "card": make_card(),
    }
    data.update(overrides)
    return data


def make_scene(*, composition: dict | None = None, **overrides) -> Scene:
    data = {
        "id": "scene-1",
        "order": 0,
        "narration": "Una narración de prueba.",
        "onScreenText": "Texto en pantalla",
        "durationSec": 5.0,
        "composition": make_composition(),
    }
    if composition is not None:
        data["composition"] = composition
    data.update(overrides)
    return Scene.model_validate(data)


def make_storyboard(
    scenes: list[Scene] | None = None,
    *,
    style_pack: str = "editorial",
) -> Storyboard:
    return Storyboard.model_validate(
        {
            "schema_version": "1.0.0",
            "id": "sb-test",
            "topic": "Tema de prueba",
            "title": "Título de prueba",
            "language": "es",
            "fps": 30,
            "resolution": {"width": 1080, "height": 1920},
            "stylePack": style_pack,
            "voice": {"provider": "kokoro", "voiceId": "ef_dora", "speed": 1.0},
            "targetDurationSec": 30.0,
            "scenes": scenes if scenes is not None else [make_scene()],
        }
    )


# -- Casos válidos ------------------------------------------------------


def test_accepts_valid_scene(validator: CatalogValidator) -> None:
    validator.validate_scene(make_scene())  # no debe lanzar excepción


def test_accepts_valid_storyboard(validator: CatalogValidator) -> None:
    validator.validate_storyboard(make_storyboard())  # no debe lanzar excepción


def test_is_valid_helpers(validator: CatalogValidator) -> None:
    assert validator.is_valid_scene(make_scene()) is True
    assert validator.is_valid_storyboard(make_storyboard()) is True


def test_accepts_scene_without_character_or_card(validator: CatalogValidator) -> None:
    scene = make_scene(
        composition=make_composition(
            character=None,
            angle=None,
            expression=None,
            pose=None,
            characterVariant=None,
            characterColorToken=None,
            card=None,
        )
    )
    validator.validate_scene(scene)


# -- Rechazo de assets inexistentes ------------------------------------


def test_rejects_nonexistent_template(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(template="no-existe"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("plantilla" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_character(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(character="ghost"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("personaje" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_expression(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(expression="grumpy"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("expresión" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_pose(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(pose="dance"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("pose" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_character_variant(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(characterVariant="nope"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("variante" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_prop(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(props=[make_prop(id="rocket")]))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("prop inexistente" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_prop_variant(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(props=[make_prop(variant="nope")]))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("variante" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_prop_slot(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(props=[make_prop(slot="nowhere")]))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("slot" in issue for issue in exc.value.issues)


def test_rejects_prop_not_allowed_in_slot(validator: CatalogValidator) -> None:
    # "megaphone" no está permitido en el slot "card".
    scene = make_scene(composition=make_composition(props=[make_prop(id="megaphone", slot="card")]))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("no está permitido" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_card(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(card=make_card(id="stat-card")))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("tarjeta" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_card_variant(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(card=make_card(variant="nope")))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("variante" in issue for issue in exc.value.issues)


# -- Rechazo de tokens de color y colores #hex -------------------------


def test_rejects_nonexistent_color_token(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(props=[make_prop(color="banana")]))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("token de color" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_card_color_token(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(card=make_card(color="banana")))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("token de color" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_character_color_token(validator: CatalogValidator) -> None:
    scene = make_scene(composition=make_composition(characterColorToken="banana"))
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("token de color" in issue for issue in exc.value.issues)


def test_rejects_hex_color_literal(validator: CatalogValidator) -> None:
    scene = make_scene()
    # Inyecta un token de color con valor literal hexadecimal sin pasar por la
    # validación de Pydantic (el patrón de `ColorToken` ya lo impediría).
    scene.composition.props[0].color = ColorToken.model_construct(root="#ff0000")
    with pytest.raises(CatalogValidationError) as exc:
        validator.validate_scene(scene)
    assert any("hexadecimal" in issue for issue in exc.value.issues)


# -- Rechazo de Style Pack y ángulo (requieren catálogo modificado) ----


def test_rejects_nonexistent_style_pack() -> None:
    catalog = load_catalog_dict()
    del catalog["stylePacks"]["neobrutalism"]
    custom = CatalogValidator(catalog)
    scene = make_scene(composition=make_composition(stylePack="neobrutalism"))
    with pytest.raises(CatalogValidationError) as exc:
        custom.validate_scene(scene)
    assert any("Style Pack" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_global_style_pack() -> None:
    catalog = load_catalog_dict()
    del catalog["stylePacks"]["neobrutalism"]
    custom = CatalogValidator(catalog)
    storyboard = make_storyboard(style_pack="neobrutalism")
    with pytest.raises(CatalogValidationError) as exc:
        custom.validate_storyboard(storyboard)
    assert any("Style Pack" in issue for issue in exc.value.issues)


def test_rejects_nonexistent_angle() -> None:
    catalog = load_catalog_dict()
    catalog["angles"] = ["front", "side"]  # se retira "3/4" del catálogo
    custom = CatalogValidator(catalog)
    scene = make_scene(composition=make_composition(angle="3/4"))
    with pytest.raises(CatalogValidationError) as exc:
        custom.validate_scene(scene)
    assert any("ángulo" in issue for issue in exc.value.issues)


# -- Validación de storyboard completo ---------------------------------


def test_storyboard_rejects_bad_scene(validator: CatalogValidator) -> None:
    storyboard = make_storyboard(
        scenes=[make_scene(composition=make_composition(template="no-existe"))]
    )
    with pytest.raises(CatalogValidationError):
        validator.validate_storyboard(storyboard)


# -- Style Packs importables (style.json) -------------------------------


def make_style_document(**overrides) -> dict:
    data = {
        "schema_version": "1.0.0",
        "id": "mi_estilo",
        "label": "Mi estilo",
        "description": "Style Pack de prueba importable.",
        "colors": {
            "background": "#F3EBDD",
            "surface": "#FFFBF4",
            "ink": "#2B2420",
            "primary": "#E85D4A",
            "accent": "#1E6E6A",
            "highlight": "#F2B84B",
            "muted": "#8E7F72",
        },
        "typography": {
            "headingFamily": '"Fraunces", Georgia, serif',
            "bodyFamily": '"DM Sans", "Segoe UI", sans-serif',
        },
        "assets": {
            "templates": ["vertical-explainer"],
            "characters": ["lumi"],
            "variants": {"lumi": ["classic", "hoodie"]},
        },
    }
    data.update(overrides)
    return data


def test_validate_style_pack_document_accepts_valid_document() -> None:
    base = Catalog(load_catalog_dict())
    result = validate_style_pack_document(make_style_document(), base_catalog=base)
    assert result.ok is True
    assert result.errors == []
    assert result.document is not None
    assert result.document["id"] == "mi_estilo"
    assert list(result.document["colors"]) == list(REQUIRED_COLOR_TOKENS)


def test_validate_style_pack_document_rejects_missing_token() -> None:
    document = make_style_document()
    del document["colors"]["accent"]
    result = validate_style_pack_document(document, base_catalog=load_catalog_dict())
    assert result.ok is False
    assert any("accent" in issue.message for issue in result.errors)


def test_validate_style_pack_document_rejects_external_references() -> None:
    typography = make_style_document(
        typography={"headingFamily": "url(https://evil.example/font.woff2)"}
    )
    result = validate_style_pack_document(typography, base_catalog=load_catalog_dict())
    assert result.ok is False
    assert any("tipography" in issue.message or "typography" in issue.message for issue in result.errors)

    urlColor = make_style_document()
    urlColor["colors"]["primary"] = "url(https://evil.example/color.svg)"
    result_color = validate_style_pack_document(urlColor, base_catalog=load_catalog_dict())
    assert result_color.ok is False
    assert any("colors.primary" in issue.message for issue in result_color.errors)


def test_validate_style_pack_document_rejects_path_traversal_and_reserved_ids() -> None:
    traversal = make_style_document(id="../evil")
    result = validate_style_pack_document(traversal, base_catalog=load_catalog_dict())
    assert result.ok is False
    assert any("id" in issue.message for issue in result.errors)

    bad_assets = make_style_document()
    bad_assets["assets"]["templates"] = ["../vertical-explainer"]
    result_assets = validate_style_pack_document(bad_assets, base_catalog=load_catalog_dict())
    assert result_assets.ok is False
    assert any("assets.templates" in issue.message for issue in result_assets.errors)

    reserved = make_style_document(id="editorial")
    result_reserved = validate_style_pack_document(reserved, base_catalog=load_catalog_dict())
    assert result_reserved.ok is False
    assert any("reservado" in issue.message for issue in result_reserved.errors)


def test_build_combined_catalog_merges_valid_and_reports_invalid(tmp_path: Path) -> None:
    packs_dir = tmp_path / "style-packs"
    valid_dir = packs_dir / "mi_estilo"
    valid_dir.mkdir(parents=True)
    (valid_dir / "style.json").write_text(
        json.dumps(make_style_document(), ensure_ascii=False),
        encoding="utf-8",
    )
    invalid_dir = packs_dir / "roto"
    invalid_dir.mkdir(parents=True)
    broken = make_style_document(id="roto")
    del broken["colors"]["ink"]
    (invalid_dir / "style.json").write_text(json.dumps(broken), encoding="utf-8")

    result = build_combined_catalog(load_catalog_dict(), packs_dir)
    assert result.loaded_style_packs == ["mi_estilo"]
    assert "mi_estilo" in result.data["stylePacks"]
    assert result.data["stylePacks"]["mi_estilo"]["colors"]["primary"] == "#E85D4A"
    assert any(issue.path.endswith("roto/style.json") for issue in result.errors)

    validator = CatalogValidator(Catalog(result.data))
    storyboard = make_storyboard(style_pack="mi_estilo")
    validator.validate_storyboard(storyboard)

    missing = make_storyboard(style_pack="no_registrado")
    with pytest.raises(CatalogValidationError):
        validator.validate_storyboard(missing)

"""DTOs HTTP de la API local construidos sobre los modelos generados de ``core/models``.

Cada DTO reproduce ``contracts/openapi.yaml`` (``additionalProperties: false`` y
``schema_version: "1.0.0"``) y compone directamente los modelos Pydantic v2
generados desde los JSON Schema de dominio (``Storyboard``, ``Scene``,
``SceneComposition``, ``StylePackId``, ``VoiceConfig``, ``Job``, ``JobType``,
``JobStatus``). No se duplican clases de dominio ni se editan tipos generados.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from engine.core.models.job import Job, JobStatus, JobType
from engine.core.models.storyboard import (
    Fps,
    Scene,
    SceneComposition,
    Storyboard,
    StylePackId,
    VoiceConfig,
)

# El contrato relajó `StylePackId` de enum cerrado a string validado (RootModel).
# Se mantiene `.value` como alias compatible para los consumidores existentes.
if not hasattr(StylePackId, "value"):
    StylePackId.value = property(lambda self: self.root)  # type: ignore[attr-defined]

SCHEMA_VERSION = "1.0.0"

STYLE_PACK_ASSET_ID_PATTERN = "^[a-z0-9][a-z0-9_-]*$"
STYLE_PACK_COLOR_PATTERN = (
    r"^(?:#[0-9a-fA-F]{3}|#[0-9a-fA-F]{4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}"
    r"|(?:rgb|rgba|hsl|hsla)\([0-9.,%/\s-]+\)"
    r"|[a-zA-Z]{3,24})$"
)
StylePackAssetId = Annotated[
    str, Field(min_length=1, max_length=64, pattern=STYLE_PACK_ASSET_ID_PATTERN)
]
StylePackColor = Annotated[
    str, Field(min_length=1, max_length=64, pattern=STYLE_PACK_COLOR_PATTERN)
]


class _ClosedModel(BaseModel):
    """Base de los DTOs cerrados (``additionalProperties: false``)."""

    model_config = ConfigDict(extra="forbid")


class ErrorResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    code: str
    message: str
    details: str | None = None


class DependencyStatus(_ClosedModel):
    available: bool
    path: str | None = None
    detail: str


class GpuStatus(_ClosedModel):
    cuda_available: bool
    name: str | None = None
    vram_total_mb: float | None = None
    vram_free_mb: float | None = None
    busy: bool


class DependenciesStatus(_ClosedModel):
    sqlite: DependencyStatus
    kokoro_model: DependencyStatus
    whisper_model: DependencyStatus
    node: DependencyStatus
    remotion_browser: DependencyStatus
    ffmpeg: DependencyStatus


class HealthResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    status: Literal["ok", "degraded"]
    engine_version: str
    data_dir_ready: bool
    gpu: GpuStatus
    dependencies: DependenciesStatus


class ShutdownResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    accepted: bool
    message: str


class CatalogResponse(BaseModel):
    """Catálogo visual activo.

    ``CatalogResponse`` en ``contracts/openapi.yaml`` no declara
    ``additionalProperties: false``; se preservan además ``colorTokens``,
    ``angles``, ``expressions`` y ``poses`` del ``catalog.json`` original.
    """

    model_config = ConfigDict(extra="allow")

    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    stylePacks: list[dict[str, Any]]
    templates: list[dict[str, Any]]
    characters: list[dict[str, Any]]
    props: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    colorTokens: list[str] = Field(default_factory=list)
    angles: list[str] = Field(default_factory=list)
    expressions: list[str] = Field(default_factory=list)
    poses: list[str] = Field(default_factory=list)


class StylePackColorPalette(_ClosedModel):
    background: StylePackColor
    surface: StylePackColor
    ink: StylePackColor
    primary: StylePackColor
    accent: StylePackColor
    highlight: StylePackColor
    muted: StylePackColor


class StylePackTypography(_ClosedModel):
    headingFamily: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    bodyFamily: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    captionFamily: Annotated[str, Field(min_length=1, max_length=120)] | None = None


class StylePackAssets(_ClosedModel):
    templates: list[StylePackAssetId] | None = None
    characters: list[StylePackAssetId] | None = None
    props: list[StylePackAssetId] | None = None
    cards: list[StylePackAssetId] | None = None
    variants: dict[str, list[StylePackAssetId]] | None = None


class StylePackDocument(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    id: StylePackAssetId
    label: Annotated[str, Field(min_length=1, max_length=100)]
    description: Annotated[str, Field(min_length=1, max_length=500)]
    colors: StylePackColorPalette
    typography: StylePackTypography | None = None
    assets: StylePackAssets | None = None


class StylePackIssue(_ClosedModel):
    path: str
    message: str


class CatalogReloadResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    ok: bool
    catalog: CatalogResponse
    errors: list[StylePackIssue]
    warnings: list[StylePackIssue]
    loadedStylePacks: list[str]


class StylePackImportResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    imported: bool
    stylePack: StylePackDocument
    catalog: CatalogResponse
    warnings: list[StylePackIssue] = Field(default_factory=list)


# -- Proyectos y escenas ----------------------------------------------------


class Project(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    id: str
    title: str
    topic: str
    status: Literal["draft", "ready", "rendering", "done", "failed"]
    storyboard: Storyboard | None = None
    output_video_path: str | None = None
    cover_image_path: str | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class ProjectListResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    items: list[Project]


class CreateProjectRequest(_ClosedModel):
    topic: Annotated[str, Field(min_length=3, max_length=300)]
    title: Annotated[str | None, Field(max_length=140)] = None
    stylePack: StylePackId = Field(default_factory=lambda: StylePackId("editorial"))
    targetDurationSec: Annotated[float, Field(ge=30.0, le=60.0)] = 45.0
    fps: Fps = Fps.integer_30
    voice: VoiceConfig | None = None


class UpdateProjectRequest(_ClosedModel):
    title: Annotated[str | None, Field(min_length=1, max_length=140)] = None
    topic: Annotated[str | None, Field(min_length=3, max_length=300)] = None
    stylePack: StylePackId | None = None
    targetDurationSec: Annotated[float | None, Field(ge=30.0, le=60.0)] = None
    fps: Fps | None = None
    voice: VoiceConfig | None = None


class GenerateScriptRequest(_ClosedModel):
    instructions: Annotated[str | None, Field(max_length=500)] = None
    stylePack: StylePackId | None = None
    targetDurationSec: Annotated[float | None, Field(ge=30.0, le=60.0)] = None


class SceneListResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    project_id: str
    items: list[Scene]


class UpdateSceneRequest(_ClosedModel):
    narration: Annotated[str | None, Field(min_length=1, max_length=1000)] = None
    onScreenText: Annotated[str | None, Field(max_length=200)] = None
    durationSec: Annotated[float | None, Field(ge=1.0, le=30.0)] = None
    composition: SceneComposition | None = None


class RegenerateSceneRequest(_ClosedModel):
    steps: list[Literal["tts", "transcribe", "render"]] = Field(
        default_factory=lambda: ["tts", "transcribe", "render"]
    )


# -- Trabajos ---------------------------------------------------------------


class CreateJobRequest(_ClosedModel):
    project_id: Annotated[str, Field(min_length=1)]
    type: JobType
    scene_ids: list[str] | None = None


class JobListResponse(_ClosedModel):
    schema_version: Literal["1.0.0"] = SCHEMA_VERSION
    items: list[Job]


__all__ = [
    "CatalogReloadResponse",
    "CatalogResponse",
    "CreateJobRequest",
    "CreateProjectRequest",
    "DependenciesStatus",
    "DependencyStatus",
    "ErrorResponse",
    "GenerateScriptRequest",
    "GpuStatus",
    "HealthResponse",
    "JobListResponse",
    "JobStatus",
    "JobType",
    "Project",
    "ProjectListResponse",
    "RegenerateSceneRequest",
    "SCHEMA_VERSION",
    "SceneListResponse",
    "ShutdownResponse",
    "StylePackAssets",
    "StylePackColorPalette",
    "StylePackDocument",
    "StylePackImportResponse",
    "StylePackIssue",
    "StylePackTypography",
    "UpdateProjectRequest",
    "UpdateSceneRequest",
]

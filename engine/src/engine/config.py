"""Configuración del motor leída exclusivamente desde variables de entorno.

Ninguna ruta absoluta ni clave de API se codifica aquí: todos los valores se
toman del entorno (o de un archivo `.env` local no versionado) y se validan
con Pydantic Settings.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_dir() -> Path:
    """Devuelve `%LOCALAPPDATA%/LainaStudio` sin fijar una ruta absoluta."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return base / "LainaStudio"


class Settings(BaseSettings):
    """Variables de entorno documentadas en `docs/architecture.md`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Workspace de proyectos, SQLite y logs.
    laina_data_dir: Path = Field(default_factory=_default_data_dir)

    # Modelos locales (Kokoro/Piper y transcripción) y caché de Hugging Face.
    laina_models_dir: Path | None = None
    hf_home: Path | None = None

    # Proveedor de guion (Gemini Flash): nunca se fija un modelo en código.
    laina_gemini_model: str | None = None
    gemini_api_key: SecretStr | None = None
    laina_gemini_timeout_sec: float = Field(default=90.0, gt=0)

    # Servidor local: puerto loopback y token de sesión generado por Tauri/Rust.
    laina_engine_port: int = Field(default=8765, ge=0, le=65535)
    laina_session_token: SecretStr | None = None

    @field_validator("laina_data_dir", "laina_models_dir", "hf_home", mode="before")
    @classmethod
    def _empty_string_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("laina_gemini_model", "gemini_api_key", "laina_session_token", mode="before")
    @classmethod
    def _blank_optional_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("laina_data_dir", mode="after")
    @classmethod
    def _data_dir_must_be_set(cls, value: Path | None) -> Path:
        if value is None:
            raise ValueError("LAINA_DATA_DIR no puede estar vacío")
        return value

    @property
    def effective_models_dir(self) -> Path:
        """Directorio de modelos configurado o, en su defecto, bajo el workspace."""
        return self.laina_models_dir or (self.laina_data_dir / "models")

    @property
    def effective_hf_home(self) -> Path:
        """Caché de Hugging Face configurada o, en su defecto, bajo el workspace."""
        return self.hf_home or (self.laina_data_dir / "hf-cache")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Instancia única de configuración para el proceso actual."""
    return Settings()


def clear_settings_cache() -> None:
    """Limpia la caché de configuración (útil en pruebas)."""
    get_settings.cache_clear()


__all__ = ["Settings", "clear_settings_cache", "get_settings"]

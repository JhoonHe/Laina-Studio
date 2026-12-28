"""Resolución centralizada de rutas de recursos y binarios del motor.

Permite que el motor funcione igual en desarrollo (checkout del repositorio) y
empaquetado (PyInstaller ``onedir`` con Node, Remotion y presets junto al
ejecutable). Ninguna ruta absoluta se codifica en el código: el orden de
resolución se basa en variables de entorno, la ubicación del ejecutable
congelado y la búsqueda ascendente del catálogo visual.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

_CATALOG_RELATIVE = Path("render") / "src" / "remotion" / "catalog.json"
_BROWSER_GLOB = "chrome-headless-shell*"


def _env_path(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None:
        return None
    cleaned = raw.strip()
    return cleaned or None


def resources_root() -> Path:
    """Devuelve la raíz que contiene ``render/`` y ``presets/``.

    Orden de resolución:

    1. ``LAINA_RESOURCES_DIR`` (override explícito para desarrollo/pruebas).
    2. Si el motor está congelado (``sys.frozen``), la carpeta del ejecutable
       cuando contiene ``render/`` y ``presets/``.
    3. Búsqueda ascendente desde este archivo de
       ``render/src/remotion/catalog.json``.
    """
    override = _env_path("LAINA_RESOURCES_DIR")
    if override is not None:
        return Path(override).expanduser()

    if getattr(sys, "frozen", False):
        executable_dir = Path(sys.executable).resolve().parent
        if (executable_dir / "render").is_dir() and (executable_dir / "presets").is_dir():
            return executable_dir

    for candidate in Path(__file__).resolve().parents:
        if (candidate / _CATALOG_RELATIVE).is_file():
            return candidate

    return Path.cwd()


def resolve_node_executable() -> str | None:
    """Localiza Node.js: ``LAINA_NODE_BIN`` → ``<recursos>/node/node.exe`` → PATH."""
    override = _env_path("LAINA_NODE_BIN")
    if override is not None:
        return str(Path(override).expanduser())

    bundled = resources_root() / "node" / "node.exe"
    if bundled.is_file():
        return str(bundled)

    return shutil.which("node")


def _remotion_browser_search_roots(root: Path) -> list[Path]:
    roots = [
        root / "render" / "node_modules" / ".remotion" / "chrome-headless-shell",
        root / ".remotion" / "chrome-headless-shell",
    ]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        roots.append(Path(local_app_data) / "remotion" / "chrome-headless-shell")
    return roots


def remotion_browser_candidates() -> list[Path]:
    """Candidatos (archivo o directorio) para Chrome Headless Shell de Remotion."""
    candidates: list[Path] = []
    override = _env_path("LAINA_REMOTION_BROWSER_BIN")
    if override is not None:
        candidates.append(Path(override).expanduser())
    candidates.extend(_remotion_browser_search_roots(resources_root()))
    return candidates


def _find_browser_executable(candidate: Path) -> Path | None:
    if candidate.is_file():
        return candidate
    if not candidate.is_dir():
        return None
    try:
        for nested in candidate.rglob(_BROWSER_GLOB):
            if nested.is_file():
                return nested
    except OSError:
        return None
    return None


def resolve_remotion_browser_executable() -> Path | None:
    """Localiza el ejecutable de Chrome Headless Shell para Remotion."""
    override = _env_path("LAINA_REMOTION_BROWSER_BIN")
    if override is not None:
        return Path(override).expanduser()

    for candidate in _remotion_browser_search_roots(resources_root()):
        executable = _find_browser_executable(candidate)
        if executable is not None:
            return executable
    return None


__all__ = [
    "remotion_browser_candidates",
    "resolve_node_executable",
    "resolve_remotion_browser_executable",
    "resources_root",
]

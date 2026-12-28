# -*- mode: python ; coding: utf-8 -*-
"""Build PyInstaller ``onedir`` del motor Laina Studio.

Genera ``dist/laina-engine/laina-engine.exe`` + ``_internal/``. El mismo
ejecutable arranca FastAPI/Uvicorn o actúa como ``--whisper-worker`` efímero
(ver ``docs/architecture.md`` §7 y ADR-004).
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
)

PROJECT_ROOT = Path(SPECPATH).resolve()
SRC_ROOT = PROJECT_ROOT / "src"

datas: list[tuple[str, str]] = []
binaries: list[tuple[str, str]] = []
hiddenimports: list[str] = []


def _safe_collect_all(package: str) -> None:
    """Recolecta datos, binarios y submódulos de un paquete si está instalado."""
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception:  # noqa: BLE001 - build tolerante a paquetes opcionales
        return
    datas.extend(pkg_datas)
    binaries.extend(pkg_binaries)
    hiddenimports.extend(pkg_hidden)


# -- Migraciones Alembic -------------------------------------------------
migrations_src = SRC_ROOT / "engine" / "db" / "migrations"
migrations_dest = Path("engine") / "db" / "migrations"
if migrations_src.is_dir():
    for file_path in migrations_src.rglob("*"):
        if not file_path.is_file():
            continue
        relative = file_path.relative_to(migrations_src)
        if "__pycache__" in relative.parts:
            continue
        datas.append((str(file_path), str(migrations_dest / relative.parent)))

# -- eSpeak-NG / ONNX / Whisper (datos y binarios) ------------------------
for package_name in (
    "espeakng_loader",
    "kokoro_onnx",
    "phonemizer",
    "faster_whisper",
    "ctranslate2",
    "onnxruntime",
):
    _safe_collect_all(package_name)

# ``espeakng_loader`` resuelve ``espeak-ng.dll`` y ``espeak-ng-data`` relativos
# a su propio módulo; asegurar ambos junto al paquete dentro de _internal.
try:
    espeak_spec = importlib.util.find_spec("espeakng_loader")
except (ImportError, ValueError):
    espeak_spec = None
if espeak_spec and espeak_spec.origin:
    espeak_dir = Path(espeak_spec.origin).resolve().parent
    for name in ("espeak-ng.dll", "espeak-ng-data"):
        candidate = espeak_dir / name
        if not candidate.exists():
            continue
        if candidate.is_dir():
            for nested in candidate.rglob("*"):
                if nested.is_file():
                    rel = nested.relative_to(espeak_dir)
                    datas.append(
                        (str(nested), str(Path("espeakng_loader") / rel.parent))
                    )
        else:
            binaries.append((str(candidate), "espeakng_loader"))

# -- CUDA runtime (nvidia.cublas / nvidia.cudnn) --------------------------
for module_name in ("nvidia.cublas", "nvidia.cudnn"):
    try:
        spec = importlib.util.find_spec(module_name)
    except (ImportError, ValueError):
        spec = None
    if spec is None:
        continue
    locations = list(getattr(spec, "submodule_search_locations", None) or [])
    if not locations and spec.origin:
        locations = [str(Path(spec.origin).resolve().parent)]
    dest_root = Path(*module_name.split("."))
    for location in locations:
        root = Path(location)
        for pattern in ("bin/**/*.dll", "lib/**/*.dll", "**/*.pyd"):
            for library in root.glob(pattern):
                if not library.is_file():
                    continue
                rel_parent = library.relative_to(root).parent
                binaries.append((str(library), str(dest_root / rel_parent)))

# -- Hidden imports -------------------------------------------------------
hiddenimports += [
    "engine.entrypoint",
    "engine.api.server",
    "engine.workers.whisper_worker",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "uvicorn.middleware",
    "uvicorn.middleware.asgi2",
    "uvicorn.middleware.message_logger",
    "uvicorn.middleware.proxy_headers",
    "sqlite3",
    "sqlalchemy.dialects.sqlite",
    "sqlalchemy.dialects.sqlite.pysqlite",
    "alembic.runtime.environment",
    "alembic.runtime.migration",
    "alembic.script",
    "alembic.operations",
    "alembic.ddl.sqlite",
    "alembic.ddl.impl",
]
hiddenimports += collect_submodules("engine", on_error="ignore")
hiddenimports += collect_submodules("alembic", on_error="ignore")
hiddenimports += collect_submodules("uvicorn", on_error="ignore")

# Evitar duplicados exactos en datos/binarios (PyInstaller los tolera, pero
# mantiene el build más limpio y determinista).
datas = list(dict.fromkeys(datas))
binaries = list(dict.fromkeys(binaries))
hiddenimports = list(dict.fromkeys(hiddenimports))


a = Analysis(
    [str(SRC_ROOT / "engine" / "entrypoint.py")],
    pathex=[str(SRC_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="laina-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="laina-engine",
)

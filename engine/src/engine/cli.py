"""CLI del motor de Laina Studio (composition root).

Expone ``python -m engine.cli render``, que genera un MP4 completo
``1080x1920`` a ``30 fps`` a partir de un **tema** (``--topic``) o de un
**storyboard JSON existente** (``--storyboard``), ejecutando las fases del
pipeline en secuencia (guion → voz → transcripción → render) sin solapar dos
tareas de GPU.

Aquí se construyen e inyectan las implementaciones concretas de los protocolos
de ``engine/core/interfaces.py`` (Gemini/Mock → Kokoro → faster-whisper →
Remotion). El resto del motor no importa proveedores concretos.

Ejemplos::

    python -m engine.cli render --topic "Cómo ahorrar energía en casa" --repeat 3
    python -m engine.cli render --storyboard ..\\render\\fixtures\\demo-30s.json --repeat 3
    python -m engine.cli render --topic "..." --mock-script --repeat 3

La salida se escribe bajo ``LAINA_DATA_DIR`` (cero rutas fijas); puede
sobrescribirse con ``--out``. Con ``--sample-vram`` se muestrea el pico de VRAM
mediante ``nvidia-smi`` (si está disponible) para el informe de Fase 1.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from engine.config import Settings, get_settings
from engine.core.catalog_validator import CatalogValidator
from engine.core.errors import LainaError
from engine.core.models.event import Event
from engine.core.models.storyboard import Storyboard
from engine.core.pipeline import Pipeline, PipelineError, PipelineResult
from engine.providers.renderer_remotion import RemotionRenderer
from engine.providers.script_gemini import GeminiScriptProvider
from engine.providers.script_mock import MockScriptProvider
from engine.providers.transcriber_whisper import FasterWhisperTranscriber
from engine.providers.tts_kokoro import KokoroTTSProvider

_REPO_ROOT = Path(__file__).resolve().parents[3]


def default_catalog_path() -> Path:
    """Ruta relativa al checkout del catálogo visual canónico (cero rutas fijas)."""
    return _REPO_ROOT / "render" / "src" / "remotion" / "catalog.json"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="engine.cli",
        description="Motor local de Laina Studio (pipeline por fases).",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    render = subparsers.add_parser(
        "render",
        help="Genera un MP4 1080x1920 a 30 fps a partir de un tema o storyboard.",
    )
    render.add_argument(
        "--topic",
        help="Tema para generar el guion (requiere GEMINI_API_KEY o --mock-script).",
    )
    render.add_argument(
        "--storyboard",
        help="Ruta a un storyboard JSON existente conforme al contrato.",
    )
    render.add_argument(
        "--mock-script",
        action="store_true",
        help="Usa MockScriptProvider (offline) en lugar de Gemini con --topic.",
    )
    render.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="Número de renders completos consecutivos (por defecto 1).",
    )
    render.add_argument(
        "--out",
        help="Directorio base de salida (por defecto bajo LAINA_DATA_DIR).",
    )
    render.add_argument(
        "--style-pack",
        choices=["editorial", "neobrutalism"],
        default=None,
        help="Style Pack para el guion de prueba (solo con --mock-script).",
    )
    render.add_argument(
        "--sample-vram",
        action="store_true",
        help="Muestrea el pico de VRAM con nvidia-smi durante la ejecución.",
    )
    return parser


def nvidia_smi_vram_used_mb() -> float | None:
    """Devuelve la VRAM usada (MB) vía ``nvidia-smi`` o ``None`` si no está disponible."""
    import subprocess

    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        return float(proc.stdout.strip().splitlines()[0].strip())
    except (ValueError, IndexError):
        return None


def load_storyboard(path: Path) -> Storyboard:
    """Carga y valida un storyboard JSON contra el contrato ``Storyboard``."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineError(
            f"No se pudo leer el storyboard en {path}: {exc}",
            code="STORYBOARD_LOAD_ERROR",
        ) from exc
    try:
        return Storyboard.model_validate(data)
    except Exception as exc:
        raise PipelineError(
            f"El storyboard en {path} no cumple el contrato: {exc}",
            code="STORYBOARD_INVALID",
        ) from exc


def build_script_provider(args: argparse.Namespace, settings: Settings) -> Any:
    """Construye el proveedor de guion según los argumentos de línea de comandos."""
    if args.mock_script:
        return MockScriptProvider(style_pack=args.style_pack)
    return GeminiScriptProvider(settings=settings)


def build_pipeline(
    *,
    script_provider: Any,
    workspace: Path,
    validator: CatalogValidator,
    settings: Settings,
    on_event: Any = None,
    vram_sampler: Any = None,
) -> Pipeline:
    """Construye el pipeline con los proveedores concretos (composition root)."""
    return Pipeline(
        script_provider=script_provider,
        tts_provider=KokoroTTSProvider(settings=settings),
        transcriber=FasterWhisperTranscriber(
            settings=settings,
            audio_root=workspace,
        ),
        renderer=RemotionRenderer(audio_base_dir=workspace),
        workspace=workspace,
        validator=validator,
        on_event=on_event,
        vram_sampler=vram_sampler,
    )


def _print_event(event: Event) -> None:
    print(event.model_dump_json())


async def _run_render(args: argparse.Namespace) -> int:
    if args.topic and args.storyboard:
        print("Error: --topic y --storyboard son mutuamente excluyentes.", file=sys.stderr)
        return 2
    if not args.topic and not args.storyboard:
        print("Error: indica --topic o --storyboard.", file=sys.stderr)
        return 2
    if args.repeat < 1:
        print("Error: --repeat debe ser mayor o igual a 1.", file=sys.stderr)
        return 2

    settings = get_settings()
    validator = CatalogValidator.from_catalog_file(default_catalog_path())

    # Resolver el storyboard prístino una sola vez; cada repetición usa una copia.
    script_provider: Any
    if args.storyboard:
        pristine = load_storyboard(Path(args.storyboard))
        script_provider = MockScriptProvider()  # no se usa en este camino
    else:
        script_provider = build_script_provider(args, settings)
        pristine = await script_provider.generate(topic=args.topic)

    validator.validate_storyboard(pristine)

    project_id = pristine.id
    base_workspace = (
        Path(args.out).expanduser().resolve()
        if args.out
        else (settings.laina_data_dir / "runs" / project_id).expanduser().resolve()
    )
    vram_sampler = nvidia_smi_vram_used_mb if args.sample_vram else None

    results: list[PipelineResult] = []
    for index in range(args.repeat):
        run_workspace = base_workspace / f"run-{index + 1:03d}"
        run_storyboard = pristine.model_copy(deep=True)
        pipeline = build_pipeline(
            script_provider=script_provider,
            workspace=run_workspace,
            validator=validator,
            settings=settings,
            on_event=_print_event,
            vram_sampler=vram_sampler,
        )
        output_path = run_workspace / "output" / "video.mp4"
        result = await pipeline.run(
            storyboard=run_storyboard,
            output_path=output_path,
        )
        results.append(result)
        print(
            f"[run {index + 1}/{args.repeat}] {result.output_video_path} "
            f"(total={result.timings.get('total', 0):.1f}s)",
            file=sys.stderr,
        )

    _print_summary(results)
    return 0


def _print_summary(results: list[PipelineResult]) -> None:
    print(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "runs": [
                    {
                        "index": index + 1,
                        "output_video_path": result.output_video_path,
                        "timings": result.timings,
                        "peak_vram_mb": result.peak_vram_mb,
                        "oom_retried": result.oom_retried,
                    }
                    for index, result in enumerate(results)
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.command != "render":
        build_arg_parser().print_help()
        return 2
    try:
        return asyncio.run(_run_render(args))
    except LainaError as exc:
        print(f"Error [{exc.code}]: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrumpido.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "build_arg_parser",
    "build_pipeline",
    "build_script_provider",
    "default_catalog_path",
    "load_storyboard",
    "main",
    "nvidia_smi_vram_used_mb",
]

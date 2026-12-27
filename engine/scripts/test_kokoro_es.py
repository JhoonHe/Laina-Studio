"""Prueba de síntesis de voz en español con Kokoro local (solo CPU).

Genera muestras WAV de 24 kHz para las voces en español de Kokoro a partir de un
guion de prueba de 30-40 s, mide el tiempo de síntesis y escribe un informe
JSON con las métricas en el directorio de salida.

Los modelos se leen desde `LAINA_MODELS_DIR` (o `--models-dir`); nunca se fijan
rutas absolutas en el código. Este script no guarda modelos ni audios en el
repositorio Git: la salida va al directorio indicado con `--out-dir`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any

DEFAULT_MODEL_FILE = "kokoro-v1.0.onnx"
DEFAULT_VOICES_FILE = "voices-v1.0.bin"
DEFAULT_VOICES = ("ef_dora", "em_alex", "em_santa")
EXPECTED_SAMPLE_RATE = 24_000
TARGET_MIN_SEC = 30.0
TARGET_MAX_SEC = 40.0

# Guion de prueba en español (~96 palabras, ~36 s de locución a velocidad 1.0).
TEST_SCRIPT = (
    "¿Alguna vez has sentido que tu teléfono decide por ti? Cada mañana, antes "
    "de levantarte, ya has revisado decenas de notificaciones. La tecnología "
    "debería ayudarnos a pensar mejor, no a distraernos. En este video vamos a "
    "descubrir tres hábitos sencillos para recuperar tu atención. Primero, "
    "silencia las aplicaciones que no necesitas. Segundo, reserva un momento "
    "del día sin pantallas. Tercero, escribe una sola tarea importante antes de "
    "abrir el ordenador. Parece poco, pero con constancia marca una diferencia "
    "enorme en tu concentración y en tu calma. Pruébalo durante una semana y "
    "comprueba cómo cambia tu energía."
)


def _configure_stdout() -> None:
    """Fuerza UTF-8 en consola para imprimir tildes y eñes sin fallos en Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _resolve_models_dir(cli_value: str | None) -> Path:
    raw = cli_value or os.environ.get("LAINA_MODELS_DIR", "").strip()
    if not raw:
        raise SystemExit(
            "Error: define LAINA_MODELS_DIR (o pasa --models-dir) con el directorio "
            "que contiene los modelos de Kokoro. Ejemplo en PowerShell:\n"
            '  $env:LAINA_MODELS_DIR = "<ruta-de-modelos>"'
        )
    models_dir = Path(raw).expanduser()
    if not models_dir.is_dir():
        raise SystemExit(
            f"Error: el directorio de modelos no existe: {models_dir}. "
            "Revisa LAINA_MODELS_DIR."
        )
    return models_dir


def _require_file(path: Path, download_url: str) -> Path:
    if not path.is_file():
        raise SystemExit(
            f"Error: no se encontró el archivo de modelo requerido: {path}\n"
            f"Descárgalo en LAINA_MODELS_DIR. Referencia: {download_url}"
        )
    return path


def _detect_espeak_ng() -> dict[str, Any]:
    """Detecta espeak-ng externo y la alternativa empaquetada que usa kokoro-onnx.

    kokoro-onnx 0.7.x resuelve la librería en este orden:
    `PHONEMIZER_ESPEAK_LIBRARY` -> `EspeakConfig` -> `espeakng_loader` incluido
    -> instalación del sistema. Aquí no usamos `EspeakConfig`, así que solo
    registramos qué backend queda activo realmente.
    """
    external_cli = shutil.which("espeak-ng") or os.environ.get("ESPEAK_NG_PATH", "").strip()
    env_library = os.environ.get("PHONEMIZER_ESPEAK_LIBRARY", "").strip()
    info: dict[str, Any] = {
        "external_espeak_ng_cli_available": bool(external_cli),
        "external_espeak_ng_cli_path": external_cli or None,
        "phonemizer_espeak_library_env": env_library or None,
        "bundled_espeakng_loader_available": False,
        "bundled_espeak_ng_library": None,
        "bundled_espeak_ng_data": None,
        "active_backend": None,
    }
    try:
        import espeakng_loader  # type: ignore[import-not-found]

        library = Path(espeakng_loader.get_library_path())
        data = Path(espeakng_loader.get_data_path())
        info["bundled_espeakng_loader_available"] = library.exists() and data.exists()
        info["bundled_espeak_ng_library"] = str(library)
        info["bundled_espeak_ng_data"] = str(data)
    except Exception as exc:  # pragma: no cover - depende del entorno Windows
        info["bundled_espeakng_loader_error"] = str(exc)

    if env_library:
        info["active_backend"] = "env_phonemizer_espeak_library"
    elif info["bundled_espeakng_loader_available"]:
        info["active_backend"] = "bundled_espeakng_loader"
    elif external_cli:
        info["active_backend"] = "system_espeak_ng"
    else:
        info["active_backend"] = None
    return info


def _load_kokoro(model_path: Path, voices_path: Path):
    """Carga Kokoro con una sesión ONNX estrictamente limitada a CPU."""
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    available = ort.get_available_providers()
    if "CPUExecutionProvider" not in available:
        raise SystemExit(
            "Error: onnxruntime no expone CPUExecutionProvider "
            f"(proveedores disponibles: {available})."
        )
    # Forzamos CPU aunque el entorno tenga onnxruntime-gpu instalado: esta fase
    # no debe reservar VRAM (regla de arquitectura: voz en CPU).
    session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
    active_providers = session.get_providers()
    if active_providers != ["CPUExecutionProvider"]:
        raise SystemExit(
            "Error: la sesión ONNX no quedó limitada a CPU "
            f"(proveedores activos: {active_providers})."
        )
    kokoro = Kokoro.from_session(session, str(voices_path))
    return kokoro, active_providers


def _wav_metrics(audio, sample_rate: int, out_path: Path) -> dict[str, Any]:
    """Guarda el WAV en PCM 16-bit y devuelve métricas verificadas por soundfile."""
    import numpy as np
    import soundfile as sf

    audio = np.asarray(audio, dtype=np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    rms = float(np.sqrt(np.mean(np.square(audio)))) if audio.size else 0.0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), audio, sample_rate, subtype="PCM_16")

    info = sf.info(str(out_path))
    if info.samplerate != EXPECTED_SAMPLE_RATE:
        raise RuntimeError(
            f"El WAV {out_path.name} quedó a {info.samplerate} Hz en lugar de "
            f"{EXPECTED_SAMPLE_RATE} Hz."
        )
    if info.channels != 1 or info.frames <= 0:
        raise RuntimeError(
            f"El WAV {out_path.name} no es válido (canales={info.channels}, "
            f"frames={info.frames})."
        )
    digest = hashlib.sha256(out_path.read_bytes()).hexdigest()
    return {
        "file": out_path.name,
        "sample_rate": int(info.samplerate),
        "channels": int(info.channels),
        "subtype": info.subtype,
        "frames": int(info.frames),
        "duration_sec": round(float(info.frames) / float(info.samplerate), 3),
        "size_bytes": out_path.stat().st_size,
        "peak": round(peak, 4),
        "rms": round(rms, 4),
        "sha256": digest,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Sintetiza un guion de prueba en español con las voces de Kokoro en "
            "CPU y guarda WAV de 24 kHz con un informe de métricas."
        )
    )
    parser.add_argument(
        "--out-dir",
        required=True,
        help="Directorio de salida para los WAV y report.json (fuera del repo).",
    )
    parser.add_argument(
        "--models-dir",
        default=None,
        help="Directorio de modelos; por defecto se lee LAINA_MODELS_DIR.",
    )
    parser.add_argument(
        "--model-file",
        default=DEFAULT_MODEL_FILE,
        help=f"Nombre del modelo ONNX dentro de models-dir (por defecto {DEFAULT_MODEL_FILE}).",
    )
    parser.add_argument(
        "--voices-file",
        default=DEFAULT_VOICES_FILE,
        help=f"Nombre del archivo de voces dentro de models-dir (por defecto {DEFAULT_VOICES_FILE}).",
    )
    parser.add_argument(
        "--voices",
        default=",".join(DEFAULT_VOICES),
        help="Voces separadas por comas (por defecto: ef_dora,em_alex,em_santa).",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Velocidad de lectura entre 0.5 y 2.0 (por defecto 1.0).",
    )
    parser.add_argument(
        "--lang",
        default="es",
        help="Código de idioma espeak-ng para la fonemización (por defecto es).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not 0.5 <= args.speed <= 2.0:
        parser.error("--speed debe estar entre 0.5 y 2.0")

    models_dir = _resolve_models_dir(args.models_dir)
    model_path = _require_file(
        models_dir / args.model_file,
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    )
    voices_path = _require_file(
        models_dir / args.voices_file,
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
    )

    voices = [v.strip() for v in args.voices.split(",") if v.strip()]
    if not voices:
        parser.error("--voices debe incluir al menos una voz")

    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    espeak_info = _detect_espeak_ng()
    if espeak_info["active_backend"] is None:
        raise SystemExit(
            "Error: no hay espeak-ng disponible. Instala espeak-ng como herramienta "
            "externa o usa kokoro-onnx con espeakng-loader (incluido por defecto)."
        )

    print(f"Modelos: {models_dir}")
    print(f"Salida:  {out_dir}")
    print(f"espeak-ng: backend={espeak_info['active_backend']} "
          f"(CLI externo={espeak_info['external_espeak_ng_cli_available']})")

    kokoro, active_providers = _load_kokoro(model_path, voices_path)
    available_voices = set(kokoro.get_voices())
    missing = [voice for voice in voices if voice not in available_voices]
    if missing:
        raise SystemExit(
            f"Error: voces no disponibles en {voices_path.name}: {missing}. "
            f"Voces en español disponibles: {sorted(v for v in available_voices if v.startswith(('ef_', 'em_')))}"
        )

    results: list[dict[str, Any]] = []
    failures: list[str] = []
    print(f"ONNX providers activos (solo CPU): {active_providers}")
    print(f"Guion: {len(TEST_SCRIPT)} caracteres, {len(TEST_SCRIPT.split())} palabras, "
          f"lang={args.lang}, speed={args.speed}")
    print()

    for voice in voices:
        started = time.perf_counter()
        audio, sample_rate = kokoro.create(
            TEST_SCRIPT,
            voice=voice,
            speed=args.speed,
            lang=args.lang,
        )
        synthesis_sec = time.perf_counter() - started
        if sample_rate != EXPECTED_SAMPLE_RATE:
            failures.append(
                f"{voice}: Kokoro devolvió {sample_rate} Hz en lugar de {EXPECTED_SAMPLE_RATE} Hz"
            )
        wav_path = out_dir / f"{voice}.wav"
        try:
            metrics = _wav_metrics(audio, sample_rate, wav_path)
        except Exception as exc:
            failures.append(f"{voice}: {exc}")
            print(f"[FALLO] {voice}: {exc}")
            continue
        duration = metrics["duration_sec"]
        rtf = round(synthesis_sec / duration, 3) if duration > 0 else None
        in_range = TARGET_MIN_SEC <= duration <= TARGET_MAX_SEC
        entry = {
            "voice": voice,
            "language": args.lang,
            "speed": args.speed,
            "synthesis_sec": round(synthesis_sec, 3),
            "rtf": rtf,
            "duration_in_target_range": in_range,
            **metrics,
        }
        results.append(entry)
        status = "OK" if in_range else "AVISO"
        print(
            f"[{status}] {voice}: {duration:.2f} s, {metrics['sample_rate']} Hz, "
            f"{metrics['channels']} canal(es), síntesis {synthesis_sec:.2f} s "
            f"(RTF {rtf}), pico {metrics['peak']}, RMS {metrics['rms']} -> {wav_path}"
        )
        if not in_range:
            print(
                f"       Aviso: duración fuera del rango objetivo "
                f"{TARGET_MIN_SEC:.0f}-{TARGET_MAX_SEC:.0f} s (speed={args.speed})."
            )

    report = {
        "tool": "test_kokoro_es.py",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "models_dir": str(models_dir),
        "model_file": model_path.name,
        "voices_file": voices_path.name,
        "onnx_active_providers": active_providers,
        "cpu_only": active_providers == ["CPUExecutionProvider"],
        "espeak_ng": espeak_info,
        "language": args.lang,
        "speed": args.speed,
        "test_script": {
            "chars": len(TEST_SCRIPT),
            "words": len(TEST_SCRIPT.split()),
            "target_duration_sec": [TARGET_MIN_SEC, TARGET_MAX_SEC],
        },
        "results": results,
        "failures": failures,
    }
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print()
    print(f"Informe: {report_path}")
    if failures:
        print("Fallos:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print(
        f"Verificación completada: {len(results)} WAV válidos a "
        f"{EXPECTED_SAMPLE_RATE} Hz generados en {out_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Entrypoint único del motor Laina Studio.

Se usa tanto en desarrollo como script de entrada del binario PyInstaller
(``laina-engine.exe``):

- ``laina-engine.exe --whisper-worker <request.json> <response.json>``
  delega directamente en ``engine.workers.whisper_worker.main(...)`` sin
  arrancar FastAPI/Uvicorn (el subproceso CUDA es efímero, ver ADR-004).
- En cualquier otro caso ejecuta ``engine.api.server.main()``.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

WHISPER_WORKER_FLAG = "--whisper-worker"


def _whisper_worker_args(args: Sequence[str]) -> list[str] | None:
    """Devuelve los argumentos tras ``--whisper-worker`` si el flag está presente."""
    for index, arg in enumerate(args):
        if arg == WHISPER_WORKER_FLAG:
            return list(args[index + 1 :])
    return None


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    worker_args = _whisper_worker_args(args)
    if worker_args is not None:
        from engine.workers import whisper_worker  # noqa: PLC0415

        return int(whisper_worker.main(worker_args))

    from engine.api import server  # noqa: PLC0415

    return int(server.main(args))


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["WHISPER_WORKER_FLAG", "main"]

"""Entrypoint ``python -m engine.api.server``.

- Exige ``LAINA_SESSION_TOKEN`` (código de salida != 0 si falta) salvo
  ``--generate-token`` (solo desarrollo manual; el token nunca se imprime).
- Enlaza exclusivamente ``127.0.0.1`` en el puerto configurado por
  ``LAINA_ENGINE_PORT`` (``0`` = puerto efímero del SO).
- Lee el puerto efectivo con ``getsockname()`` y anuncia por ``stdout`` una
  línea JSON::

      {"event":"engine.listening","host":"127.0.0.1","port":54321}

- Arranca ``uvicorn.Server`` reutilizando el socket ya enlazado (sin carrera
  TOCTOU) y conecta ``POST /shutdown`` con ``server.should_exit = True``.
"""

from __future__ import annotations

import argparse
import json
import secrets
import socket
import sys
from contextlib import suppress

import uvicorn
from pydantic import SecretStr

from engine.api.app import create_app
from engine.api.auth import get_session_token
from engine.config import Settings, get_settings

LOOPBACK_HOST = "127.0.0.1"
WHISPER_WORKER_FLAG = "--whisper-worker"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="engine.api.server",
        description="Servidor local FastAPI de Laina Studio (bind 127.0.0.1).",
    )
    parser.add_argument(
        "--generate-token",
        action="store_true",
        help="Genera un token de sesión aleatorio si LAINA_SESSION_TOKEN no está definido.",
    )
    return parser


def create_loopback_socket(port: int) -> socket.socket:
    """Crea un socket TCP enlazado exclusivamente a ``127.0.0.1:port``."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((LOOPBACK_HOST, int(port)))
        sock.listen(socket.SOMAXCONN)
    except OSError:
        sock.close()
        raise
    return sock


def format_listening_event(port: int) -> str:
    """Línea JSON que anuncia el puerto efectivo al proceso padre."""
    return json.dumps(
        {"event": "engine.listening", "host": LOOPBACK_HOST, "port": int(port)},
        separators=(",", ":"),
    )


def resolve_settings_with_token(
    settings: Settings,
    *,
    generate_token: bool,
) -> Settings | None:
    """Valida el token de sesión o lo genera con ``--generate-token``."""
    token = get_session_token(settings)
    if token:
        return settings
    if not generate_token:
        return None
    generated = secrets.token_urlsafe(32)
    return settings.model_copy(update={"laina_session_token": SecretStr(generated)})


def _dispatch_whisper_worker(args: list[str]) -> int | None:
    """Delega en el worker de transcripción si se invocó ``--whisper-worker``."""
    for index, arg in enumerate(args):
        if arg == WHISPER_WORKER_FLAG:
            from engine.workers import whisper_worker  # noqa: PLC0415

            return int(whisper_worker.main(args[index + 1 :]))
    return None


def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    worker_exit_code = _dispatch_whisper_worker(raw_args)
    if worker_exit_code is not None:
        return worker_exit_code

    args = build_arg_parser().parse_args(raw_args)
    settings = resolve_settings_with_token(
        get_settings(),
        generate_token=bool(args.generate_token),
    )
    if settings is None:
        print(
            "Error: LAINA_SESSION_TOKEN no está definido. "
            "Define la variable de entorno o usa --generate-token solo para desarrollo.",
            file=sys.stderr,
        )
        return 2

    try:
        sock = create_loopback_socket(settings.laina_engine_port)
    except OSError as exc:
        print(
            f"Error: no se pudo enlazar {LOOPBACK_HOST}:{settings.laina_engine_port}: {exc}",
            file=sys.stderr,
        )
        return 1

    port = int(sock.getsockname()[1])
    app = create_app(settings=settings)
    config = uvicorn.Config(
        app,
        host=LOOPBACK_HOST,
        port=port,
        log_level="warning",
        access_log=False,
        lifespan="on",
    )
    server = uvicorn.Server(config)

    def _request_shutdown() -> None:
        server.should_exit = True

    app.state.shutdown_hook = _request_shutdown

    print(format_listening_event(port), flush=True)
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        return 0
    finally:
        with suppress(OSError):
            sock.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "LOOPBACK_HOST",
    "WHISPER_WORKER_FLAG",
    "build_arg_parser",
    "create_loopback_socket",
    "format_listening_event",
    "main",
    "resolve_settings_with_token",
]

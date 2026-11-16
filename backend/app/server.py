"""Process entry point managed by the Electron main process.

Handshake protocol:
1. Electron spawns ``python -m app --data-dir <dir>`` with ``WORKFORGE_TOKEN`` in the
   environment and stdin/stdout/stderr as pipes.
2. The backend binds ``127.0.0.1:0`` (the OS picks a free port, so there is no race).
3. Once uvicorn is serving, the backend writes exactly one JSON line to stdout:
   ``{"event": "ready", "port": <int>, "pid": <int>, "version": "<str>"}``
4. Shutdown happens in one of three ways, from most to least graceful:
   * ``POST /api/v1/system/shutdown`` (authenticated)
   * stdin reaches EOF, meaning the parent died or closed the pipe (watchdog thread)
   * the parent force-kills the process tree after a timeout
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from app import __version__
from app.app_factory import create_app
from app.core.config import Settings
from app.core.logging import configure_logging

log = logging.getLogger("workforge.server")

FORCE_EXIT_AFTER_SECONDS = 10.0


class _ReadyServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, port: int) -> None:
        super().__init__(config)
        self._port = port

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            line = json.dumps({"event": "ready", "port": self._port, "pid": os.getpid(),
                               "version": __version__})
            sys.stdout.write(line + "\n")
            sys.stdout.flush()


def _request_exit(server: uvicorn.Server, reason: str) -> None:
    if server.should_exit:
        return
    log.info("Shutdown requested (%s)", reason)
    server.should_exit = True
    # Last resort: if graceful shutdown hangs (e.g. a stuck job), exit hard.
    t = threading.Timer(FORCE_EXIT_AFTER_SECONDS, lambda: os._exit(0))
    t.daemon = True
    t.start()


def _stdin_watchdog(server: uvicorn.Server) -> None:
    try:
        while sys.stdin.buffer.read(1024):
            pass
    except (OSError, ValueError):
        pass
    _request_exit(server, "stdin closed")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="workforge-backend")
    p.add_argument("--data-dir", required=True, type=Path)
    p.add_argument("--host", default="127.0.0.1", choices=["127.0.0.1"])
    p.add_argument("--port", default=0, type=int)
    p.add_argument("--no-stdin-watchdog", action="store_true",
                   help="Disable exit-on-stdin-EOF (for manual runs only)")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    token = os.environ.pop("WORKFORGE_TOKEN", "")
    if not token:
        sys.stderr.write("WORKFORGE_TOKEN environment variable is required\n")
        return 2
    data_dir = args.data_dir.resolve()
    settings = Settings(data_dir=data_dir, token=token)
    configure_logging(data_dir)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((args.host, args.port))
    sock.listen(128)
    port = sock.getsockname()[1]

    holder: dict[str, uvicorn.Server] = {}
    app = create_app(settings, request_shutdown=lambda: _request_exit(holder["server"], "api"))
    config = uvicorn.Config(app, log_config=None, access_log=False, lifespan="on",
                            timeout_graceful_shutdown=5)
    server = _ReadyServer(config, port)
    holder["server"] = server

    if not args.no_stdin_watchdog:
        threading.Thread(target=_stdin_watchdog, args=(server,), daemon=True,
                         name="stdin-watchdog").start()

    log.info("WorkForge backend %s starting on 127.0.0.1:%d (data dir %s)", __version__, port, data_dir)
    server.run(sockets=[sock])
    log.info("WorkForge backend stopped")
    # Uvicorn has completed graceful shutdown (lifespan + connections). Skip
    # interpreter finalization: the stdin watchdog daemon thread is blocked in a
    # read holding the stdin buffer lock, which makes CPython abort with
    # "_enter_buffered_busy" (0xC0000005 on Windows) during finalization.
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)

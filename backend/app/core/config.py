"""Runtime configuration for the backend process."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app import __version__


@dataclass(frozen=True)
class Settings:
    """Immutable settings resolved at process start.

    ``token`` authenticates every HTTP request. The Electron main process
    supplies it through the ``WORKFORGE_TOKEN`` environment variable. It is
    never written to disk or logs.
    """

    data_dir: Path
    token: str
    version: str = __version__
    allowed_hosts: tuple[str, ...] = field(default=("127.0.0.1", "localhost"))

    def __post_init__(self) -> None:
        if len(self.token) < 32:
            raise ValueError("WORKFORGE_TOKEN must be at least 32 characters")

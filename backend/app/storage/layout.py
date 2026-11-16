"""Data directory layout. This is the only place that maps IDs to filesystem paths.

::

    <data_dir>/
      catalog.sqlite
      projects/<project_id>/project.sqlite
      projects/<project_id>/{assets,exports,reports,reviews}/
      backups/
      trash/
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.errors import NotFoundError
from app.storage.ids import is_project_id

PROJECT_SUBDIRS: tuple[str, ...] = ("assets", "exports", "reports", "reviews")
PROJECT_DB_NAME = "project.sqlite"


@dataclass(frozen=True)
class DataLayout:
    data_dir: Path

    @property
    def catalog_db(self) -> Path:
        return self.data_dir / "catalog.sqlite"

    @property
    def projects_root(self) -> Path:
        return self.data_dir / "projects"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def trash_dir(self) -> Path:
        return self.data_dir / "trash"

    def ensure(self) -> None:
        for d in (self.data_dir, self.projects_root, self.backups_dir, self.trash_dir):
            d.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        """Return a project's folder. Raises NotFoundError for any malformed ID.

        The ID regex admits only ``prj_`` followed by 16 lowercase hex
        characters, so no separator, dot or drive letter can reach the path.
        The containment check is defence in depth.
        """
        if not is_project_id(project_id):
            raise NotFoundError("Project not found", details={"reason": "invalid_project_id"})
        path = self.projects_root / project_id
        if path.parent != self.projects_root:  # pragma: no cover - unreachable given the regex
            raise NotFoundError("Project not found")
        return path

    def project_db(self, project_id: str) -> Path:
        return self.project_dir(project_id) / PROJECT_DB_NAME

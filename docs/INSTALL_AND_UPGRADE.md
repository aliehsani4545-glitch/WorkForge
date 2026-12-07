# Install, uninstall, upgrade and data preservation

What WorkForge installs, where your data lives, and what happens to the data on upgrade, downgrade and uninstall.
Version 1.0.0 is a **private, deliberately unsigned** release; no code signing is planned for it
([RELEASE_PREREQUISITES.md](RELEASE_PREREQUISITES.md)). Swedish user guides: [sv/](sv/).

## Where things live

| What | Where | Who writes it |
|---|---|---|
| Program files | the portable folder, or `%LOCALAPPDATA%\Programs\WorkForge` once installed | the installer only |
| User data (catalog, projects, backups, settings) | `%APPDATA%\ultimate-workforge\data`, or `WORKFORGE_DATA_DIR` if set | WorkForge only |
| Attached workbooks and files | where you keep them. WorkForge stores a grant (path and hash) and reads the file; it never writes it | you |

Program files and user data are separate on purpose. No install, upgrade or uninstall route below touches the
data folder.

## Install

Three routes. All are per user and need no administrator rights.

1. **Portable** (tested): unzip or copy `WorkForge-<version>-win-x64-portable`, then start `WorkForge.exe`.
2. **Per-user installer** (the release route; tested on the development machine, 2026-12-07). In the portable
   folder, double-click `Install WorkForge.cmd`, or run:
   ```powershell
   powershell -ExecutionPolicy Bypass -File Install-WorkForge.ps1
   ```
   - It checks every file in `SHA256SUMS.txt` first and installs nothing if any check fails.
   - It refuses to run while WorkForge is running from the target folder.
   - It copies the folder to `%LOCALAPPDATA%\Programs\WorkForge` and adds Start Menu and desktop shortcuts.
   - It registers WorkForge under Settings > Apps > Installed apps (a per-user `HKCU` uninstall entry).
   - It writes `install-manifest.json`, which lists what it created and, on an upgrade, the previous version.
   - It refuses a target folder that exists without that manifest.
3. **Inno Setup installer** (written, **not built and not tested**): [scripts/installer/WorkForge.iss](../scripts/installer/WorkForge.iss).
   - It installs per user with a fixed `AppId`, a Start Menu entry and an uninstall entry under Settings > Apps.
   - It has no network component, auto-updater, service or PATH change.
   - Build it only on the release machine, from a portable folder whose files have all been signed. The
     build command is in the file header.

## Uninstall

- **Portable:** delete the folder.
- **Per-user installer:** Settings > Apps > Installed apps > WorkForge > Uninstall, or:
  ```powershell
  powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\WorkForge\Uninstall-WorkForge.ps1"
  ```
  It removes the shortcuts, the Settings > Apps entry and the program folder, and nothing else.
- **Inno Setup:** uninstall from Settings > Apps. The definition deliberately has no `[UninstallDelete]` entry, so
  it removes only the files it installed.

In every case the data folder stays. To remove your data as well, first make backups of anything you want to keep
(in WorkForge: open the project, then "Create backup"). Then delete `%APPDATA%\ultimate-workforge` yourself. That step is never
automatic.

## Upgrade

1. Close WorkForge.
2. Install the new version over the old one. The PowerShell installer replaces a folder that has its manifest. The
   Inno Setup installer uses the same `AppId`, removes the old `resources` folder, then copies the new one. A
   portable user replaces the folder.
3. Start WorkForge. Each database (the catalog and each project) is migrated **when it is first opened**:
   - **Migrations only append.** Step N upgrades schema N-1 to N. A released step is never edited or reordered;
     a schema change is always a new step. Each step runs in one `BEGIN IMMEDIATE` transaction together with its
     `PRAGMA user_version` bump, so a failed step leaves the database at the previous version.
   - **A copy is kept before the first change.** Before an existing database is migrated, WorkForge writes a
     consistent copy next to it, `project.sqlite.pre-migration-v<old version>.bak` (`catalog.sqlite...` for the
     catalog). It uses the SQLite online backup API, so committed data still in the WAL is included. The copy is
     written under a temporary name and renamed. It is never overwritten. If the copy cannot be written, the
     migration does not run. Project backups leave these files out. Delete them yourself once the new version
     works for you.
     Implemented in `app/storage/db.py` (`snapshot_before_migration`) and tested in
     `backend/tests/test_pre_migration_snapshot.py`.
   - Results, review packages and reports keep their stored versions. A result computed from inputs that have
     since changed is shown as stale; it is not recomputed silently.
4. **Recommended before every upgrade:** back up the projects you care about. A backup ZIP restores under any
   later version.

## Downgrade

An older WorkForge **refuses** to open a database whose schema is newer than it supports
(`database schema version N is newer than supported`), and it does not change that database. Restoring a backup
made by a newer version is refused for the same reason. To go back to an older version, use one of these:

- restore the `*.pre-migration-v<N>.bak` copy written by the upgrade (close WorkForge, then copy it over
  `project.sqlite`, after keeping the newer file aside), or
- restore a backup made with the older version.

Either way, work done after the upgrade is not in the older copy.

## What is verified and what is not

| Claim | Status |
|---|---|
| Portable start and the per-user PowerShell install and uninstall on the development machine | Verified (2026-12-01 and 2026-12-03, docs/PACKAGING.md) |
| Pre-migration copy, append-only migrations, rollback of a failed step, refusal of newer schemas | Unit-tested (`test_pre_migration_snapshot.py`, `test_storage.py`, `test_backup_restore.py`) |
| Same machine, two builds give identical bytes | Checked by `npm run check:reproducible` (result in RELEASE_AUDIT.md) |
| Inno Setup installer builds, installs, upgrades and uninstalls | **Not verified.** Not built: no Inno Setup here, and it would be unsigned |
| Upgrade of a real older install on a clean machine | **Not verified.** Needs the second-machine test |
| 1.0.0 installer: shortcuts, Settings > Apps entry, start from the desktop shortcut, upgrade 0.1.0 → 1.0.0 with data kept, uninstall through the registered entry with data kept, reinstall | Verified on the development machine, 2026-12-07 ([PRIVATE_RELEASE_HANDOFF.md](PRIVATE_RELEASE_HANDOFF.md)) |
| Code signing | **Deliberately not done** for the private release |

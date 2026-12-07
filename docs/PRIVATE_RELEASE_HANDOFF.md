# Private release handoff: WorkForge 1.0.0 (Windows 11, unsigned)

| | |
|---|---|
| Version | 1.0.0 |
| Built from | `add153f` (formerly `88bbbcd`): the code in the package. The docs were finalised in later commits on `main`. |
| Built | 2026-12-07, on the development machine (Windows 11 Home, Smart App Control **on**) |
| Package | `out/WorkForge-1.0.0-win-x64-portable/` (13,761 files at build time, 1,055 MB; Electron 45.3.3, Python 3.12.9) |
| Release folder | `release/WorkForge-Private-Windows/` (git-ignored, **not** published) |
| Installer | `WorkForge-1.0.0-private-win-x64.zip` → `Install WorkForge.cmd` (per user, PowerShell, no admin rights) |
| SHA-256 of the zip | `2356697fb111564ef9f9f260d8cca088ec584bb5d61b17ac8b25abec1f66ccd4` |
| Signing | **None, by decision.** No certificate, signing key or signing service; no store publication. |

## Contents of the release folder

| File | Content |
|---|---|
| `WorkForge-1.0.0-private-win-x64.zip` | The portable package with the installer scripts |
| `SHA256SUMS-release.txt` | SHA-256 of the zip |
| `VERSION.txt` | Version, commit, build date, components |
| `INSTALLATIONSGUIDE.md` | Swedish: install, Windows warnings, upgrade, uninstall |
| `KOM_IGANG.md` | Swedish: first steps and what each section does |
| `DATA_OCH_SAKERHETSKOPIERING.md` | Swedish: where data is stored, backup, restore, uninstalling without losing data |
| `TESTRAPPORT.md` | Swedish: final test report |

## How to install and start

1. Unzip, open `WorkForge-1.0.0-win-x64-portable`, and double-click `Install WorkForge.cmd`.
2. The installer then does the following:
   - checks every executable file against `SHA256SUMS.txt`;
   - installs to `%LOCALAPPDATA%\Programs\WorkForge`;
   - creates desktop and Start Menu shortcuts;
   - registers WorkForge under Settings > Apps.
3. Start WorkForge from the desktop shortcut **WorkForge**. Python, Node and a terminal are not needed.

## What was verified on the installed version (2026-12-07)

All of it ran on the real installed build in `%LOCALAPPDATA%\Programs\WorkForge`.

| Check | Result |
|---|---|
| Upgrade 0.1.0 → 1.0.0 with the installer, then start | OK. A project created in 0.1.0 was still listed and opened in 1.0.0. |
| Full e2e suite against the installed `WorkForge.exe` (`WF_APP_EXE`) | **22/22 passed** (5.4 min). The suite covers: create a project; attach a synthetic workbook (source hash unchanged); Workbook X-Ray; Data Studio; Rule Builder; Statistics; Graph Studio; Simulation; Optimization (proven optimal, trade-off curve); Scheduling (solve, validate, fairness); Comparison; Report Studio (save HTML); Review Center (export, import, verify); Model Studio; Settings persisting across a restart; offline workflow; no backend process left after quitting. |
| `scripts/verify-installed.mjs`, with a **copy** of the real data folder | 7/7 OK: version 1.0.0; OR-Tools and HiGHS both available; both existing projects found and opened; backup created; project survives a restart; backup restores as a marked copy; data survives a hard kill (integrity check on restore); a corrupt `.xlsx` gives a clear error and the app keeps working. |
| Start from the **desktop shortcut** with the real data folder | OK. The window ("Ultimate WorkForge") opened and responded. The bundled backend 1.0.0 started from `resources\python`. Network connections: 7, all on 127.0.0.1, **0 non-loopback**. |
| Close the app normally (WM_CLOSE) | OK. The backend log ends with "WorkForge backend stopped"; 0 processes left. |
| Uninstall through the registered Settings > Apps command | OK. Shortcuts, entry and program folder removed. The data folder's files (logs excluded) were **byte-identical** before and after (SHA-256 per file). |
| Reinstall 1.0.0 | OK. Installed, shortcuts and entry back, data folder intact. Left installed. |
| Release zip | Extracted to a fresh folder (16,023 files, identical count to `out/`). The installer's SHA256SUMS check passed on the extracted copy. |
| Real workbook (`.xlsm`, outside the repository) | SHA-256 `1ec4c162…8911139` unchanged before and after all testing. WorkForge works on copies only and never runs macros. |
| Windows Code Integrity log | **0** block or audit events (3033/3034/3076/3077) in the last 24 h, with Smart App Control **on** (enforcement). |

Note: the 16,023 files include 2,262 `__pycache__` files written when the packaging script test-started the bundled
backend. They are harmless, and they are not in `SHA256SUMS.txt`, which lists executables and scripts only.

## Tests and results (final code)

| Suite | Result |
|---|---|
| Backend | **1263 passed, 1 skipped, 0 failed** (594 s). Skipped: symlinks not permitted on this machine |
| Frontend (vitest) | 246 passed (34 files) |
| Desktop | 54 passed |
| Typecheck, `check:api-types` | clean; generated API types up to date |
| e2e, dev build | **22 passed** (4.4 min) |
| e2e, **installed** `WorkForge.exe` (`WF_APP_EXE`) | **22 passed** (5.4 min) |
| `scripts/verify-installed.mjs` (copy of the real data folder) | 7/7 checks OK |
| Release zip extracted and verified by the installer's SHA256SUMS check | OK |
| Real workbook SHA-256 before and after | unchanged |
| Full offline rerun (networking disconnected) | **not repeated for 1.0.0** (last: `bae5632` (formerly `0dd44a8`, see docs/HISTORY_REWRITE.md), 2026-12-04) |

## Windows warnings (unsigned build)

- The files have **no Mark of the Web** on this machine, because they were built locally. No SmartScreen prompt
  appeared, and Smart App Control (on) blocked nothing.
- On another machine, or if the zip is downloaded, **SmartScreen** may show "Windows protected your PC" with
  publisher *Unknown*. Check the zip's SHA-256 first, then choose *More info > Run anyway*.
- **Smart App Control** may block unsigned files outright; there is no override. Do **not** turn it off.
  Microsoft re-evaluates the reputation of unsigned files, so a file that loads today can be blocked later. That
  happened to OR-Tools 9.12 on 2026-12-03 (docs/ORTOOLS_DIAGNOSTIC.md). Optimization then falls back to HiGHS;
  Scheduling needs OR-Tools.

## Where data is stored

- `%APPDATA%\ultimate-workforge\data`, containing:
  - `catalog.sqlite`;
  - `projects\prj_*\project.sqlite`;
  - `backups\`;
  - `logs\`.
- The data is **not encrypted**.
- Program files are in `%LOCALAPPDATA%\Programs\WorkForge`; nothing user-specific is stored there.

## Backup

- **Per project:** open the project, go to the *Backups* tab and click **Create backup**. This writes a ZIP and
  a JSON file to `data\backups\`, with a consistent copy of the database even while the app runs.
- **Everything:** close WorkForge and copy `%APPDATA%\ultimate-workforge`.
- **Before this release,** the git history, the evidence and the data folder were copied to
  `%USERPROFILE%\Documents\WorkForge-backups\2026-12-07\`.

## Restore

- **In the app:** go to *Projects*, then the *Restore from a backup* panel, and click **Restore**.
  - Before restoring, WorkForge checks the hash, extracts safely and checks the database's integrity.
  - A restore never overwrites anything. If the project still exists, the restore becomes a copy marked
    "(restored …)".
- **Folder copy:** close WorkForge, move the current folder aside, and put the copy back.

## Upgrading without data loss

1. Make a backup (above).
2. Close WorkForge.
3. Run the new version's `Install WorkForge.cmd`. It replaces the program folder only.
4. Start WorkForge. A database is migrated only when it is opened, and a copy is written first:
   `*.pre-migration-v<N>.bak`.

Verified for 0.1.0 → 1.0.0. An older WorkForge refuses a newer database and does not change it.

## Uninstall

Go to Settings > Apps > Installed apps > WorkForge > Uninstall, or run `Uninstall-WorkForge.ps1` in the program
folder. User data is always kept.

## Limitations

- **Unsigned.** 335 of 387 PE files are unsigned, including `WorkForge.exe` (section *Windows warnings*).
- **The installer** is a PowerShell script started by a `.cmd`, not a setup `.exe`. The Inno Setup definition
  (`scripts/installer/WorkForge.iss`) was **not built**: Inno Setup is not installed, and a new unsigned setup
  executable would be exposed to the same Smart App Control risk. Installing needs no admin rights. The console
  window is visible while the installer runs.
- **Verified on this machine only.** There has been no test on a second Windows 11 machine.
- **Offline:** no new full offline run with networking disconnected was done for 1.0.0. The last one was on
  `bae5632` (formerly `0dd44a8`, see docs/HISTORY_REWRITE.md) (2026-12-04). Since then, the installed build's offline e2e test passed, and the shortcut start showed
  only loopback connections.
- **Data:** stored unencrypted.
- **Dependencies:** two advisories, protobuf and pyarrow, are kept in unused code paths
  (docs/PUBLIC_RELEASE_SECURITY_AUDIT.md §6).
- **Workbooks:** compatibility is shown for one real workbook and synthetic fixtures only. Formulas are never
  recalculated.
- **Not tested:** accessibility and testing with other users.
- **Local git refs:** other than `main` (other branches, `refs/original/`), they still contain the personal e-mail
  address in their commit metadata. Push only `main`; never run `git push --all` or `--mirror`
  (docs/HISTORY_REWRITE.md).

# Packaging

## What exists: a portable, unsigned Windows folder

```powershell
npm run package:portable     # build + assemble + verify the bundled backend starts
npm run smoke:portable       # launch WorkForge.exe, wait for the backend, create and list a project
```

Output: `out/WorkForge-<version>-win-x64-portable/` (git-ignored), about 1 GB and 13,600 files.

| Path | Content |
|---|---|
| `WorkForge.exe` | The Electron runtime from `node_modules/electron/dist`, renamed. Electron's npm `electron.exe` is **not** Authenticode-signed upstream, so `WorkForge.exe` is unsigned. |
| `resources/app/` | `package.json`, `desktop/dist` (main and preload bundles), `frontend/dist` (renderer). No source maps. |
| `resources/backend/app/` | The backend source, without tests or caches. |
| `resources/python/` | The CPython runtime the venv was created from, plus the venv's `site-packages` (without pip, setuptools or the test tools). |
| `SHA256SUMS.txt` | SHA-256 of every executable, DLL, extension module and script bundle. |
| `BUILD-INFO.json` | Version, Electron and Python versions, file count and size, `signed: false`, the installer kind. |
| `Install-WorkForge.ps1`, `Uninstall-WorkForge.ps1` | Optional per-user install (below). |

At start-up, `resolveLaunchCommand` (`desktop/electron/backend.ts`) picks `resources/backend/workforge-backend.exe` when one is present (a future frozen build). Otherwise it uses `resources/python/python.exe -E -s -m app`. The `-E` and `-s` flags ignore `PYTHON*` variables and the user's site-packages, so only the bundled packages are used. Unit tests cover both paths (`desktop/tests/launch-command.test.ts`).

The packaging script needs no network and downloads nothing. It copies what is already installed on the build machine.

## Verified (2026-12-01, this machine)

- `npm run package:portable`: 13,639 files, 1,045 MB. The bundled backend started from the portable folder with a clean environment and a temporary data folder, and printed its ready line.
- `npm run smoke:portable`: `WorkForge.exe` opened the window and the backend reached `ready`. Creating and listing a project worked through the real IPC bridge. The data folder was temporary (`WORKFORGE_DATA_DIR`), so the user's own data and running WorkForge instance were untouched.

## Per-user install (PowerShell, no admin rights)

```powershell
powershell -ExecutionPolicy Bypass -File Install-WorkForge.ps1     # from the portable folder
powershell -ExecutionPolicy Bypass -File Uninstall-WorkForge.ps1
```

The installer checks every file listed in `SHA256SUMS.txt` before it copies anything. It then copies the folder to `%LOCALAPPDATA%\Programs\WorkForge` and refuses a target folder that isn't a WorkForge install. It creates a Start Menu shortcut and writes `install-manifest.json`. The uninstaller removes only what the manifest lists. The data folder (`%APPDATA%\ultimate-workforge\data`) is never touched. Tested end to end on 2026-12-03: install, start from the shortcut, uninstall.

## Not done, and why

- **No MSI/NSIS installer.** No installer toolchain (electron-builder, electron-forge, WiX) is installed, and on this machine Smart App Control blocks newly downloaded unsigned tools. The PowerShell scripts above are the install path, and they are unsigned too.
- **No code signing.** There is no certificate and no `signtool` here. Measured on the package: 387 PE files, of which 52 are signed (CPython by the PSF, the VC++ runtime and D3D compiler by Microsoft) and 335 are unsigned. The unsigned files include `WorkForge.exe`, Electron's DLLs, and every binary in the scipy, scikit-learn, pandas, pyarrow, statsmodels, OR-Tools and numpy wheels. Smart App Control checks every image as it loads, so signing only the main executable is not enough. That is how OR-Tools 9.12 was blocked ([ORTOOLS_DIAGNOSTIC.md](ORTOOLS_DIAGNOSTIC.md)). Signing needs the publisher's own identity, through Microsoft Artifact Signing or an OV certificate on a hardware token. A self-signed certificate is not trusted. Requirements and costs are in section 4 of that document.
- **No frozen backend executable** (PyInstaller or Nuitka are not installed). The bundled interpreter plus source gives the same behaviour, at the cost of size.
- **Windows x64 only.** The script refuses other platforms.

## Releasing with signing (for the publisher)

1. Set up Microsoft Artifact Signing, or obtain an OV certificate on a hardware token.
2. Run `npm run package:portable`.
3. Sign `WorkForge.exe` and every unsigned `.exe`, `.dll` and `.pyd` with `signtool sign /fd SHA256 /tr <timestamp-url> /td SHA256`. Sign the `.ps1` scripts with `Set-AuthenticodeSignature`. Keep the existing PSF and Microsoft signatures.
4. Run `signtool verify /pa /all` on every PE file, and fail the release if any file is unsigned. Then regenerate `SHA256SUMS.txt` (the installer verifies it).
5. Optionally wrap the folder in an MSI/MSIX, and sign that as well.

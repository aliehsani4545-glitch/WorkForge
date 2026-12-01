# Packaging

## What exists: a portable, unsigned Windows folder

```powershell
npm run package:portable     # build + assemble + verify the bundled backend starts
npm run smoke:portable       # launch WorkForge.exe, wait for the backend, create and list a project
```

Output: `out/WorkForge-<version>-win-x64-portable/` (git-ignored), about 1 GB and 13,600 files.

| Path | Content |
|---|---|
| `WorkForge.exe` | The Electron runtime from `node_modules/electron/dist`, renamed. Electron's own Authenticode signature is unchanged. |
| `resources/app/` | `package.json`, `desktop/dist` (main and preload bundles), `frontend/dist` (renderer). No source maps. |
| `resources/backend/app/` | The backend source, without tests or caches. |
| `resources/python/` | The CPython runtime the venv was created from, plus the venv's `site-packages` (without pip, setuptools or the test tools). |
| `SHA256SUMS.txt` | SHA-256 of every executable, DLL, extension module and script bundle. |
| `BUILD-INFO.json` | Version, Electron and Python versions, file count and size, `signed: false`, `installer: false`. |

At start-up, `resolveLaunchCommand` (`desktop/electron/backend.ts`) picks `resources/backend/workforge-backend.exe` when one is present (a future frozen build). Otherwise it uses `resources/python/python.exe -E -s -m app`. The `-E` and `-s` flags ignore `PYTHON*` variables and the user's site-packages, so only the bundled packages are used. Unit tests cover both paths (`desktop/tests/launch-command.test.ts`).

The packaging script needs no network and downloads nothing. It copies what is already installed on the build machine.

## Verified (2026-12-01, this machine)

- `npm run package:portable`: 13,639 files, 1,045 MB. The bundled backend started from the portable folder with a clean environment and a temporary data folder, and printed its ready line.
- `npm run smoke:portable`: `WorkForge.exe` opened the window and the backend reached `ready`. Creating and listing a project worked through the real IPC bridge. The data folder was temporary (`WORKFORGE_DATA_DIR`), so the user's own data and running WorkForge instance were untouched.

## Not done, and why

- **No installer** (MSI, NSIS or Squirrel). No installer toolchain (electron-builder, electron-forge, WiX) is installed. On this machine, Smart App Control blocks newly downloaded unsigned tools, so none was added.
- **No code signing.** There is no code-signing certificate and no `signtool` here. The portable folder is therefore unsigned, except for Electron's and Python's own signatures on their unchanged binaries. Windows SmartScreen or Smart App Control may warn or block it on other machines. Signing needs an organisation's certificate (OV/EV, or Azure Trusted Signing) and must be done by the publisher. It cannot be faked or self-signed in a way Windows would trust.
- **No frozen backend executable** (PyInstaller or Nuitka are not installed). The bundled interpreter plus source gives the same behaviour, at the cost of size.
- **Windows x64 only.** The script refuses other platforms.

## Releasing with signing (for the publisher)

1. Obtain a code-signing certificate, or set up Azure Trusted Signing.
2. Run `npm run package:portable`.
3. Sign `WorkForge.exe` and every unsigned `.exe`, `.dll` and `.pyd` with `signtool sign /fd SHA256 /tr <timestamp-url> /td SHA256`, then regenerate `SHA256SUMS.txt`.
4. Optionally wrap the folder in an installer, and sign the installer as well.

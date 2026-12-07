# Release prerequisites (before public distribution)

> **Status, 2026-12-07.** Version 1.0.0 is released **privately and deliberately unsigned**, for the author's own
> machine only (docs/PRIVATE_RELEASE_HANDOFF.md). It was a decision not to sign it: no certificate, signing key or
> signing service is used, and nothing is published to a store. The source code is public on GitHub, but the
> installer is not offered as a public download. The sections below describe what a future **public binary
> distribution** would need. They are not plans for 1.0.0.

WorkForge is functionally complete and passes every suite on the development machine, online and offline
(docs/RELEASE_AUDIT.md). Three things must still be done before public distribution of binaries. None of them
can be done from this repository alone.

## 1. Code signing (required)

**Why.** Measured on the portable package: 387 PE files, 52 signed and **335 unsigned**. The unsigned files
include `WorkForge.exe` (Electron's npm binary is unsigned upstream), Electron's DLLs, and every native binary
in scipy, scikit-learn, pandas, pyarrow, statsmodels, OR-Tools and numpy. Windows Smart App Control checks
every image as it loads. Unsigned files run only while Microsoft's cloud reputation service accepts them. That
acceptance was withdrawn for OR-Tools 9.12 on 2026-12-03 (docs/ORTOOLS_DIAGNOSTIC.md).

**What is needed:**
1. **A publisher identity.** Either:
   - **Microsoft Artifact Signing** (formerly Trusted Signing). Organizations are eligible in the US, Canada,
     EU, UK, Australia, NZ, Japan, South Korea, Singapore, Switzerland, Norway and Israel; individuals only in
     the US and Canada. Validation takes 1–30 business days. Basic tier: 5,000 signatures/month. Look up the
     price in the Azure calculator. Microsoft calls this the preferred route for Smart App Control.
   - **An OV code-signing certificate.** The key must be on FIPS 140-2 L2 hardware (token or HSM) under the
     CA/B Forum rules since 2023-06-01. The maximum validity is 459 days. It costs from about USD 536/year
     (Sectigo, five-year option).
   - EV no longer gives instant SmartScreen reputation.
2. **Sign every unsigned `.exe`, `.dll` and `.pyd`:**
   `signtool sign /fd SHA256 /tr <timestamp-url> /td SHA256 <file>`
   - Also sign the PowerShell scripts with `Set-AuthenticodeSignature`.
   - Leave the existing PSF and Microsoft signatures as they are.
3. **Verify in the build:** run `signtool verify /pa /all` on every PE file. Fail the build if any file is
   unsigned. Then regenerate `SHA256SUMS.txt` (the installer checks it).
4. **Licensing:** all bundled components allow redistribution:
   - OR-Tools and pyarrow: Apache-2.0
   - numpy, scipy, pandas, scikit-learn, statsmodels: BSD
   - Electron: MIT
   - CPython: PSF

   Signing third-party binaries means vouching for them. Use the pinned `backend/requirements.lock` hashes, or
   build them from source, and ship the licence notices. The full declared-licence inventory is
   docs/THIRD_PARTY_LICENCES.md (`npm run licences`).

**Done when:** `signtool verify` passes on 387/387 files, and a clean Windows 11 machine with Smart App Control
on starts the app and runs Scheduling and Optimization solves with no Code Integrity event.

## 2. Installer (recommended)

**What exists:** `Install-WorkForge.ps1` / `Uninstall-WorkForge.ps1`. They verify `SHA256SUMS.txt`, install
per user into `%LOCALAPPDATA%\Programs\WorkForge`, create a Start Menu shortcut, and uninstall exactly what the
manifest records, keeping user data. Tested on this machine. They are unsigned and need
`-ExecutionPolicy Bypass`.

**What is missing:** a built, signed installer. An Inno Setup definition is written
(`scripts/installer/WorkForge.iss`) but not built: Inno Setup is not installed here, and signed tools are
required on a Smart App Control machine. Upgrade and data-preservation rules: docs/INSTALL_AND_UPGRADE.md.

The installer must:
- install per user, without admin rights;
- add Start Menu and uninstall entries;
- never touch `%APPDATA%\ultimate-workforge\data`;
- keep the data on uninstall;
- install no network component and no auto-updater, unless that is decided separately.

**Done when:** the signed installer installs, starts, upgrades over an older version and uninstalls on a clean
machine, and the user's data folder is unchanged.

## 3. Test on a second Windows 11 machine (required)

**Why.** Everything was verified on one development laptop only. There is no remote, CI runner, Windows
Sandbox or Hyper-V here. A GitHub-hosted Windows runner (Windows Server) lacks Smart App Control, so it cannot
replace this test.

**Machine:** a clean Windows 11 (Home or Pro) machine with Smart App Control **on**. It must have no Python,
Node or development tools, and a fresh user profile.

**Steps:**
1. Copy the (signed) package. Check `SHA256SUMS.txt`. Run the installer, or start `WorkForge.exe` directly.
2. Note any SmartScreen or Smart App Control prompt. Check the Code Integrity log
   (`Microsoft-Windows-CodeIntegrity/Operational`, events 3033/3077).
3. On the Dashboard, check that OR-Tools and HiGHS (SciPy) are both "available".
4. Run every section once with the built-in examples:
   - attach and inspect a workbook, then X-Ray it;
   - run Data Studio, Rule Builder and Statistics;
   - solve in Simulation, Optimization and Scheduling;
   - build a graph;
   - run a comparison and save a report;
   - run a Model Studio workflow;
   - do a Review Center export and import;
   - save Settings, then make a backup and restore it.
5. Repeat step 4 with networking off.
6. Uninstall, and confirm the data folder is kept.

**Done when:** every step passes, no Code Integrity block occurs, and the results are recorded next to
docs/evidence/.

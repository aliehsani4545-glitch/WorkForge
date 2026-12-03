# Per-user installer for the portable WorkForge build. Unsigned script; no administrator rights; no network.
#
#   powershell -ExecutionPolicy Bypass -File Install-WorkForge.ps1 [-Target <dir>] [-StartMenuDir <dir>] [-NoShortcut]
#
# Run from the portable folder (this script sits next to WorkForge.exe). It verifies every file listed in
# SHA256SUMS.txt, copies the folder to the target (default %LOCALAPPDATA%\Programs\WorkForge), adds a Start Menu
# shortcut, and writes install-manifest.json listing exactly what it created, which Uninstall-WorkForge.ps1
# removes. User data (%APPDATA%\ultimate-workforge\data) is never touched.
param(
  [string] $Target = (Join-Path $env:LOCALAPPDATA 'Programs\WorkForge'),
  [string] $StartMenuDir = (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'),
  [switch] $NoShortcut
)
$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot
if (-not (Test-Path (Join-Path $source 'WorkForge.exe'))) { throw "WorkForge.exe not found next to this script ($source)." }
$sums = Join-Path $source 'SHA256SUMS.txt'
if (-not (Test-Path $sums)) { throw 'SHA256SUMS.txt is missing; refusing to install an unverifiable build.' }

Write-Host 'Verifying files against SHA256SUMS.txt ...'
$bad = @()
foreach ($line in Get-Content $sums) {
  if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { continue }
  $p = Join-Path $source ($Matches[2] -replace '/', '\')
  if (-not (Test-Path $p) -or (Get-FileHash $p -Algorithm SHA256).Hash.ToLower() -ne $Matches[1]) { $bad += $Matches[2] }
}
if ($bad.Count) { throw "Verification failed for $($bad.Count) file(s), e.g. $($bad[0]). Not installed." }

$marker = Join-Path $Target 'install-manifest.json'
if (Test-Path $Target) {
  if (-not (Test-Path $marker)) { throw "$Target exists and is not a WorkForge installation; choose another -Target." }
  Write-Host "Replacing the existing installation in $Target"
  Remove-Item -LiteralPath $Target -Recurse -Force
}
Write-Host "Copying to $Target ..."
New-Item -ItemType Directory -Force $Target | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $Target -Recurse -Force

$created = [ordered]@{ product = 'WorkForge'; installed_at = (Get-Date).ToString('o'); target = $Target; shortcut = $null
  version = (Get-Content (Join-Path $source 'BUILD-INFO.json') -Raw | ConvertFrom-Json).version }
if (-not $NoShortcut) {
  New-Item -ItemType Directory -Force $StartMenuDir | Out-Null
  $lnk = Join-Path $StartMenuDir 'WorkForge.lnk'
  $sh = New-Object -ComObject WScript.Shell
  $s = $sh.CreateShortcut($lnk)
  $s.TargetPath = Join-Path $Target 'WorkForge.exe'
  $s.WorkingDirectory = $Target
  $s.Description = 'WorkForge (local, offline analysis)'
  $s.Save()
  $created.shortcut = $lnk
}
$created | ConvertTo-Json | Set-Content -Encoding utf8 $marker
Write-Host "Installed WorkForge $($created.version) to $Target"
if ($created.shortcut) { Write-Host "Start Menu shortcut: $($created.shortcut)" }
Write-Host 'This build is not code-signed; Windows SmartScreen or Smart App Control may warn or block it.'

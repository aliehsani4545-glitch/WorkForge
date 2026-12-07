# Per-user installer for the portable WorkForge build. Unsigned script; no administrator rights; no network.
#
#   powershell -ExecutionPolicy Bypass -File Install-WorkForge.ps1 [-Target <dir>] [-StartMenuDir <dir>]
#       [-DesktopDir <dir>] [-NoShortcut] [-NoDesktopShortcut] [-NoUninstallEntry]
#   (or double-click "Install WorkForge.cmd" next to this script)
#
# Run from the portable folder (this script sits next to WorkForge.exe). It:
#   1. verifies every file listed in SHA256SUMS.txt (nothing is installed if one fails);
#   2. refuses to replace a running installation, or a folder that is not a WorkForge installation;
#   3. copies the folder to the target (default %LOCALAPPDATA%\Programs\WorkForge); an existing installation is
#      replaced, which is how an upgrade works;
#   4. adds Start Menu and desktop shortcuts;
#   5. registers a per-user entry under HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkForge, so the
#      app appears in Settings > Apps and can be uninstalled there (this is the standard per-user app registration;
#      no other registry key is written);
#   6. writes install-manifest.json listing exactly what it created, which Uninstall-WorkForge.ps1 removes.
# User data (%APPDATA%\ultimate-workforge\data) is never read, written or removed by the installer.
param(
  [string] $Target = (Join-Path $env:LOCALAPPDATA 'Programs\WorkForge'),
  [string] $StartMenuDir = (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'),
  [string] $DesktopDir = [Environment]::GetFolderPath('Desktop'),
  [switch] $NoShortcut,
  [switch] $NoDesktopShortcut,
  [switch] $NoUninstallEntry
)
$ErrorActionPreference = 'Stop'
$UninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkForge'
$source = $PSScriptRoot
if (-not (Test-Path (Join-Path $source 'WorkForge.exe'))) { throw "WorkForge.exe not found next to this script ($source)." }
$sums = Join-Path $source 'SHA256SUMS.txt'
if (-not (Test-Path $sums)) { throw 'SHA256SUMS.txt is missing; refusing to install an unverifiable build.' }
$info = Get-Content (Join-Path $source 'BUILD-INFO.json') -Raw | ConvertFrom-Json

Write-Host "WorkForge $($info.version) - per-user installation (unsigned private build)"
Write-Host 'Verifying files against SHA256SUMS.txt ...'
$bad = @()
foreach ($line in Get-Content $sums) {
  if ($line -notmatch '^([0-9a-f]{64})  (.+)$') { continue }
  $p = Join-Path $source ($Matches[2] -replace '/', '\')
  if (-not (Test-Path $p) -or (Get-FileHash $p -Algorithm SHA256).Hash.ToLower() -ne $Matches[1]) { $bad += $Matches[2] }
}
if ($bad.Count) { throw "Verification failed for $($bad.Count) file(s), e.g. $($bad[0]). Not installed." }

$marker = Join-Path $Target 'install-manifest.json'
$previous = $null
if (Test-Path $Target) {
  if (-not (Test-Path $marker)) { throw "$Target exists and is not a WorkForge installation; choose another -Target." }
  $full = (Resolve-Path $Target).Path
  if (Get-Process -Name WorkForge -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($full) }) {
    throw 'WorkForge is running from the installation folder; close it first. Nothing was changed.'
  }
  $previous = (Get-Content $marker -Raw | ConvertFrom-Json).version
  Write-Host "Replacing the installed version $previous in $Target (your data folder is not touched)"
  Remove-Item -LiteralPath $Target -Recurse -Force
}
Write-Host "Copying to $Target ..."
New-Item -ItemType Directory -Force $Target | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $Target -Recurse -Force
Remove-Item -LiteralPath (Join-Path $Target 'Install WorkForge.cmd') -Force -ErrorAction SilentlyContinue

$exe = Join-Path $Target 'WorkForge.exe'
$created = [ordered]@{ product = 'WorkForge'; installed_at = (Get-Date).ToString('o'); target = $Target
  version = $info.version; previous_version = $previous; shortcut = $null; desktop_shortcut = $null; uninstall_key = $null }

function New-WorkForgeShortcut([string] $dir) {
  New-Item -ItemType Directory -Force $dir | Out-Null
  $lnk = Join-Path $dir 'WorkForge.lnk'
  $s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
  $s.TargetPath = $exe
  $s.WorkingDirectory = $Target
  $s.IconLocation = "$exe,0"
  $s.Description = 'WorkForge - local, offline analysis'
  $s.Save()
  return $lnk
}
if (-not $NoShortcut) { $created.shortcut = New-WorkForgeShortcut $StartMenuDir }
if (-not $NoDesktopShortcut -and $DesktopDir) { $created.desktop_shortcut = New-WorkForgeShortcut $DesktopDir }

if (-not $NoUninstallEntry) {
  $uninstaller = Join-Path $Target 'Uninstall-WorkForge.ps1'
  $kb = [int]((Get-ChildItem -LiteralPath $Target -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
  New-Item -Path $UninstallKey -Force | Out-Null
  $values = [ordered]@{
    DisplayName = 'WorkForge'; DisplayVersion = [string]$info.version; Publisher = 'WorkForge (private build, unsigned)'
    InstallLocation = $Target; DisplayIcon = "$exe,0"; InstallDate = (Get-Date).ToString('yyyyMMdd')
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstaller`""
    QuietUninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$uninstaller`" -Quiet"
    Comments = 'Local analysis app. Uninstalling keeps your data in %APPDATA%\ultimate-workforge\data.'
  }
  foreach ($k in $values.Keys) { New-ItemProperty -Path $UninstallKey -Name $k -Value $values[$k] -PropertyType String -Force | Out-Null }
  foreach ($k in 'NoModify', 'NoRepair') { New-ItemProperty -Path $UninstallKey -Name $k -Value 1 -PropertyType DWord -Force | Out-Null }
  New-ItemProperty -Path $UninstallKey -Name EstimatedSize -Value $kb -PropertyType DWord -Force | Out-Null
  $created.uninstall_key = $UninstallKey
}

$created | ConvertTo-Json | Set-Content -Encoding utf8 $marker
if ($previous) { Write-Host "Upgraded WorkForge $previous -> $($created.version) in $Target" }
else { Write-Host "Installed WorkForge $($created.version) to $Target" }
if ($created.shortcut) { Write-Host "Start Menu shortcut: $($created.shortcut)" }
if ($created.desktop_shortcut) { Write-Host "Desktop shortcut: $($created.desktop_shortcut)" }
if ($created.uninstall_key) { Write-Host 'Listed in Settings > Apps > Installed apps as "WorkForge".' }
Write-Host 'Your projects stay in %APPDATA%\ultimate-workforge\data (kept on upgrade and uninstall).'
Write-Host 'This build is not code-signed; Windows SmartScreen or Smart App Control may warn or block it.'

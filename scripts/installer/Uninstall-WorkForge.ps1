# Removes a WorkForge installation made by Install-WorkForge.ps1: exactly what its install-manifest.json records
# (the installed folder, the Start Menu and desktop shortcuts, and the per-user Settings > Apps entry).
# User data (%APPDATA%\ultimate-workforge\data) is kept.
#
#   powershell -ExecutionPolicy Bypass -File Uninstall-WorkForge.ps1 [-Target <dir>] [-Quiet]
#   (Settings > Apps > WorkForge > Uninstall runs this script)
param([string] $Target = '', [switch] $Quiet)
$ErrorActionPreference = 'Stop'
if (-not $Target) {
  # Run from inside the installation (Settings > Apps): the folder this script is in; otherwise the default.
  $Target = if (Test-Path (Join-Path $PSScriptRoot 'install-manifest.json')) { $PSScriptRoot }
            else { Join-Path $env:LOCALAPPDATA 'Programs\WorkForge' }
}
Set-Location $env:TEMP  # never keep the folder being removed as the current directory
function Stop-WithMessage([string] $msg) {
  Write-Host $msg
  if (-not $Quiet) { Start-Sleep -Seconds 8 }
  exit 1
}
$marker = Join-Path $Target 'install-manifest.json'
if (-not (Test-Path $marker)) { Stop-WithMessage "No WorkForge installation found in $Target (install-manifest.json missing). Nothing removed." }
$m = Get-Content $marker -Raw | ConvertFrom-Json
$full = (Resolve-Path $Target).Path
if ($m.product -ne 'WorkForge' -or ((Resolve-Path $m.target).Path -ne $full)) { Stop-WithMessage 'The manifest does not describe this folder. Nothing removed.' }
if (Get-Process -Name WorkForge -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($full) }) {
  Stop-WithMessage 'WorkForge is running from this folder; close it first. Nothing removed.'
}
foreach ($lnk in @($m.shortcut, $m.desktop_shortcut)) {
  if ($lnk -and (Test-Path -LiteralPath $lnk)) { Remove-Item -LiteralPath $lnk -Force; Write-Host "Removed $lnk" }
}
if ($m.uninstall_key -and (Test-Path $m.uninstall_key)) {
  $loc = (Get-ItemProperty -Path $m.uninstall_key -ErrorAction SilentlyContinue).InstallLocation
  if ($loc -and (Test-Path $loc) -and ((Resolve-Path $loc).Path -eq $full)) {
    Remove-Item -Path $m.uninstall_key -Recurse -Force
    Write-Host 'Removed the Settings > Apps entry'
  }
}
Remove-Item -LiteralPath $Target -Recurse -Force
Write-Host "Removed $Target. Your data in %APPDATA%\ultimate-workforge\data was kept."
if (-not $Quiet) { Start-Sleep -Seconds 4 }

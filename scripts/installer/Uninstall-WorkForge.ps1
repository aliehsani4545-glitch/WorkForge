# Removes a WorkForge installation made by Install-WorkForge.ps1: exactly the installed folder and the Start Menu
# shortcut recorded in its install-manifest.json. User data (%APPDATA%\ultimate-workforge\data) is kept.
#
#   powershell -ExecutionPolicy Bypass -File Uninstall-WorkForge.ps1 [-Target <dir>]
param([string] $Target = (Join-Path $env:LOCALAPPDATA 'Programs\WorkForge'))
$ErrorActionPreference = 'Stop'
$marker = Join-Path $Target 'install-manifest.json'
if (-not (Test-Path $marker)) { throw "No WorkForge installation found in $Target (install-manifest.json missing). Nothing removed." }
$m = Get-Content $marker -Raw | ConvertFrom-Json
if ($m.product -ne 'WorkForge' -or ((Resolve-Path $m.target).Path -ne (Resolve-Path $Target).Path)) { throw 'The manifest does not describe this folder. Nothing removed.' }
if (Get-Process -Name WorkForge -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith((Resolve-Path $Target).Path) }) {
  throw 'WorkForge is running from this folder; close it first. Nothing removed.'
}
if ($m.shortcut -and (Test-Path $m.shortcut)) { Remove-Item -LiteralPath $m.shortcut -Force; Write-Host "Removed $($m.shortcut)" }
Remove-Item -LiteralPath $Target -Recurse -Force
Write-Host "Removed $Target. Your data in %APPDATA%\ultimate-workforge\data was kept."

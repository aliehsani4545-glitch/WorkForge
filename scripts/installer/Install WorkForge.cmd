@echo off
rem Installs WorkForge for this Windows user (no administrator rights, no network). Unsigned private build.
rem ExecutionPolicy Bypass applies to this one PowerShell process only; no system setting is changed.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-WorkForge.ps1" %*
echo.
pause

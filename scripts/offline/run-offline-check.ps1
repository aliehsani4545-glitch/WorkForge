# Milestone P6: run WorkForge's test suites with outbound networking unavailable and record the evidence.
#
#   powershell -ExecutionPolicy Bypass -File scripts\offline\run-offline-check.ps1 [-OutDir <dir>] [-AllowOnline] [-Only desktop_tests,e2e_tests]
#
# 1. Records the network state: adapter status, default routes, and probes (a DNS lookup and TCP connects
#    to two public addresses with a 3 s timeout). Without -AllowOnline it stops if any probe succeeds,
#    so the run really is offline. It changes no system setting: make the network unavailable yourself
#    first (for example disconnect Wi-Fi/Ethernet or turn on airplane mode). With -WaitForOfflineMinutes N
#    it waits up to N minutes for the network to become unavailable before it starts.
# 2. Starts monitor.ps1 on this process tree (every process the suites start is watched).
# 3. Runs the backend tests, frontend and desktop unit tests, and the Electron end-to-end tests
#    (including e2e/offline.e2e.ts, the whole desktop workflow).
# 4. Writes summary.json: exit codes, durations, and every non-loopback connection the monitor saw.
param(
  [string] $OutDir = (Join-Path $env:TEMP ("wf-offline-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))),
  [switch] $AllowOnline,
  [int] $WaitForOfflineMinutes = 0,
  [string[]] $Only = @('backend_tests', 'frontend_tests', 'desktop_tests', 'e2e_tests')
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
New-Item -ItemType Directory -Force $OutDir | Out-Null
$OutDir = (Resolve-Path $OutDir).Path  # a relative -OutDir must not move when the suites change directory
$summary = [ordered]@{ started = (Get-Date).ToString('o'); out_dir = $OutDir; machine = [ordered]@{
  os = (Get-CimInstance Win32_OperatingSystem).Caption; cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
  logical_processors = [Environment]::ProcessorCount } }

function Test-Tcp([string] $address, [int] $port) {
  $c = New-Object System.Net.Sockets.TcpClient
  try {
    $t = $c.ConnectAsync($address, $port)
    if ($t.Wait(3000) -and $c.Connected) { return 'connected' }
    return 'no connection (timeout)'
  } catch { return 'no connection: ' + $_.Exception.InnerException.Message } finally { $c.Dispose() }
}

function Get-NetworkState {
  $dns = try { [void][System.Net.Dns]::GetHostAddresses('example.com'); 'resolved' } catch { 'failed: ' + $_.Exception.InnerException.Message }
  [ordered]@{
    at = (Get-Date).ToString('o')
    adapters = @(Get-NetAdapter | ForEach-Object { [ordered]@{ name = $_.Name; description = $_.InterfaceDescription; status = "$($_.Status)" } })
    default_routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -ErrorAction SilentlyContinue | ForEach-Object { "$($_.DestinationPrefix) via $($_.NextHop) ($($_.InterfaceAlias))" })
    dns_example_com = $dns
    tcp_1_1_1_1_443 = Test-Tcp '1.1.1.1' 443
    tcp_8_8_8_8_53 = Test-Tcp '8.8.8.8' 53
  }
}

function Test-Online($state) {
  $state.dns_example_com -eq 'resolved' -or $state.tcp_1_1_1_1_443 -eq 'connected' -or $state.tcp_8_8_8_8_53 -eq 'connected'
}

# -WaitForOfflineMinutes: wait (probing every 10 s) until the user has made the network unavailable.
$summary.network_before = Get-NetworkState
$deadline = (Get-Date).AddMinutes($WaitForOfflineMinutes)
while ((Test-Online $summary.network_before) -and (Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 10
  $summary.network_before = Get-NetworkState
}
$online = Test-Online $summary.network_before
$summary.outbound_available = $online
if ($online -and -not $AllowOnline) {
  $summary | ConvertTo-Json -Depth 6 | Out-File (Join-Path $OutDir 'summary.json') -Encoding utf8
  Write-Host "Outbound networking is available (see $OutDir\summary.json). Make it unavailable first, or pass -AllowOnline."
  exit 2
}

$stop = Join-Path $OutDir 'monitor.stop'
$connLog = Join-Path $OutDir 'connections.jsonl'
$monitor = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
  (Join-Path $PSScriptRoot 'monitor.ps1'), '-RootPid', $PID, '-Out', $connLog, '-StopFile', $stop, '-PathPrefix', "`"$repo`"")
Start-Sleep -Seconds 2

$npm = (Get-Command npm.cmd).Source
$steps = @(
  @{ name = 'backend_tests'; dir = 'backend'; exe = (Join-Path $repo 'backend\.venv\Scripts\python.exe'); args = @('-m', 'pytest', '-p', 'no:cacheprovider') },
  @{ name = 'frontend_tests'; dir = '.'; exe = $npm; args = @('run', 'test:frontend') },
  @{ name = 'desktop_tests'; dir = '.'; exe = $npm; args = @('run', 'test:desktop') },
  @{ name = 'e2e_tests'; dir = '.'; exe = $npm; args = @('run', 'test:e2e') }
)
$Only = @($Only | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim() })
$steps = @($steps | Where-Object { $Only -contains $_.name })
$env:WF_OFFLINE_REPORT = Join-Path $OutDir 'offline_e2e_report.json'
$results = @()
foreach ($s in $steps) {
  $log = Join-Path $OutDir "$($s.name).log"
  $t = Get-Date
  Push-Location (Join-Path $repo $s.dir)
  try {
    # A generated batch file: PowerShell 5.1 turns native stderr into errors and mangles quoted arguments.
    $bat = Join-Path $OutDir "$($s.name).cmd"
    Set-Content -Path $bat -Encoding ascii -Value @('@echo off', "cd /d `"$(Join-Path $repo $s.dir)`"",
      "call `"$($s.exe)`" $($s.args -join ' ') > `"$log`" 2>&1", 'exit /b %errorlevel%')
    cmd.exe /d /c $bat
    $code = $LASTEXITCODE
  } finally { Pop-Location }
  $results += [ordered]@{ step = $s.name; command = "$($s.exe) $($s.args -join ' ')"; exit_code = $code
    seconds = [math]::Round(((Get-Date) - $t).TotalSeconds, 1); tail = @(Get-Content $log -Tail 6 | ForEach-Object { "$_" }) }
  Write-Host ("{0}: exit {1} in {2:n1} s" -f $s.name, $code, ((Get-Date) - $t).TotalSeconds)
}
$summary.steps = $results

New-Item -ItemType File $stop | Out-Null
$monitor.WaitForExit(30000) | Out-Null
$records = @(Get-Content $connLog -Encoding utf8 | ForEach-Object { $_ | ConvertFrom-Json })
$loopback = '^(127\.|::1$|0\.0\.0\.0$|::$|::ffff:127\.)'
$summary.monitor = [ordered]@{
  processes_watched = @($records | Where-Object { $_.event -eq 'process' }).Count
  tcp_connections_seen = @($records | Where-Object { $_.event -eq 'tcp' }).Count
  non_loopback_tcp = @($records | Where-Object { $_.event -eq 'tcp' -and $_.remote_address -notmatch $loopback })
  udp_endpoints = @($records | Where-Object { $_.event -eq 'udp' })
  samples = ($records | Where-Object { $_.event -eq 'stop' }).samples
}
$summary.network_after = Get-NetworkState
$summary.finished = (Get-Date).ToString('o')
$summary | ConvertTo-Json -Depth 6 | Out-File (Join-Path $OutDir 'summary.json') -Encoding utf8
Write-Host "Non-loopback TCP connections: $($summary.monitor.non_loopback_tcp.Count). UDP endpoints: $($summary.monitor.udp_endpoints.Count)."
Write-Host "Summary: $OutDir\summary.json"
if (@($results | Where-Object { $_.exit_code -ne 0 }).Count -gt 0 -or $summary.monitor.non_loopback_tcp.Count -gt 0) { exit 1 }
exit 0

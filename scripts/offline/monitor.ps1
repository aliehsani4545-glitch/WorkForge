# Records every TCP connection and UDP endpoint owned by a process tree (milestone P6 offline check).
#
# Watches all descendants of -RootPid (the harness), and every process whose executable is under -PathPrefix
# (the repository: Electron, the backend venv), refreshing the tree every second and sampling
# connections every -IntervalMs. Writes one JSON line per newly seen (pid, local, remote, state) to -Out.
# Stops when -StopFile exists. Read-only: it changes no system setting.
param(
  [Parameter(Mandatory)] [int] $RootPid,
  [Parameter(Mandatory)] [string] $Out,
  [Parameter(Mandatory)] [string] $StopFile,
  [int] $IntervalMs = 200,
  [string] $PathPrefix = ''
)
$ErrorActionPreference = 'SilentlyContinue'
$seen = @{}
$names = @{}
$watched = @{}
$lastTree = [datetime]::MinValue
$samples = 0

function Write-Record($obj) {
  ($obj | ConvertTo-Json -Compress) | Out-File -FilePath $Out -Append -Encoding utf8
}

Write-Record @{ event = 'start'; root = $RootPid; at = (Get-Date).ToString('o') }
while (-not (Test-Path $StopFile)) {
  if (((Get-Date) - $lastTree).TotalMilliseconds -ge 1000) {
    $procs = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, ExecutablePath
    $children = @{}
    foreach ($p in $procs) {
      $k = [int]$p.ParentProcessId
      if (-not $children.ContainsKey($k)) { $children[$k] = New-Object System.Collections.ArrayList }
      [void]$children[$k].Add($p)
      $names[[int]$p.ProcessId] = $p.Name
    }
    $stack = New-Object System.Collections.Stack
    $stack.Push($RootPid)
    $visited = @{}
    $now = @{}
    if ($PathPrefix) {
      foreach ($p in $procs) { if ($p.ExecutablePath -and $p.ExecutablePath.StartsWith($PathPrefix, [StringComparison]::OrdinalIgnoreCase)) { $stack.Push([int]$p.ProcessId) } }
    }
    while ($stack.Count -gt 0) {
      $id = [int]$stack.Pop()
      if ($visited.ContainsKey($id)) { continue }
      $visited[$id] = $true
      $now[$id] = $true
      if ($children.ContainsKey($id)) { foreach ($c in $children[$id]) { $stack.Push([int]$c.ProcessId) } }
    }
    foreach ($id in $now.Keys) {
      if (-not $watched.ContainsKey($id)) {
        $watched[$id] = $names[$id]
        Write-Record @{ event = 'process'; pid = $id; name = $names[$id]; at = (Get-Date).ToString('o') }
      }
    }
    $lastTree = Get-Date
  }
  $samples++
  foreach ($c in (Get-NetTCPConnection)) {
    $id = [int]$c.OwningProcess
    if (-not $watched.ContainsKey($id)) { continue }
    $key = "tcp|$id|$($c.LocalAddress):$($c.LocalPort)|$($c.RemoteAddress):$($c.RemotePort)|$($c.State)"
    if ($seen.ContainsKey($key)) { continue }
    $seen[$key] = $true
    Write-Record @{ event = 'tcp'; pid = $id; name = $watched[$id]; local = "$($c.LocalAddress):$($c.LocalPort)";
      remote = "$($c.RemoteAddress):$($c.RemotePort)"; remote_address = "$($c.RemoteAddress)"; state = "$($c.State)"; at = (Get-Date).ToString('o') }
  }
  foreach ($u in (Get-NetUDPEndpoint)) {
    $id = [int]$u.OwningProcess
    if (-not $watched.ContainsKey($id)) { continue }
    $key = "udp|$id|$($u.LocalAddress):$($u.LocalPort)"
    if ($seen.ContainsKey($key)) { continue }
    $seen[$key] = $true
    Write-Record @{ event = 'udp'; pid = $id; name = $watched[$id]; local = "$($u.LocalAddress):$($u.LocalPort)"; local_address = "$($u.LocalAddress)"; at = (Get-Date).ToString('o') }
  }
  Start-Sleep -Milliseconds $IntervalMs
}
Write-Record @{ event = 'stop'; samples = $samples; processes = $watched.Count; at = (Get-Date).ToString('o') }

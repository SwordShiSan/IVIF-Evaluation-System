param(
  [ValidateSet('Start', 'Stop', 'Status')]
  [string]$Action = 'Start',
  [string]$SshConfigFile = "$env:USERPROFILE\.ssh\config"
)

$ErrorActionPreference = 'Stop'
$ssh = (Get-Command ssh.exe -ErrorAction Stop).Source
$sshConfig = (Resolve-Path -LiteralPath $SshConfigFile -ErrorAction Stop).Path
$stateRoot = Join-Path $PSScriptRoot '.runtime\tunnels'
New-Item -ItemType Directory -Path $stateRoot -Force | Out-Null

$tunnels = @(
  @{ Node = '10358'; Alias = '10358'; Local = 18080; Remote = 18080 },
  @{ Node = '10343'; Alias = '10343'; Local = 18081; Remote = 18080 },
  @{ Node = '10354'; Alias = '10354'; Local = 18082; Remote = 18081 }
)

function Get-OwnedTunnelProcess($entry) {
  $pidFile = Join-Path $stateRoot ($entry.Node + '.pid')
  if (-not (Test-Path -LiteralPath $pidFile)) { return $null }
  $id = 0
  if (-not [int]::TryParse((Get-Content -LiteralPath $pidFile -Raw).Trim(), [ref]$id)) { return $null }
  $process = Get-Process -Id $id -ErrorAction SilentlyContinue
  if (-not $process -or $process.ProcessName -ne [IO.Path]::GetFileNameWithoutExtension($ssh)) { return $null }
  try {
    if ([IO.Path]::GetFullPath($process.MainModule.FileName) -ne [IO.Path]::GetFullPath($ssh)) { return $null }
    $pidFileTime = (Get-Item -LiteralPath $pidFile).LastWriteTime
    if ([Math]::Abs(($process.StartTime - $pidFileTime).TotalSeconds) -gt 120) { return $null }
  } catch { return $null }
  return $process
}

function Test-OwnedTunnelListener($entry, $process) {
  if (-not $process) { return $false }
  $listener = Get-NetTCPConnection -State Listen -LocalPort $entry.Local -ErrorAction SilentlyContinue |
    Where-Object { $_.OwningProcess -eq $process.Id }
  return [bool]$listener -or (Test-TcpPort -Port $entry.Local -TimeoutMilliseconds 250)
}

function Test-TcpPort([int]$Port, [int]$TimeoutMilliseconds = 250) {
  $client = [System.Net.Sockets.TcpClient]::new()
  $pending = $null
  try {
    $pending = $client.BeginConnect([System.Net.IPAddress]::Loopback, $Port, $null, $null)
    if (-not $pending.AsyncWaitHandle.WaitOne($TimeoutMilliseconds, $false)) { return $false }
    $client.EndConnect($pending)
    return $true
  } catch {
    return $false
  } finally {
    if ($pending) { $pending.AsyncWaitHandle.Dispose() }
    $client.Dispose()
  }
}

if ($Action -eq 'Status') {
  foreach ($entry in $tunnels) {
    $process = Get-OwnedTunnelProcess $entry
    $isListening = Test-OwnedTunnelListener $entry $process
    [pscustomobject]@{ Node = $entry.Node; Port = $entry.Local; Status = if ($isListening) { 'Running' } elseif ($process) { 'Starting/Failed' } else { 'Stopped' } }
  }
  exit 0
}

if ($Action -eq 'Stop') {
  foreach ($entry in $tunnels) {
    $process = Get-OwnedTunnelProcess $entry
    if ($process) { Stop-Process -Id $process.Id -Force }
    Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.pid')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.log')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.err')) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.sshconfig')) -Force -ErrorAction SilentlyContinue
  }
  exit 0
}

foreach ($entry in $tunnels) {
  $process = Get-OwnedTunnelProcess $entry
  if (Test-OwnedTunnelListener $entry $process) { continue }
  if ($process) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
  Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.pid')) -Force -ErrorAction SilentlyContinue
  $log = Join-Path $stateRoot ($entry.Node + '.log')
  $errorLog = Join-Path $stateRoot ($entry.Node + '.err')
  $nodeConfig = Join-Path $stateRoot ($entry.Node + '.sshconfig')
  $resolvedConfig = & $ssh -F $sshConfig -G $entry.Alias 2>$null
  if ($LASTEXITCODE -ne 0) { throw "Could not resolve SSH alias $($entry.Alias)." }
  $resolvedConfig | Where-Object { $_ -notmatch '^(?i)(remote|local|dynamic)forward\s' } |
    Set-Content -LiteralPath $nodeConfig -Encoding ascii
  $arguments = @(
    '-F', $nodeConfig, '-N',
    '-o', 'BatchMode=yes',
    '-o', 'ConnectTimeout=10', '-o', 'ExitOnForwardFailure=yes',
    '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3',
    '-L', "127.0.0.1:$($entry.Local):127.0.0.1:$($entry.Remote)", $entry.Alias
  ) -join ' '
  $process = Start-Process -FilePath $ssh -ArgumentList $arguments -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $log -RedirectStandardError $errorLog
  Set-Content -LiteralPath (Join-Path $stateRoot ($entry.Node + '.pid')) -Value $process.Id -NoNewline
  $ready = $false
  for ($attempt = 0; $attempt -lt 40; $attempt++) {
    Start-Sleep -Milliseconds 250
    if ($process.HasExited) { break }
    if (Test-TcpPort -Port $entry.Local -TimeoutMilliseconds 250) {
      $ready = $true
      break
    }
  }
  if (-not $ready) {
    $tailLines = @()
    foreach ($logPath in @($log, $errorLog)) {
      if (Test-Path -LiteralPath $logPath) { $tailLines += Get-Content -LiteralPath $logPath -Tail 8 }
    }
    $tail = $tailLines -join "`n"
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath (Join-Path $stateRoot ($entry.Node + '.pid')) -Force -ErrorAction SilentlyContinue
    throw "SSH tunnel to $($entry.Node) did not open local port $($entry.Local). $tail"
  }
}

Write-Output 'All node tunnels are ready. Open http://127.0.0.1:18080.'

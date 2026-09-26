<#
  install_oracle_watchdog.ps1 — ONE-TIME registration of the OS-level ORACLE
  watchdog as a Windows Scheduled Task.

  WHY A SCHEDULED TASK (and not another in-process timer)
  ------------------------------------------------------
  The 2026-09-26 incident: repeated UNEXPECTED host shutdowns (Windows event
  6008) meant the 09:30 WAT slot was missed and delivery slipped to 23:00 WAT
  (09-25) and 11:01 WAT (09-26). Every existing recovery path lived inside the
  worker process, so none of them could run while the machine was down.
  apps/worker/src/index.ts:254 documents this as a known, unclosed gap:
  "requires an external watchdog (e.g. a Windows Service supervisor)".

  The task runs as SYSTEM with the highest run level, because starting a
  Windows service (which is how OracleWorker/OracleBot are hosted) requires
  administrator rights. It runs at startup AND every 5 minutes, with
  StartWhenAvailable so a run missed during downtime fires as soon as the
  machine is back.

  This needs ELEVATION once. Run:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_oracle_watchdog.ps1

  Inspect / verify afterwards:
    Get-ScheduledTask -TaskName OracleWatchdog | Format-List
    Get-ScheduledTaskInfo -TaskName OracleWatchdog
    Get-Content .tmp\oracle_watchdog.log -Tail 20

  Remove:
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_oracle_watchdog.ps1 -Uninstall

  NOTE on SCM failure actions: deliberately NOT configured here. Servy already
  owns restart-on-crash for both services (C:\ProgramData\Servy\recovery\*).
  Adding Windows' own recovery actions on top risks fighting Servy's
  restart-attempt accounting. The gap Servy can leave — a service parked
  Stopped after its restart budget is exhausted — is exactly what this watchdog
  closes by calling Start-Service.
#>
[CmdletBinding()]
param(
  [string]$TaskName = 'OracleWatchdog',
  [int]$IntervalMinutes = 5,
  [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$script = Join-Path $root 'tools\oracle_watchdog.ps1'
$logDir = Join-Path $root '.tmp'

function Assert-Elevated {
  $id = [Security.Principal.WindowsIdentity]::GetCurrent()
  $p = New-Object Security.Principal.WindowsPrincipal($id)
  if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host 'ERROR: this must run elevated (Administrator).' -ForegroundColor Red
    Write-Host '  Right-click PowerShell -> Run as administrator, then:' -ForegroundColor Yellow
    Write-Host "  powershell -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`"" -ForegroundColor Yellow
    exit 1
  }
}

Assert-Elevated

if ($Uninstall) {
  if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed scheduled task '$TaskName'." -ForegroundColor Green
  } else {
    Write-Host "Scheduled task '$TaskName' was not registered - nothing to remove."
  }
  exit 0
}

if (-not (Test-Path -LiteralPath $script)) {
  Write-Host "ERROR: watchdog script not found at $script" -ForegroundColor Red
  exit 1
}
if (-not (Test-Path -LiteralPath $logDir)) {
  New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

$action = New-ScheduledTaskAction `
  -Execute 'powershell.exe' `
  -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`"" `
  -WorkingDirectory $root

# Two triggers: fire once shortly after boot, and repeat forever every N minutes.
# StartWhenAvailable then covers the "machine was off at the tick" case.
$atStartup = New-ScheduledTaskTrigger -AtStartup
$repeating = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
  -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)

$principal = New-ScheduledTaskPrincipal `
  -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest

$settings = New-ScheduledTaskSettingsSet `
  -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries `
  -StartWhenAvailable `
  -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
  -RestartCount 3 `
  -RestartInterval (New-TimeSpan -Minutes 5)

$result = [ordered]@{
  attemptedAt = (Get-Date).ToUniversalTime().ToString('o')
  taskName    = $TaskName
  script      = $script
  interval    = $IntervalMinutes
  ok          = $false
  error       = $null
  state       = $null
  runAs       = $null
  triggers    = $null
}

try {
  Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger @($atStartup, $repeating) `
    -Principal $principal `
    -Settings $settings `
    -Description 'ORACLE OS-level watchdog: keeps OracleWorker/OracleBot running and catches up a missed daily card after a host restart.' `
    -Force | Out-Null

  $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
  $result.ok = $true
  $result.state = [string]$t.State
  $result.runAs = [string]$t.Principal.UserId
  $result.triggers = (@($t.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -join ',')
  Write-Host "Registered scheduled task '$TaskName' (as SYSTEM, every $IntervalMinutes min + at startup)." -ForegroundColor Green
} catch {
  $result.error = $_.Exception.Message
  Write-Host "ERROR: $($result.error)" -ForegroundColor Red
}

# Machine-readable evidence. A standard user cannot enumerate SYSTEM-owned tasks
# (`schtasks /Query` -> "Access is denied"), so the elevated process records the
# outcome where the caller CAN read it.
try {
  ($result | ConvertTo-Json -Depth 4) |
    Set-Content -LiteralPath (Join-Path $logDir 'oracle_watchdog_install.json') -Encoding utf8
} catch { }

Write-Host ''
Write-Host "Run it once now:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Watchdog log:     $(Join-Path $logDir 'oracle_watchdog.log')"
Write-Host "Install receipt:  $(Join-Path $logDir 'oracle_watchdog_install.json')"

if (-not $result.ok) { exit 1 }


<#
  oracle_watchdog.ps1 — OS-LEVEL liveness supervisor for ORACLE.

  WHY THIS EXISTS (2026-09-26)
  ---------------------------
  Every recovery path ORACLE had lived INSIDE the worker process: the hourly
  back-online trigger, the */20 daily-coverage-watchdog, the pre-acquire-slot
  guard. apps/worker/src/index.ts:254 states the gap in its own words:

    "It cannot detect 'the daemon process itself has since died' from inside
     that same process — that requires an external watchdog (e.g. a Windows
     Service supervisor), which is a separate, larger change."

  The host then suffered repeated UNEXPECTED shutdowns (Windows event 6008:
  2026-09-25T06:03, 2026-09-25T15:37, 2026-09-26T09:22 WAT). On each reboot the
  services auto-started but the 09:30 WAT acquire slot had already passed, so
  the catch-up only ran on the next in-process tick — delivery slipped to
  23:00 WAT on 09-25 and 11:01 WAT on 09-26 instead of ~09:45.

  This script is the missing external supervisor. It is deliberately OUTSIDE
  the worker so it survives a dead/crash-looping worker, and it is registered
  as a Windows Scheduled Task with an AtStartup trigger + 5-minute repetition
  running as SYSTEM, so it also survives a machine restart.

  WHAT IT DOES (each run, in order)
    1. Ensures OracleWorker + OracleBot services are Running (starts them).
    2. Checks both heartbeats; a service that is "Running" but has not written
       its heartbeat recently is treated as wedged and restarted.
    3. If today's (WAT) card has NOT been delivered and the morning slots have
       passed, runs the worker's own one-shot catch-up
       (`node dist/index.js --run-acquire-and-report`), ONCE per day. The
       worker delivers to Telegram itself, so the watchdog never needs
       Telegram credentials.
    4. Appends one line per run to .tmp/oracle_watchdog.log.

  HONESTY / SAFETY RULES
    - Never fabricates a delivery, never marks a day done on the worker's
      behalf. The marker file is written only AFTER the one-shot exits 0.
    - Idempotent + concurrency-safe (named mutex) — a slow catch-up cannot be
      started twice.
    - Fail-open: every step is try/caught so one failing probe cannot abort
      the others. A watchdog that throws is worse than no watchdog.
    - `-DryRun` prints what it WOULD do and changes nothing.

  MANUAL USE
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\oracle_watchdog.ps1
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\oracle_watchdog.ps1 -DryRun
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\oracle_watchdog.ps1 -ForceCatchUp

  Registration (needs elevation once):
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\install_oracle_watchdog.ps1
#>
[CmdletBinding()]
param(
  # Repo root. Defaults to this script's parent (tools\ -> repo root).
  [string]$Root,
  # A "Running" service whose heartbeat is older than this is treated as wedged.
  [int]$WorkerStaleMinutes = 30,
  [int]$BotStaleMinutes = 15,
  # WAT minute-of-day after which a missing card is a genuine miss (09:50 WAT).
  [int]$CatchUpAfterMinutes = 590,
  # Dry run — report only, change nothing.
  [switch]$DryRun,
  # Ignore the once-per-day marker and the slot floor (manual recovery).
  [switch]$ForceCatchUp
)

$ErrorActionPreference = 'Continue'
$script:Changed = $false

if (-not $Root) { $Root = Split-Path -Parent $PSScriptRoot }
$LogPath = Join-Path $Root '.tmp\oracle_watchdog.log'
$WorkerHeartbeat = Join-Path $Root '.tmp\worker_heartbeat.json'
$BotHeartbeat = Join-Path $Root '.tmp\bot_heartbeat.json'
$WorkerDist = Join-Path $Root 'apps\worker\dist\index.js'
$MarkerDir = Join-Path $Root '.tmp'
# Secondary liveness probes: the Servy stdout redirects, appended continuously
# (the worker logs a sweep every 5 minutes, 24/7 — including quiet nights when
# the heartbeat's newest stamp can legitimately be hours old).
$WorkerLog = Join-Path $Root '.tmp\servy_worker_stdout.log'
$BotLog = Join-Path $Root '.tmp\servy_bot_stdout.log'

function Write-WdLog {
  param([string]$Message)
  $stamp = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
  $line = "$stamp $Message"
  # NOTE: $script: is mandatory here, not cosmetic. An earlier revision named a
  # caller parameter `$LogPath`, which SHADOWED this variable through PowerShell's
  # dynamic scoping and silently redirected every line written from inside that
  # function into the worker's stdout log (observed live 2026-09-26: the two
  # service lines vanished from the watchdog log and appeared in
  # servy_worker_stdout.log). Qualifying with $script: makes that impossible.
  $dir = Split-Path -Parent $script:LogPath
  $target = $script:LogPath

  # The watchdog is DELIBERATELY concurrent: the SYSTEM scheduled task and a
  # human running the script by hand can overlap. Add-Content opens/closes the
  # file each call, so a simultaneous writer can trigger a sharing violation —
  # and a bare `catch {}` then drops the line SILENTLY. That was observed live
  # on the task's first run (10:10:11Z): the two service lines vanished while
  # the surrounding lines landed, which would have hidden a failed service
  # check. Append through a FileStream with FileShare.ReadWrite and retry, so a
  # missing line always means "nothing happened", never "the write raced".
  for ($attempt = 1; $attempt -le 5; $attempt++) {
    try {
      if (-not (Test-Path -LiteralPath $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
      }
      $fs = New-Object System.IO.FileStream(
        $target,
        [System.IO.FileMode]::Append,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::ReadWrite
      )
      try {
        $sw = New-Object System.IO.StreamWriter($fs)
        try { $sw.WriteLine($line) } finally { $sw.Dispose() }
      } finally {
        $fs.Dispose()
      }
      break
    } catch {
      if ($attempt -eq 5) { break }
      Start-Sleep -Milliseconds (150 * $attempt)
    }
  }

  Write-Output $line
}


# ── WAT (UTC+1, no DST) — mirrors watDateString/watMinutesSinceMidnight in
#    apps/worker/src/workerUtils.ts so the watchdog and the worker always agree
#    on "today" and on which slot has passed. ─────────────────────────────────
function Get-WatNow { (Get-Date).ToUniversalTime().AddHours(1) }
function Get-WatDate { (Get-WatNow).ToString('yyyy-MM-dd') }
function Get-WatMinutes { $w = Get-WatNow; ($w.Hour * 60) + $w.Minute }

# ── Liveness probes ──────────────────────────────────────────────────────────
# The BOT writes a flat { at: ... }. The WORKER writes a MAP of
# event -> { at, ... } (workerUtils.writeHeartbeat), so it has no top-level `at`
# — liveness is the NEWEST stamp across every key. Verified live 2026-09-26:
# the worker's newest stamp is only refreshed by a batch/acquire, so on a quiet
# night it can legitimately be hours old. That is why the caller ALSO probes the
# stdout log's mtime (the worker logs `closing-odds-sweep` every 5 minutes,
# 24/7) and treats the response as alive when EITHER signal is fresh.
function Get-HeartbeatAgeMinutes {
  param([string]$Path)
  try {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $raw = Get-Content -LiteralPath $Path -Raw
    if ([string]::IsNullOrWhiteSpace($raw)) { return $null }
    $obj = $raw | ConvertFrom-Json

    $stamps = New-Object System.Collections.Generic.List[datetime]
    if ($obj.PSObject.Properties.Name -contains 'at' -and $obj.at) {
      try { $stamps.Add(([DateTimeOffset]::Parse([string]$obj.at)).UtcDateTime) } catch { }
    }
    foreach ($p in $obj.PSObject.Properties) {
      $v = $p.Value
      if ($null -ne $v -and ($v.PSObject.Properties.Name -contains 'at') -and $v.at) {
        try { $stamps.Add(([DateTimeOffset]::Parse([string]$v.at)).UtcDateTime) } catch { }
      }
    }
    if ($stamps.Count -eq 0) { return $null }
    $newest = $stamps | Sort-Object -Descending | Select-Object -First 1
    return ((Get-Date).ToUniversalTime() - $newest).TotalMinutes
  } catch {
    return $null
  }
}

# Age of a file's last write in minutes, or $null when absent.
function Get-FileAgeMinutes {
  param([string]$Path)
  try {
    if (-not $Path -or -not (Test-Path -LiteralPath $Path)) { return $null }
    $i = Get-Item -LiteralPath $Path -ErrorAction Stop
    return ((Get-Date).ToUniversalTime() - $i.LastWriteTimeUtc).TotalMinutes
  } catch {
    return $null
  }
}

# [2026-10-09] PowerShell mirror of the worker's runLock.ts (isStaleLock):
# `.tmp/oracle_report.lock` / `oracle_acquire.lock` are written by the daemon
# process by the same atomic-create rule, and this side only has to agree on
# WHEN a lock counts as free — dead pid, expired lease, corrupt or missing
# file all count as free, and the child re-decides atomically at start. This
# check exists to avoid an avoidable double-run, not to be the enforcement
# point. TTL kept identical to RUN_LOCK_TTL_MS. Known, deliberate divergence:
# where TS rejects a non-integer pid as corrupt (=> free), PS coerces
# "1234"/1234.5 to a live pid and stays conservative — the safe direction,
# since the child re-decides atomically either way.
$RunLockTtlMinutes = 90

function Get-LiveRunLockHolder {
  param([string]$Path)
  try {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $obj = Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
    if ($obj.PSObject.Properties.Name -notcontains 'pid') { return $null }
    $holderPid = 0
    try { $holderPid = [int]$obj.pid } catch { return $null }
    if ($holderPid -le 0) { return $null }
    $started = ([DateTimeOffset]::Parse([string]$obj.startedAt)).UtcDateTime
    $ageMin = ((Get-Date).ToUniversalTime() - $started).TotalMinutes
    if ($ageMin -gt $RunLockTtlMinutes) { return $null }
    if (-not (Get-Process -Id $holderPid -ErrorAction SilentlyContinue)) { return $null }
    return "pid $holderPid ($([math]::Round($ageMin))min old)"
  } catch {
    return $null
  }
}

# Resolve node.exe explicitly. The scheduled task runs as SYSTEM, whose PATH is
# NOT the interactive user's, so a bare `node` call can resolve to nothing and
# silently skip every catch-up.
function Resolve-NodeExe {
  $cmd = Get-Command node -ErrorAction SilentlyContinue
  if ($cmd -and $cmd.Source) { return $cmd.Source }
  $guesses = @(
    (Join-Path $env:ProgramFiles 'nodejs\node.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'nodejs\node.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\nodejs\node.exe'),
    (Join-Path $env:APPDATA 'nvm\node.exe')
  )
  foreach ($g in $guesses) {
    if ($g -and (Test-Path -LiteralPath $g)) { return $g }
  }
  return $null
}

# Resolve python.exe the way the worker's `resolvePythonBin()` does, because
# the same two facts that break bare `node` under a SYSTEM task break bare
# `python`: the task inherits neither the user's PATH nor the user's
# LOCALAPPDATA. Before 2026-10-09 the child therefore saw only the string
# "python", `spawnPythonEngine` failed with `spawn: python: spawn python
# ENOENT`, and every catch-up shipped the degraded TS board (and then crashed
# in the renderer on the same ENOENT). Order: explicit override → a real PATH
# hit (the WindowsApps store stub cannot run headless, so it never counts) →
# LOCALAPPDATA → every user profile's install → Program Files.
function Resolve-PythonExe {
  if ($env:PYTHON_BIN -and (Test-Path -LiteralPath $env:PYTHON_BIN)) { return $env:PYTHON_BIN }
  # Get-Command can answer with several entries (PATH order + the WindowsApps
  # store stub) and its .Source would then coerce to a space-joined string —
  # take the first real install, never the store stub (it cannot run headless).
  $cmd = Get-Command python -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -and ($_.Source -notmatch 'WindowsApps') } |
    Select-Object -First 1
  if ($cmd) { return $cmd.Source }
  # Join-Path THROWS on a null $env:LOCALAPPDATA, and this runs outside the
  # catch-up's try — a bare throw here would abort the whole catch-up before
  # the child ever starts. Build the candidate list defensively instead.
  $guesses = @()
  if ($env:LOCALAPPDATA) {
    $guesses += (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe')
    $guesses += (Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe')
  }
  $usersDir = Join-Path $env:SystemDrive '\Users'
  foreach ($u in @(Get-ChildItem -LiteralPath $usersDir -Directory -ErrorAction SilentlyContinue)) {
    $pyRoot = Join-Path $u.FullName 'AppData\Local\Programs\Python'
    foreach ($d in @(Get-ChildItem -LiteralPath $pyRoot -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue)) {
      $guesses += (Join-Path $d.FullName 'python.exe')
    }
  }
  foreach ($p in @($env:ProgramFiles, ${env:ProgramFiles(x86)})) {
    if (-not $p) { continue }
    foreach ($d in @(Get-ChildItem -LiteralPath $p -Directory -Filter 'Python3*' -ErrorAction SilentlyContinue)) {
      $guesses += (Join-Path $d.FullName 'python.exe')
    }
  }
  foreach ($g in $guesses) {
    if ($g -and (Test-Path -LiteralPath $g)) { return $g }
  }
  return $null
}



# ── Read the worker heartbeat's delivered-date + lastBatch (best effort). ────
function Get-WorkerHeartbeat {
  try {
    if (-not (Test-Path -LiteralPath $WorkerHeartbeat)) { return $null }
    return (Get-Content -LiteralPath $WorkerHeartbeat -Raw | ConvertFrom-Json)
  } catch {
    return $null
  }
}

# ── [2026-10-13 ledger invariant] heartbeat-without-ledger alarm ──────────────
# The repo ledger (.tmp/delivery_ledger.json, date+content-hash keyed) is the
# persistent half of Telegram dedupe. A DELIVERED heartbeat with no ledger
# record for that date means the fix in dailyAcquisition.ts /
# send_top39_telegram.mjs regressed (e.g. service cwd drift) and hourly
# retries lost their double-send guard. Alert LOUDLY, same pattern as the
# 2026-10-03 missing-attempt alarm - never auto-heal, never write the ledger
# on the worker's behalf.
#
# ENCODING NOTE (learned the hard way, 2026-10-13): this file has NO BOM, so
# Windows PowerShell 5.1 (the shell the scheduled task and `powershell -File`
# runs use) decodes it with the ANSI codepage. A UTF-8 em-dash (E2 80 94)
# then becomes byte 0x94 -> U+201D RIGHT DOUBLE QUOTATION MARK, which the
# lexer accepts as a string delimiter: inside a double-quoted alert string it
# either closes the string early (silently swallowing following statements)
# or leaves it unterminated (script-wide parse failure). All STRING LITERALS
# in this function are therefore ASCII-only; non-ASCII is allowed in comments
# only.
function Test-DeliveryLedgerInvariant {
  param([string]$RepoRoot)
  if (-not $RepoRoot) { $RepoRoot = $Root }
  try {
    $hb = Get-WorkerHeartbeat
    $deliveredDate = $null
    try { $deliveredDate = [string]$hb.fixtureReportDelivered.date } catch { $deliveredDate = $null }
    if (-not $deliveredDate) { return }
    $ledgerPath = Join-Path $RepoRoot '.tmp\delivery_ledger.json'
    if (-not (Test-Path -LiteralPath $ledgerPath)) {
      Write-WdLog "ALERT heartbeat-without-ledger: card DELIVERED for $deliveredDate but $ledgerPath is absent - the repo ledger never saw the delivery (check ledgerRoot/deliveryDate plumbing)"
      return
    }
    $has = $false
    $ledgerRaw = [System.IO.File]::ReadAllText($ledgerPath)
    $ledger = $ledgerRaw | ConvertFrom-Json
    foreach ($r in @($ledger.records)) {
      if ([string]$r.date -eq $deliveredDate) { $has = $true; break }
    }
    if (-not $has) {
      Write-WdLog "ALERT heartbeat-without-ledger: card DELIVERED for $deliveredDate but the repo ledger has no record for that date - double-send guard is blind (check ledgerRoot/deliveryDate plumbing)"
    }
  } catch {
    Write-WdLog "ledger-invariant probe threw: $($_.Exception.Message)"
  }
}

# [2026-10-13 enrichment invariant] Daily gap-manifest tally. Runs
# tools/gap_manifest_watch.py (pure stdlib, read-only) which appends the
# day's per-field missing percentages to .tmp/gap_tally_history.jsonl and
# exits 2 when a field newly goes 100%-systematic (the venueSplit defect
# class) or when the board analysed zero fixtures. Same rule as the ledger
# check: alert LOUDLY, never auto-heal, never fabricate data. String literals
# stay ASCII-only (see the encoding note above).
function Test-GapManifestInvariant {
  param([string]$RepoRoot)
  if (-not $RepoRoot) { $RepoRoot = $Root }
  $script = Join-Path $RepoRoot 'tools\gap_manifest_watch.py'
  if (-not (Test-Path -LiteralPath $script)) { return }
  $py = $null
  try { $py = Resolve-PythonExe } catch { Write-WdLog "ALERT gap-tally: python resolution threw: $($_.Exception.Message)" }
  if (-not $py) { Write-WdLog "ALERT gap-tally: python.exe not found - enrichment invariant cannot run"; return }
  try {
    $wat = Get-WatDate
    $out = & $py $script --root $RepoRoot --date $wat 2>&1
    $code = $LASTEXITCODE
    foreach ($line in @($out)) { Write-WdLog ("[gap-tally] " + "$line") }
    if ($code -eq 2) {
      Write-WdLog "ALERT gap-tally: enrichment invariant FAILED for $wat - see [gap-tally] lines above"
    } elseif ($code -ne 0) {
      Write-WdLog "WARN gap-tally: invariant tool exited $code for $wat - not treated as an alert (fail-open)"
    }
  } catch {
    Write-WdLog "gap-tally probe threw: $($_.Exception.Message)"
  }
}

# ── Service supervision ───────────────────────────────────────────────────────
# Servy owns both services (PathName = Servy.Service.CLI.exe). Servy already
# restarts a CRASHED child, but it can leave a service Stopped once its restart
# budget is exhausted (C:\ProgramData\Servy\recovery\*_restartAttempts.dat) —
# exactly the state nothing else could recover from. Start-Service is the
# portable call that works for SCM-managed and Servy-managed services alike.
function Ensure-ServiceRunning {
  param(
    [string]$Name,
    [string]$HeartbeatPath,
    [int]$StaleMinutes,
    # Optional secondary liveness probe: the daemon's stdout log, appended
    # continuously by the worker's 5-minute sweep. Freshest signal wins.
    # Deliberately NOT named $LogPath — that name collides with the script-level
    # watchdog log path and shadows it for anything Write-WdLog calls.
    [string]$LivenessLogPath
  )

  $svc = Get-Service -Name $Name -ErrorAction SilentlyContinue
  if (-not $svc) {
    Write-WdLog "ALERT $Name not installed - cannot supervise"
    return
  }

  $hbAge = Get-HeartbeatAgeMinutes -Path $HeartbeatPath
  $logAge = Get-FileAgeMinutes -Path $LivenessLogPath
  $hbText = if ($null -eq $hbAge) { 'n/a' } else { "$([math]::Round($hbAge, 1))m" }
  $logText = if ($null -eq $logAge) { 'n/a' } else { "$([math]::Round($logAge, 1))m" }
  $age = $null
  foreach ($c in @($hbAge, $logAge)) {
    if ($null -ne $c -and ($null -eq $age -or $c -lt $age)) { $age = $c }
  }
  $ageText = if ($null -eq $age) { 'no-signal' } else { "$([math]::Round($age, 1))m (hb=$hbText log=$logText)" }

  if ($svc.Status -ne 'Running') {
    Write-WdLog "RESTART $Name is $($svc.Status) (heartbeat $ageText) - starting"
    if ($DryRun) { return }
    try {
      Start-Service -Name $Name -ErrorAction Stop
      $script:Changed = $true
      Start-Sleep -Seconds 5
      Write-WdLog "  $Name now $((Get-Service -Name $Name).Status)"
    } catch {
      Write-WdLog "  $Name start FAILED: $($_.Exception.Message)"
    }
    return
  }

  # No liveness signal at all: never restart blind. A fresh install has neither
  # file yet, and a restart loop is worse than a warning.
  if ($null -eq $age) {
    Write-WdLog "WARN $Name Running but no liveness signal ($ageText) - not restarting blind"
    return
  }

  # Running but wedged: the wrapper process is alive yet has stopped stamping
  # either signal. Restart-Service is not supported for every Servy wrapper, so
  # fall back to an explicit stop/start.
  if ($age -gt $StaleMinutes) {
    Write-WdLog "RESTART $Name Running but heartbeat stale ($ageText > ${StaleMinutes}m) - recycling"
    if ($DryRun) { return }
    try {
      Restart-Service -Name $Name -Force -ErrorAction Stop
    } catch {
      try {
        Stop-Service -Name $Name -Force -ErrorAction Stop
        Start-Sleep -Seconds 3
        Start-Service -Name $Name -ErrorAction Stop
      } catch {
        Write-WdLog "  $Name recycle FAILED: $($_.Exception.Message)"
        return
      }
    }
    $script:Changed = $true
    Start-Sleep -Seconds 5
    Write-WdLog "  $Name recycled -> $((Get-Service -Name $Name).Status)"
    return
  }

  Write-WdLog "OK $Name Running (heartbeat $ageText)"
}

# ── Missed-slot catch-up ──────────────────────────────────────────────────────
# Fires the worker's OWN one-shot (--run-acquire-and-report): it scrapes,
# analyzes and delivers through its normal path, so the watchdog never holds
# Telegram credentials and never invents a delivery. The once-per-day marker is
# written only AFTER the one-shot exits 0, so a failed catch-up stays retryable.
function Invoke-MissedSlotCatchUp {
  $today = Get-WatDate
  $hb = Get-WorkerHeartbeat
  $delivered = $null
  try { $delivered = [string]$hb.fixtureReportDelivered.date } catch { $delivered = $null }
  $marker = Join-Path $MarkerDir "watchdog_catchup_$today.done"
  $minutes = Get-WatMinutes

  if ($delivered -eq $today) {
    Write-WdLog "OK card delivered for $today"
    return
  }
  # [2026-11-29] the ledger is the delivery truth: a card sent by a one-shot (or a run the task cap killed after sending)
  # leaves no heartbeat stamp, and re-running the whole chain then starves everything else on the box.
  try {
    $led = Join-Path $Root '.tmp\delivery_ledger.json'
    if (Test-Path $led) {
      $hit = (Get-Content $led -Raw | ConvertFrom-Json).records | Where-Object { $_.date -eq $today -and $_.kind -eq 'document' }
      if ($hit) { Write-WdLog "OK ledger has the document delivery for $today - catch-up skipped"; return }
    }
  } catch { Write-WdLog "WARN ledger read failed: $($_.Exception.Message)" }

  if (-not $ForceCatchUp) {
    if ($minutes -lt $CatchUpAfterMinutes) {
      Write-WdLog "WAIT no card for $today yet and it is only ${minutes}m WAT (< ${CatchUpAfterMinutes}m) - before the slot, nothing is late"
      return
    }
    if (Test-Path -LiteralPath $marker) {
      Write-WdLog "WAIT no card for $today but a catch-up already ran today - not repeating (use -ForceCatchUp to override)"
      return
    }
  }

  if (-not (Test-Path -LiteralPath $WorkerDist)) {
    Write-WdLog "ALERT cannot catch up: $WorkerDist missing - run pnpm build"
    return
  }

  # [2026-10-09] Never start a second pipeline on top of a live one: the daemon
  # holds .tmp/oracle_report.lock while it builds/delivers the card (and
  # oracle_acquire.lock while it scrapes). On 2026-10-09 both processes ran at
  # once and the child's TS-only board overwrote the python board mid-render.
  # WAIT (not an alert, no marker written) so the next tick re-checks.
  # NOTE: the repo root here is $Root (the param, defaulted at line 71) — the
  # catch-up previously referenced an undefined $RepoRoot, which threw out of
  # this whole function on every qualifying tick and never launched the child.
  foreach ($lockName in @('oracle_report.lock', 'oracle_acquire.lock')) {
    $lockPath = Join-Path $Root ".tmp\$lockName"
    $holderDesc = Get-LiveRunLockHolder -Path $lockPath
    if ($holderDesc) {
      Write-WdLog "WAIT a worker run is already in progress ($lockName held by $holderDesc) - not starting a second pipeline"
      return
    }
  }

  Write-WdLog "CATCHUP no card delivered for $today at ${minutes}m WAT - running --run-acquire-and-report"
  if ($DryRun) { return }

  $nodeExe = Resolve-NodeExe
  if (-not $nodeExe) {
    Write-WdLog "ALERT cannot catch up: node.exe not found (a SYSTEM task does not inherit the user PATH)"
    return
  }

  # [2026-10-09] Give the child a resolvable python. The worker honours
  # PYTHON_BIN first, and prepending its directory also rescues any inner spawn
  # that still says a bare `python`. Exported only around the catch-up so the
  # rest of the watchdog keeps its own environment.
  $savedPythonBin = $env:PYTHON_BIN
  $savedPath = $env:PATH
  $pythonExe = $null
  try { $pythonExe = Resolve-PythonExe } catch { Write-WdLog "ALERT python resolution threw: $($_.Exception.Message)" }
  if ($pythonExe) {
    $env:PYTHON_BIN = $pythonExe
    $env:PATH = (Split-Path -Parent $pythonExe) + ';' + $env:PATH
    Write-WdLog "  python=$pythonExe"
  } else {
    Write-WdLog "ALERT python.exe not found - the child falls back to PATH resolution, which a SYSTEM task does not have (expect spawn ENOENT / a degraded TS board)"
  }

  try {
    $out = & $nodeExe --max-old-space-size=4096 $WorkerDist --run-acquire-and-report 2>&1
    $code = $LASTEXITCODE
    $tail = (($out | Select-Object -Last 5) -join ' | ')
    if ($code -eq 0) {
      # [2026-10-09] Exit 0 is NOT proof of a card: the child also exits 0 when
      # it SKIPPED both jobs because another process owned the run locks. Stamping
      # the once-per-day marker on that would silence the watchdog for the rest of
      # the day if the other process then died. Stamp only on evidence of the
      # card; otherwise leave the marker unwritten so the next tick re-checks.
      $after = Get-WorkerHeartbeat
      $afterDelivered = $null
      try { $afterDelivered = [string]$after.fixtureReportDelivered.date } catch { $afterDelivered = $null }
      if ($afterDelivered -eq $today) {
        Set-Content -LiteralPath $marker -Value (Get-Date).ToUniversalTime().ToString('o') -Encoding utf8
        $script:Changed = $true
        Write-WdLog "CATCHUP done (exit 0, card delivered for $today): $tail"
      } else {
        Write-WdLog "CATCHUP exit 0 but no card delivered for $today - marker NOT written, will re-check next tick: $tail"
      }
    } else {
      Write-WdLog "CATCHUP FAILED (exit $code): $tail"
    }
  } catch {
    Write-WdLog "CATCHUP threw: $($_.Exception.Message)"
  } finally {
    if ($savedPythonBin) { $env:PYTHON_BIN = $savedPythonBin } else { Remove-Item Env:PYTHON_BIN -ErrorAction SilentlyContinue }
    $env:PATH = $savedPath
  }
}

# ── Main ──────────────────────────────────────────────────────────────────────
# Concurrency-safe: a long catch-up must not be started a second time by the
# next 5-minute tick. Fail-open — if the mutex cannot be created we proceed,
# because skipping supervision is worse than a rare double-run (the catch-up is
# itself guarded by the on-disk marker).
$mutex = $null
$hasLock = $true
try {
  $mutex = New-Object System.Threading.Mutex($false, 'Global\OracleWatchdog')
  $hasLock = $mutex.WaitOne(0, $false)
} catch {
  $hasLock = $true
}

if (-not $hasLock) {
  Write-Output "$((Get-Date).ToUniversalTime().ToString('o')) WAIT another watchdog run is in flight - exiting"
  exit 0
}

try {
  Write-WdLog "RUN start (wat-date=$(Get-WatDate) wat-min=$([int](Get-WatMinutes)) dry=$([bool]$DryRun))"
  Ensure-ServiceRunning -Name 'OracleWorker' -HeartbeatPath $WorkerHeartbeat -StaleMinutes $WorkerStaleMinutes -LivenessLogPath $WorkerLog
  Ensure-ServiceRunning -Name 'OracleBot' -HeartbeatPath $BotHeartbeat -StaleMinutes $BotStaleMinutes -LivenessLogPath $BotLog
  Invoke-MissedSlotCatchUp
  Test-DeliveryLedgerInvariant
  Test-GapManifestInvariant
  Write-WdLog "RUN done changed=$($script:Changed)"
} catch {
  Write-WdLog "RUN error: $($_.Exception.Message)"
} finally {
  if ($mutex) {
    if ($hasLock) { try { $mutex.ReleaseMutex() } catch { } }
    try { $mutex.Dispose() } catch { }
  }
}
exit 0


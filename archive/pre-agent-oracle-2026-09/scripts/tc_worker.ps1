$ErrorActionPreference = 'Continue'
$agent = 'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent'
Push-Location $agent
$log = 'C:\Users\HP PC\Documents\ORACLE\tmp_tc.txt'
& pnpm --filter @oracle/worker typecheck *> $log
$code = $LASTEXITCODE
Pop-Location
Write-Output "TYPE CHECK EXIT=$code"
if ((Test-Path $log) -and (Get-Item $log).Length -gt 0) {
  $lines = [System.IO.File]::ReadAllLines($log)
  $start = [Math]::Max(0, $lines.Count - 40)
  for ($i = $start; $i -lt $lines.Count; $i++) { Write-Output $lines[$i] }
}
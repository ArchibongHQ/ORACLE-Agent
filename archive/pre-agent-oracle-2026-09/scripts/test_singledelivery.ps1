$ErrorActionPreference = 'Continue'
$agent = 'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent'
Push-Location $agent
$log = 'C:\Users\HP PC\Documents\ORACLE\tmp_tests.txt'
& pnpm exec vitest run --passWithNoTests workerUtils.test.ts singleDelivery.test.ts *> $log
$code = $LASTEXITCODE
Pop-Location
Write-Output "TESTS EXIT=$code"
if ((Test-Path $log) -and (Get-Item $log).Length -gt 0) {
  $lines = [System.IO.File]::ReadAllLines($log)
  $start = [Math]::Max(0, $lines.Count - 60)
  for ($i = $start; $i -lt $lines.Count; $i++) { Write-Output $lines[$i] }
}
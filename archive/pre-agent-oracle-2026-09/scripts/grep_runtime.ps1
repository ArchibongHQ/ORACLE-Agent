$ErrorActionPreference = 'Stop'
$pat = $args[0]
$root = 'C:\Users\HP PC\Documents\ORACLE\ORACLE Agent\packages\runtime'
$hits = @()
foreach ($f in (Get-ChildItem $root -Recurse -File -Filter *.ts)) {
  $ln = 0
  foreach ($line in [System.IO.File]::ReadAllLines($f.FullName)) {
    $ln++
    if ($line -like "*$pat*") { $hits += "$($f.FullName):${ln}: $line" }
  }
}
if ($hits.Count -gt 0) { $hits | ForEach-Object { Write-Output $_ } } else { Write-Output "NO MATCHES for $pat" }
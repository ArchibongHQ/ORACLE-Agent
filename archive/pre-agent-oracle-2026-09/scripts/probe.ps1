$ErrorActionPreference='Stop'
$src='C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-13.html'
$out='C:\Users\HP PC\Documents\ORACLE\evid'
New-Item -ItemType Directory -Force -Path $out | Out-Null
$raw=[System.IO.File]::ReadAllText($src)
"FILE SIZE: $($raw.Length)" | Out-File (Join-Path $out 'probe.txt') -Encoding utf8
"GENERATED STAMP SEARCH:" | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
foreach($m in [regex]::Matches($raw,'generated[^<\r\n]{0,80}')){ $m.Value | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8 }
"COUNTS:" | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"fxr- total: " + ([regex]::Matches($raw,'id="fxr-')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"fxr- e- total: " + ([regex]::Matches($raw,'id="fxr-e-')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"rawstats blocks: " + ([regex]::Matches($raw,'fr-rawstats')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"market rows: " + ([regex]::Matches($raw,'fr-market-row')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"gap tags: " + ([regex]::Matches($raw,'fr-gap')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"tier tags: " + ([regex]::Matches($raw,'fr-tier')).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"LINES: " + ([regex]::Matches($raw,"`n")).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
"NEWLINE STYLE CR-CR?: " + ([regex]::Matches($raw,"`r`n")).Count | Out-File (Join-Path $out 'probe.txt') -Append -Encoding utf8
Get-Content (Join-Path $out 'probe.txt')
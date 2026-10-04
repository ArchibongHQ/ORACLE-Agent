$ErrorActionPreference='Stop'
$w='C:\Users\HP PC\Documents\ORACLE\ORACLE'
if(Test-Path $w){ Remove-Item -Recurse -Force $w; "DELETED: $w" } else { "NOT PRESENT: $w" }
$f='C:\Users\HP PC\Documents\ORACLE\oracle-prompt-v3.md'
if(Test-Path $f){
  $lines=[System.IO.File]::ReadAllLines($f)
  "MAIN FILE LINES: $($lines.Count)"
  "SIZE: $((Get-Item $f).Length)"
  $stray=(Select-String -Path $f -Pattern 'APPEND')
  "STRAY APPEND MARKERS: $($stray.Count)"
  "HEADINGS:"
  foreach($l in $lines){ if($l -match '^## '){ $l } }
} else { 'MAIN FILE MISSING' }
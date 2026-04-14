@echo off
setlocal
chcp 65001 >nul

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$dir = Join-Path (Get-Location) 'logs\workflow';" ^
  "if (!(Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }" ^
  "$log = Get-ChildItem $dir -Filter '*.log' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1;" ^
  "if (!$log) { Write-Host 'No workflow log yet. Run python daily_workflow.py first.'; exit 0 }" ^
  "Write-Host ('Watching: ' + $log.FullName);" ^
  "Get-Content -LiteralPath $log.FullName -Tail 80 -Wait"

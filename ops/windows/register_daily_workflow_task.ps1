$ErrorActionPreference = "Stop"

$hourlyTaskName = "LATTE-DailyWorkflow-Hourly"
$projectRoot = "C:\ai_worker"
$runner = Join-Path $projectRoot "ops\windows\run_daily_workflow.ps1"

if (-not (Test-Path $runner)) {
    throw "Runner script not found: $runner"
}

$taskCommand = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{0}"' -f $runner

foreach ($taskName in @($hourlyTaskName, "LATTE-DailyWorkflow-Midnight")) {
    $queryResult = cmd /c "schtasks /Query /TN `"$taskName`" 2>nul"
    if ($LASTEXITCODE -eq 0) {
        cmd /c "schtasks /Delete /TN `"$taskName`" /F" | Out-Null
    }
}

cmd /c "schtasks /Create /TN `"$hourlyTaskName`" /SC DAILY /ST 09:00 /RI 60 /DU 15:00 /TR `"$taskCommand`" /RU `"$env:USERNAME`" /F" | Out-Null

cmd /c "schtasks /Query /TN `"$hourlyTaskName`" /V /FO LIST"

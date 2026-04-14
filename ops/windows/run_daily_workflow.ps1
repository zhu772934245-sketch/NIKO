$ErrorActionPreference = "Stop"

$projectRoot = "C:\ai_worker"
$python = "C:\Users\Administrator\AppData\Local\Programs\Python\Python313\python.exe"
$logDir = Join-Path $projectRoot "logs\task_scheduler"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$logFile = Join-Path $logDir "daily_workflow_task_$stamp.log"

Push-Location $projectRoot
try {
    $now = Get-Date
    if ($now.Hour -eq 0) {
        $targetDate = $now.AddDays(-1).ToString("yyyy-MM-dd")
        & $python "$projectRoot\daily_workflow.py" $targetDate *>> $logFile
    }
    else {
        & $python "$projectRoot\daily_workflow.py" *>> $logFile
    }
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}

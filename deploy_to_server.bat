@echo off
setlocal
chcp 65001 >nul

set SERVER=admin@lattehncs.xyz
set REMOTE_DIR=/var/www/company-site
set SSH=C:\Windows\System32\OpenSSH\ssh.exe
set SCP=C:\Windows\System32\OpenSSH\scp.exe

echo [deploy] Ensure remote directories...
"%SSH%" %SERVER% "mkdir -p %REMOTE_DIR%/data %REMOTE_DIR%/reports"
if errorlevel 1 goto :fail

echo [deploy] Upload JSON data...
"%SCP%" cloud\data\staff-revenue.json %SERVER%:%REMOTE_DIR%/data/
if errorlevel 1 goto :fail
"%SCP%" cloud\data\staff-resources.json %SERVER%:%REMOTE_DIR%/data/
if errorlevel 1 goto :fail
"%SCP%" cloud\data\staff-admin-course-hours.json %SERVER%:%REMOTE_DIR%/data/
if errorlevel 1 goto :fail
"%SCP%" cloud\data\staff-aggregates.json %SERVER%:%REMOTE_DIR%/data/
if errorlevel 1 goto :fail
if exist cloud\data\task-date-anomalies.json (
  "%SCP%" cloud\data\task-date-anomalies.json %SERVER%:%REMOTE_DIR%/data/
  if errorlevel 1 goto :fail
)
if exist cloud\data\workflow-status.json (
  "%SCP%" cloud\data\workflow-status.json %SERVER%:%REMOTE_DIR%/data/
  if errorlevel 1 goto :fail
)
if exist cloud\data\workflow-latest.log (
  "%SCP%" cloud\data\workflow-latest.log %SERVER%:%REMOTE_DIR%/data/
  if errorlevel 1 goto :fail
)

echo [deploy] Upload staff pages...
"%SCP%" cloud\staff-admin.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\staff-resources.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\staff-daily-all.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\staff-coach-revenue.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\staff-home.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\staff-login.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail
"%SCP%" cloud\workflow-monitor.html %SERVER%:%REMOTE_DIR%/
if errorlevel 1 goto :fail

echo [deploy] Upload report pages...
if exist cloud\reports\*.html (
  "%SCP%" cloud\reports\*.html %SERVER%:%REMOTE_DIR%/reports/
  if errorlevel 1 goto :fail
) else (
  echo [deploy] No cloud\reports HTML files, skipped.
)

echo [deploy] Backup online site to local machine...
python backup_online_site.py --reason deploy
if errorlevel 1 goto :fail

echo [deploy] Done.
exit /b 0

:fail
echo [deploy] Failed. Check the error above.
exit /b 1

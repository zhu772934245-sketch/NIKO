@echo off
setlocal
cd /d C:\ai_worker

title Image Task Runner
echo Starting image_task_runner.py...
echo.

python image_task_runner.py

echo.
echo image_task_runner.py has exited.
pause

@echo off
title WJX Data Tool
cd /d "c:\ai_worker"
echo ========================================
echo   WJX Data Tool
echo ========================================
echo.
echo Commands:
echo   ab       snapshot + increment
echo   download download today answers
echo   merge    merge to master table
echo   all      run full pipeline
echo   stats    rebuild monthly stats
echo.
set /p CMD="Enter command (default=all): "
if "%CMD%"=="" set CMD=all
echo.
echo Running: %CMD%
echo ----------------------------------------
python -m wjx_data_tool.main %CMD%
echo.
echo ----------------------------------------
echo Done. Press any key to close...
pause >nul

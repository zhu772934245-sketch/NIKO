@echo off
chcp 65001 >nul
title 问卷星数据工具
cd /d "c:\ai_worker"
echo ========================================
echo   问卷星数据工具
echo ========================================
echo.
echo 可用命令:
echo   ab      抓取快照 + 计算新增
echo   download 下载当日新增答卷
echo   merge   合并到总表 + 新课资源表
echo   all     全链路一键运行
echo   stats   重新生成月度统计
echo.
set /p CMD="请输入命令 (直接回车=all): "
if "%CMD%"=="" set CMD=all
echo.
echo 正在执行: %CMD%
echo ----------------------------------------
python -m wjx_data_tool.main %CMD%
echo.
echo ----------------------------------------
echo 完成！按任意键关闭窗口...
pause >nul

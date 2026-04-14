# LATTE 机器部署清单

## 1. 本机 Windows

保留并运行：

- `daily_workflow.py`
- `deploy_to_server.bat`
- `backup_online_site.py`
- `build_all_json.py`
- `image_task_runner.py`
- `iwod_service.py`
- `course_hours_fetch/`
- `wjx_data_tool/`
- `cloud/`
- `output/`

定时任务：

- 名称：`LATTE-DailyWorkflow-Hourly`
- 触发：每天 09:00 开始，每小时一次，到 23:00
- 执行脚本：`C:\ai_worker\ops\windows\run_daily_workflow.ps1`

## 2. macmini

保留为辅助同步节点：

- `~/sync_to_server.sh`
- `ops/macmini/run_daily_workflow.sh`
- `ops/macmini/com.latte.daily-workflow.plist`
- `ops/macmini/install_launchd.sh`

目的：

- 每小时把 Windows 主机已生成的发布文件同步到服务器
- 备用登录态
- Windows 主机临时不可用时，保留人工接手空间

定时任务：

- launchd 标签：`com.latte.daily-workflow`
- 触发：每天 09:00 开始，每小时一次，到 23:00
- 实际执行：`~/sync_to_server.sh`

## 3. 服务器

只上传发布文件：

- `cloud/*.html`
- `cloud/data/*.json`
- `cloud/data/*.csv`
- `cloud/reports/*.html`

服务器不部署：

- `wjx_data_tool`
- `course_hours_fetch`
- `output`
- 浏览器缓存
- OCR / Playwright 主执行脚本

## 4. 已暂时移出的非生产项

建议移出生产区但保留隔离备份：

- `dianping/`
- `browser_data_dianping/`
- `tmp-script-check/`
- `tmp_check/`
- `tmp-resources-script-check.js`
- `server_image_runner.py`
- `main.py`
- `app.py`
- `agent_runner.py`
- `inspect_wechat.py`
- `test_wechat.py`
- `_write_html.py`
- 根目录旧版 `iwod_fetch_sessions.py`

## 5. 注意

- 以 Windows 主机 `C:\ai_worker` 为正式生产源
- 备份目录 `backups/online_site/` 不参与发布
- `browser_data/` 暂保留，不清理；它是 IWOD / 问卷星浏览器登录态缓存的一部分

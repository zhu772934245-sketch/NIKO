# LATTE 脚本归类与机器分工

## 1. Windows 主机：正式生产执行

这些脚本必须保留在 `C:\ai_worker` 并由 Windows 主机执行：

- `daily_workflow.py`
- `build_all_json.py`
- `build_report.py`
- `build_staff_revenue_json.py`
- `image_task_runner.py`
- `task_pipeline.py`
- `task_to_excel_safe.py`
- `image_parser.py`
- `monthly_target_extractor.py`
- `iwod_service.py`
- `pause_card.py`
- `course_hours_fetch/iwod_fetch_sessions.py`
- `course_hours_fetch/build_staff_admin_course_json.py`
- `wjx_data_tool/main.py`
- `wjx_data_tool/login.py`
- `wjx_data_tool/build_staff_resources_json_v2.py`
- `deploy_to_server.bat`
- `backup_online_site.py`

原因：

- 这里是唯一正式数据源
- 这里有 OCR / 图片任务 / Excel 中间产物
- 这里只有这里能做最终汇总和正式发布

## 2. Mac Mini：辅助同步节点

Mac Mini 不跑正式数据生产，只跑这些辅助脚本：

- `~/sync_to_server.sh`
- `~/latte_ops/run_daily_workflow.sh`（实际是 sync wrapper）
- `~/Library/LaunchAgents/com.latte.daily-workflow.plist`

作用：

- 每小时从 Windows 主机拉取已生成的发布文件
- 每小时把发布文件同步到服务器
- 当 Windows 已产出新数据时，Mac Mini 作为稳定在线的同步器

Mac Mini 不承担：

- `daily_workflow.py`
- `build_all_json.py`
- `build_report.py`
- `image_task_runner.py`
- `wjx_data_tool/`
- `course_hours_fetch/`

## 3. 服务器：只接收发布副本

服务器只接收这些文件：

- `cloud/*.html`
- `cloud/data/*.json`
- `cloud/data/*.csv`
- `cloud/reports/*.html`
- `cloud/company-site.conf`（仅在更新 Nginx 配置时）

服务器不部署这些目录或脚本：

- `wjx_data_tool/`
- `course_hours_fetch/`
- `output/`
- `logs/`
- `browser_data/`
- `image_task_runner.py`
- `build_all_json.py`
- `build_report.py`

## 4. 手动工具 / 非生产项

只保留手动用途，不进入正式定时链路：

- `run_workflow.py`
- `watch_workflow.bat`
- `create_shortcut.ps1`
- `dianping/`
- `browser_data_dianping/`
- `test_wechat.py`
- `inspect_wechat.py`
- `agent_runner.py`
- `main.py`
- `app.py`

## 5. 正式定时框架

- Windows 主机：
  - 任务名：`LATTE-DailyWorkflow-Hourly`
  - 时间：每天 09:00 到 23:00，每小时一次
  - 入口：`ops/windows/run_daily_workflow.ps1`

- Mac Mini：
  - launchd 标签：`com.latte.daily-workflow`
  - 时间：每天 09:00 到 23:00，每小时一次
  - 实际执行：`~/sync_to_server.sh`

- 服务器：
  - 不配置业务数据定时任务

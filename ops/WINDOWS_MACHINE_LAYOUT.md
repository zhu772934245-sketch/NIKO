# LATTE 生产机器布置

## 本机 Windows 主机

角色：

- 唯一正式数据源
- 唯一正式汇总机
- 唯一正式发布机
- 唯一定时任务入口

必须保留并运行：

- `daily_workflow.py`
- `build_all_json.py`
- `deploy_to_server.bat`
- `backup_online_site.py`
- `image_task_runner.py`
- `task_pipeline.py`
- `iwod_service.py`
- `course_hours_fetch/`
- `wjx_data_tool/`
- `cloud/`
- `output/`

定时任务：

- `LATTE-DailyWorkflow-Hourly`
- 每天 `09:00`
- 每小时一次
- 重复到 `23:00`

## macmini

角色：

- 辅助同步节点
- 备用浏览器登录环境
- 不作为正式真相源

建议放置：

- `~/sync_to_server.sh`
- `ops/macmini/run_daily_workflow.sh`
- `ops/macmini/com.latte.daily-workflow.plist`
- `ops/macmini/install_launchd.sh`

定时方式：

- `launchd`
- 每天 9 点到 23 点整点触发

注意：

- Mac Mini 只负责把 Windows 主机已生成的发布文件同步到服务器
- 结果仍以 Windows 主机最终生成与发布为准

## 服务器

角色：

- 静态站点发布层
- 上传接口
- 任务状态接口

服务器只放：

- `cloud/*.html`
- `cloud/data/*.json`
- `cloud/reports/*.html`

不在服务器执行：

- OCR
- Playwright 采集
- Excel 大量处理
- 最终汇总

# 今天部署清单

## 目标

今天只做高收益、低风险动作，不做大规模重构。

目标是先把运行机制固定，再开始分机器执行。

## 今天必须完成

### 1. 确认主机为唯一正式数据源

确认以下目录只以主机版本为准：

- `c:\ai_worker\wjx_data_tool\data`
- `c:\ai_worker\course_hours_fetch\output`
- `c:\ai_worker\output`
- `c:\ai_worker\cloud\data`
- `c:\ai_worker\cloud\reports`

### 2. 确认服务器只保留发布副本

服务器只接收：

- `cloud/*.html`
- `cloud/data/*.json`
- `cloud/reports/*.html`

不在服务器做正式计算。

### 3. 确认 Mac mini 只做辅助执行

先不让 Mac mini 保存正式数据。

如果今天要让 Mac mini 参与，只让它做：

- 问卷星采集
- 课时抓取

并要求结果回主机。

### 4. 统一主机运行入口

今天先默认只从主机发起：

- `python run_workflow.py`

或者按分步方式：

- `python -m wjx_data_tool.main all`
- `python course_hours_fetch\iwod_fetch_sessions.py --period today`
- `python course_hours_fetch\iwod_fetch_sessions.py --period month`
- `python course_hours_fetch\build_staff_admin_course_json.py`
- `python image_task_runner.py`
- `python build_staff_revenue_json.py`
- `python build_all_json.py`
- `python build_report.py`

### 5. 发布前检查 4 个核心文件

发布前至少确认这四个文件已更新：

- `cloud/data/staff-resources.json`
- `cloud/data/staff-admin-course-hours.json`
- `cloud/data/staff-revenue.json`
- `cloud/data/staff-aggregates.json`

### 6. 发布到服务器

今天发布时，至少同步：

- `cloud/data/*.json`
- `cloud/staff-admin.html`
- `cloud/staff-resources.html`
- `cloud/staff-daily-all.html`
- `cloud/reports/*.html`

## 今天建议完成

### 7. 梳理日志查看位置

主机重点看：

- `logs/`
- `wjx_data_tool/logs/`
- `output/`

MacBook 只负责查看，不负责改正式数据。

### 8. 记录一次完整跑通结果

今天至少保留一轮：

- 运行时间
- 哪些脚本成功
- 哪些文件已发布
- 哪一步出错

## 今天先不要做

- 多机双向同步正式数据
- 在服务器上直接跑重任务
- 在 MacBook 上运行生产脚本
- 同时改部署结构和业务逻辑

## 完成标准

满足以下条件就算今天目标达成：

- 项目角色边界已固定
- 主机是唯一正式数据源
- 服务器只做发布
- 有一份正式运行手册
- 有一份当天执行清单

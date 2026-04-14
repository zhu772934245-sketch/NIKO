# LATTE 多机运行手册

> 最后更新：2026-04-13

## 1. 当前目标

本项目按”Mac mini 常驻采集 + 主机处理构建 + 服务器发布 + MacBook 查看”的机制运行。

目标：

- 所有正式数据只存放在主机 `c:\ai_worker`
- Mac mini 承担所有浏览器采集任务（WJX、IWOD），定时运行，自动回传
- 主机专注：AI识别、JSON构建、报告生成、最终发布
- 服务器：轻量发布层 + Mac mini 回传暂存区（内存有限，不承担计算）
- MacBook：只读查看终端

## 0. 服务器配置说明

**服务器规格：2核 701MB 内存，无 Swap（已于 2026-04-13 添加 512MB Swap）**

已运行服务（不可再增加重型任务）：
- Nginx（静态发布）
- Flask server_app.py（上传接口 + 任务状态）
- xray + v2ray（代理，共占 ~172MB）
- AliYunDun（阿里云监控，~32MB）

暂存目录（Mac mini 回传用）：`~/latte_sync/`
- `~/latte_sync/wjx_data/data/`
- `~/latte_sync/course_hours/`
- `~/latte_sync/last_sync.txt`（最后同步时间戳）

## 2. 机器职责

### 主机

角色：唯一正式数据源、唯一最终汇总机、唯一生产执行中心

正式数据目录：

- `c:\ai_worker\wjx_data_tool\data`
- `c:\ai_worker\course_hours_fetch\output`
- `c:\ai_worker\output`
- `c:\ai_worker\cloud\data`
- `c:\ai_worker\cloud\reports`

主要职责：

- 问卷星数据主流程
- IWOD 课时抓取与课时 JSON 生成
- 图片任务识别与执行
- 业绩 JSON 生成
- 总聚合 JSON 生成
- 周报/月报 HTML 生成
- 将最终可发布文件同步到服务器

默认应在主机运行的脚本：

- `run_workflow.py`
- `wjx_data_tool/main.py`
- `course_hours_fetch/iwod_fetch_sessions.py`
- `course_hours_fetch/build_staff_admin_course_json.py`
- `image_task_runner.py`
- `task_pipeline.py`
- `build_staff_revenue_json.py`
- `build_all_json.py`
- `build_report.py`

### Mac mini

角色：**常驻采集节点**（从"备用"升级为"固定职责"）

定时任务（参考 `mac_mini/crontab.txt`）：
- 08:30 / 13:00 / 20:30 自动运行 `mac_mini/collect_and_sync.sh`
- 采集完成后自动 rsync 到服务器暂存区 `~/latte_sync/`

负责采集：
- 问卷星全链路（`wjx_data_tool/`）
- IWOD 课时抓取（`course_hours_fetch/`）

原则：
- 不保存正式业务数据
- 不作为最终汇总机
- 不作为最终发布机
- 采集结果必须通过服务器暂存区回传主机

### 服务器

角色：发布层、轻量接口层

只存放发布副本：

- `cloud/*.html`
- `cloud/data/*.json`
- `cloud/reports/*.html`

适合承担：

- Nginx 静态站点
- 上传接口
- 任务状态接口
- 对外访问入口

禁止承担：

- OCR
- 本地模型
- Playwright 重采集
- Excel 大量处理
- 最终聚合计算

### MacBook

角色：只读预览终端

只用于：

- 打开网页
- 看日志
- SSH 巡检
- 必要时手动触发少量命令

不用于：

- 常驻采集
- 正式数据存储
- 最终汇总

## 3. 核心规则

### 3.1 唯一正式数据源

只有主机上的以下目录是正式版本：

- `wjx_data_tool/data`
- `course_hours_fetch/output`
- `output`
- `cloud/data`
- `cloud/reports`

任何其他机器上的同类目录都视为临时副本或缓存，不视为正式数据。

### 3.2 唯一最终汇总入口

最终汇总与发布前处理，只能由主机执行。

主机负责最终生成：

- `cloud/data/staff-resources.json`
- `cloud/data/staff-admin-course-hours.json`
- `cloud/data/staff-revenue.json`
- `cloud/data/staff-aggregates.json`
- `cloud/reports/*.html`

### 3.3 服务器只接收发布副本

服务器上的网页和 JSON 仅用于展示，不作为主数据来源。

若服务器文件与主机不一致，以主机为准。

## 4. 推荐数据流

### 标准数据流（Mac mini 协同模式）

```
Mac mini 定时采集（08:30 / 13:00 / 20:30）
    ↓ rsync
服务器暂存区（~/latte_sync/）
    ↓ 主机拉取
主机：pull_from_mac_mini.sh
    ↓
主机：build_all_json.py → 生成 JSON
    ↓
主机：deploy_to_server.bat → 发布
    ↓
MacBook 访问 lattehncs.xyz 查看结果
```

启动命令（Mac mini 数据已就绪时）：
```
python run_workflow.py --use-mac-mini
```

### 降级数据流（主机独立模式，Mac mini 不可用时）

```
python run_workflow.py
```
主机本地执行所有采集，行为与原来完全一致。

## 5. 每类任务应该在哪跑

### 必须在主机运行

- 图片识别和图片任务执行
- IWOD 会员动作执行
- 业绩 JSON 构建
- 总聚合 JSON 构建
- 周报/月报生成
- 正式发布前的最终检查

### 可由 Mac mini 临时代跑

- 问卷星抓取
- 课时抓取
- 需要浏览器登录态的辅助采集

前提：

- 结果回到主机
- 主机重新执行正式构建

### 必须在服务器运行

- 网站静态页面发布
- 上传接口
- 任务状态接口
- Nginx 路由

## 6. 当前项目运行顺序

### 方案 A：统一入口

优先使用主机上的：

- `python run_workflow.py`

### 方案 B：分步运行

1. 问卷星
   - `python -m wjx_data_tool.main all`
2. 课时
   - `python course_hours_fetch\iwod_fetch_sessions.py --period today`
   - `python course_hours_fetch\iwod_fetch_sessions.py --period month`
   - `python course_hours_fetch\build_staff_admin_course_json.py`
3. 图片任务
   - `python image_task_runner.py`
4. 汇总
   - `python build_staff_revenue_json.py`
   - `python build_all_json.py`
   - `python build_report.py`
5. 发布
   - `deploy_to_server.bat`

## 7. 今天先完成的事项

### 必做

- 固定“主机为唯一正式数据源”的规则
- 固定机器职责
- 固定主机为最终汇总和发布入口
- 检查服务器只发布副本，不承载正式数据
- 补充并统一运行说明

### 接着做

- 梳理 Mac mini 代跑任务的回传方式
- 统一发布清单
- 明确日志查看入口

### 暂时不要做

- 多机同时写同一份正式数据
- 把服务器改成主数据仓库
- 在 MacBook 上运行正式生产链路

## 8. 发布清单

当前发布至少应包含：

- `cloud/data/staff-revenue.json`
- `cloud/data/staff-resources.json`
- `cloud/data/staff-admin-course-hours.json`
- `cloud/data/staff-aggregates.json`
- `cloud/staff-admin.html`
- `cloud/staff-resources.html`
- `cloud/staff-daily-all.html`
- `cloud/reports/*.html`

## 9. 当前结论

从今天开始，本项目按以下原则运行：

- 主机是真相源
- Mac mini 是辅助节点
- 服务器是发布层
- MacBook 是查看层

后续所有部署、脚本调整、同步规则，都以这份机制为准。

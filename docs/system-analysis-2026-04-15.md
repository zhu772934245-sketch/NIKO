# LATTE AI System 系统架构分析
> 梳理日期：2026-04-15

---

## 1. 整体架构

```
Mac Mini（采集节点）
    ↓ rsync
服务器 lattehncs.xyz（暂存 + 发布层）
    ↓ scp / 直接推
Windows 主机 C:\ai_worker（唯一正式数据源）
    ↓ scp deploy
服务器 /var/www/company-site/（网站展示）
```

---

## 2. 各机器职责

### Windows 主机（C:\ai_worker）

- **角色**：唯一正式数据源、唯一最终汇总机、唯一生产执行中心
- **定时任务**：Windows 计划任务 `LATTE-DailyWorkflow-Hourly`，每小时整点运行（09:00-24:00），凌晨 0 点补跑昨天
- **执行脚本**：`ops/windows/run_daily_workflow.ps1` → `daily_workflow.py`

每小时执行步骤：
1. 从服务器暂存区拉取 Mac Mini 问卷星数据
2. 处理服务器图片任务（OCR 识别 + 业绩录入 → `output/daily_tasks_*.xlsx`）
3. 从服务器暂存区拉取 Mac Mini 课时数据
4. `build_all_json.py` 汇总构建 → `deploy_to_server` 发布

### Mac Mini（/var/root/ai_worker）

- **角色**：常驻采集节点
- **定时任务**：crontab，每小时整点（09:00-24:00）
- **执行脚本**：`mac_mini/collect_and_sync.sh`

每小时执行内容：
1. `wjx_data_tool/main.py all` — 问卷星全链路采集
2. `course_hours_fetch/iwod_fetch_sessions.py --period today/month` — IWOD 课时抓取
3. `course_hours_fetch/build_staff_admin_course_json.py` — 课时 JSON 构建
4. rsync 推送到服务器暂存区 `~/latte_sync/`

### 服务器（lattehncs.xyz）

- **角色**：发布层 + 暂存中转层
- **常驻进程**：Nginx（静态站点）+ `server_app.py` Flask（上传接口 + 任务状态 API）
- **暂存区**：`~/latte_sync/wjx_data/` + `~/latte_sync/course_hours/`
- **发布区**：`/var/www/company-site/data/`（由主机推入）
- **规格**：2 核 701MB 内存 + 512MB Swap，不承担计算任务

### MacBook

- **角色**：只读查看终端（SSH 巡检、浏览器查看）

---

## 3. 三条数据线来源

| 数据 | 采集方式 | 来源机器 | 最终文件 |
|---|---|---|---|
| 问卷星资源数据 | Playwright 自动化 | Mac Mini | `cloud/data/staff-resources.json` |
| IWOD 课时数据 | Playwright 自动化 | Mac Mini | `cloud/data/staff-admin-course-hours.json` |
| 业绩/营收数据 | 图片 OCR 识别 | Windows 主机 | `cloud/data/staff-revenue.json` |
| 汇总聚合 | build_all_json.py | Windows 主机 | `cloud/data/staff-aggregates.json` |

---

## 4. 重要依赖关系

- `coach_config.py` — 教练名称映射，被 `course_hours_fetch/` 和 `build_all_json.py` 共同依赖
- `business_date.py` — 营业日推断，被 `build_all_json.py` 和 `build_staff_revenue_json.py` 依赖
- `monthly_target_extractor.py` — 月度目标提取，被 `build_all_json.py` 依赖
- `browser_data/` — IWOD 登录 session（Mac Mini 上），不可删除

---

## 5. 数据修改原则

| 修改类型 | 应在哪改 |
|---|---|
| 教练名称映射错误 | `coach_config.py`（永久生效） |
| 某天课时数据有误 | 主机 `course_hours_fetch/output/` CSV，改完立即构建发布，当天不要再拉 Mac Mini 数据 |
| IWOD 系统原始数据录错 | 去 IWOD 后台改，等 Mac Mini 下次采集自动更新 |
| 业绩数据有误 | 主机 `output/daily_tasks_*.xlsx` |

---

## 6. 服务器最后更新时间确认（2026-04-15 核查）

```
/var/www/company-site/data/*.json  →  Apr 14 23:25（主机推入）
~/latte_sync/last_sync.txt         →  2026-04-15 00:09:46（Mac Mini，wjx=1 iwod=1）
workflow-status.json               →  Apr 15 00:00（主机写入）
```

---

## 7. 本次清理操作记录（2026-04-15）

**Mac Mini 清理：**
- 卸载并删除 `com.latte.daily-workflow` launchd 任务
- 删除 `/Users/niko/latte_ops/`（同步调度层，已故障且冗余）
- 删除 `/Users/niko/latte_ops_source/`（部署模板，未在用）

**原因：**
- `latte_ops` 同步任务因 `/tmp/latte_publish` 权限问题（root:wheel）长期失败
- 服务器数据实际由 Windows 主机 `daily_workflow.py` 直接推送，`latte_ops` 已完全冗余
- 保留的任务：`com.latte.ops-platform`（port 8092）、`com.latte.qwen-tunnel`（Ollama 隧道）

---

## 8. 核心原则

- **主机是唯一真相源**
- **Mac Mini 只采集，不汇总，不发布**
- **服务器只接收发布副本，不承担计算**
- **MacBook 只读查看**

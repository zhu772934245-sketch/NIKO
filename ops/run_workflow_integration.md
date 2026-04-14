# run_workflow Integration

`run_workflow.py` 目前在主机仓库里，不在这份本地仓库中。  
这份文档说明主机上的 workflow 如何接入统一记忆。

## 目标

让 `run_workflow.py` 在执行过程中自动写入：

- `runtime/tasks/<task_id>.json`
- `runtime/runs/<date>/<run_id>.json`

这样无论从哪台机器、哪个 VS Code 打开项目，入口都能看到：

- 当前 workflow 跑到哪一步
- 哪一步失败
- 产物路径是什么
- 上次执行结果是什么

## 建议接入方式

在主机上的 `run_workflow.py` 顶部加入：

```python
from datetime import datetime
from control_center.workflow_hooks import WorkflowTracker
```

创建 tracker：

```python
run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
task_id = f"daily_workflow_{TODAY}"

tracker = WorkflowTracker(
    task_id=task_id,
    title=f"LATTE 每日工作流 {TODAY}",
    source="main_host",
    entrypoint="run_workflow.py",
    run_id=run_id,
    summary="开始执行每日工作流",
    context={"use_mac_mini": USE_MAC_MINI, "target_date": TODAY},
)
```

## Step 写法示例

```python
tracker.start_step("step_1_clear_today_files", message="清空今日中间文件")
clear_today_files()
tracker.finish_step("step_1_clear_today_files", message="清空完成")
```

如果失败：

```python
try:
    tracker.start_step("step_2_pull_mac_mini", message="拉取 Mac mini 数据")
    pull_from_mac_mini()
    tracker.finish_step("step_2_pull_mac_mini", message="拉取完成")
except Exception as exc:
    tracker.finish_step(
        "step_2_pull_mac_mini",
        status="failed",
        message=str(exc),
    )
    tracker.fail(
        summary="每日工作流失败",
        error=str(exc),
        step="step_2_pull_mac_mini",
    )
    raise
```

## 产物记录示例

```python
tracker.add_artifact(str(PROJECT_ROOT / "cloud" / "data" / "workflow-status.json"))
tracker.add_artifact(str(PROJECT_ROOT / "cloud" / "data" / "staff-aggregates.json"))
```

## 最终完成

```python
tracker.complete(
    status="done",
    summary="每日工作流完成",
    outputs={"preview_url": "http://localhost:8080"},
)
```

## 接下来

接完 `run_workflow.py` 之后，再接：

1. `image_task_runner.py`
2. `process_pending_tasks.py`
3. Mac mini 的 `collect_and_sync.sh` 对应的 Python 包装层


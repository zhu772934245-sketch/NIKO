from __future__ import annotations

import argparse
import json
from pathlib import Path

from control_center.models import RunRecord, TaskRecord
from control_center.store import (
    PROJECT_MEMORY_PATH,
    TASK_INDEX_PATH,
    ensure_layout,
    list_recent_runs,
    load_project_memory,
    load_task,
    machine_name,
    save_run,
    save_task,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified control-center entrypoint")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Create shared layout and seed files")
    init_parser.add_argument("--force", action="store_true", help="Rewrite seed files")

    create_parser = subparsers.add_parser("create-task", help="Create or update a task record")
    create_parser.add_argument("task_id")
    create_parser.add_argument("title")
    create_parser.add_argument("--source", default="manual")
    create_parser.add_argument("--status", default="pending")
    create_parser.add_argument("--summary", default="")
    create_parser.add_argument("--tags", nargs="*", default=[])
    create_parser.add_argument("--context", default="{}", help="JSON object")

    run_parser = subparsers.add_parser("log-run", help="Write a run record")
    run_parser.add_argument("run_id")
    run_parser.add_argument("task_id")
    run_parser.add_argument("entrypoint")
    run_parser.add_argument("--status", default="started")
    run_parser.add_argument("--summary", default="")
    run_parser.add_argument("--inputs", default="{}")
    run_parser.add_argument("--outputs", default="{}")
    run_parser.add_argument("--errors", default="[]")

    show_parser = subparsers.add_parser("show", help="Show memory, tasks, or runs")
    show_parser.add_argument("target", choices=["memory", "tasks", "runs"])
    show_parser.add_argument("--task-id")
    show_parser.add_argument("--limit", type=int, default=10)
    return parser


def seed_file(path: Path, content: str, force: bool) -> None:
    if path.exists() and not force:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def init_layout(force: bool) -> None:
    ensure_layout()
    seed_file(
        PROJECT_MEMORY_PATH,
        json.dumps(
            {
                "project": "LATTE ops multi-machine control center",
                "last_updated": "",
                "machines": {
                    "macbook": {"role": "observer", "notes": "VS Code + human approvals"},
                    "mac_mini": {"role": "control_center", "notes": "scheduler, sync, local brain"},
                    "main_host": {"role": "executor", "notes": "playwright, IWOD, OCR, local qwen"},
                    "server": {"role": "gateway", "notes": "upload entry, sync staging, web data"},
                },
                "known_facts": [
                    "主机支持 --use-mac-mini 协同模式",
                    "Mac mini 负责采集并推送到服务器暂存区",
                    "主机负责执行 workflow 和生成 JSON",
                    "服务器既是上传入口也是同步中转站",
                ],
                "active_risks": [],
                "open_questions": [],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        force,
    )
    seed_file(
        TASK_INDEX_PATH,
        "[]\n",
        force,
    )
    seed_file(
        PROJECT_MEMORY_PATH.parent / "decisions.md",
        "# Decisions\n\n- 统一入口使用 `control_center.py`\n- 共享记忆写入 `ops/` 和 `runtime/`\n",
        force,
    )
    seed_file(
        PROJECT_MEMORY_PATH.parent / "handover.md",
        "# Handover\n\n- 当前目标：把多机、多模型流程收束到单一入口。\n- 下一步：让 workflow/image task 都写入统一 task/run 记录。\n",
        force,
    )


def cmd_create_task(args: argparse.Namespace) -> None:
    task = TaskRecord(
        task_id=args.task_id,
        title=args.title,
        source=args.source,
        status=args.status,
        summary=args.summary,
        tags=args.tags,
        context=json.loads(args.context),
    )
    path = save_task(task)
    print(path)


def cmd_log_run(args: argparse.Namespace) -> None:
    run = RunRecord(
        run_id=args.run_id,
        task_id=args.task_id,
        machine=machine_name(),
        entrypoint=args.entrypoint,
        status=args.status,
        summary=args.summary,
        inputs=json.loads(args.inputs),
        outputs=json.loads(args.outputs),
        errors=json.loads(args.errors),
    )
    path = save_run(run)
    print(path)


def cmd_show(args: argparse.Namespace) -> None:
    if args.target == "memory":
        print(json.dumps(load_project_memory(), ensure_ascii=False, indent=2))
        return
    if args.target == "tasks":
        if args.task_id:
            print(json.dumps(load_task(args.task_id), ensure_ascii=False, indent=2))
        else:
            print(json.dumps(json.loads(TASK_INDEX_PATH.read_text(encoding="utf-8")), ensure_ascii=False, indent=2))
        return
    if args.target == "runs":
        print(json.dumps(list_recent_runs(limit=args.limit), ensure_ascii=False, indent=2))


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "init":
        init_layout(force=args.force)
        print("initialized")
    elif args.command == "create-task":
        cmd_create_task(args)
    elif args.command == "log-run":
        cmd_log_run(args)
    elif args.command == "show":
        cmd_show(args)


if __name__ == "__main__":
    main()

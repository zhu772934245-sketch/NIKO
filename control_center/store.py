from __future__ import annotations

import json
import socket
from datetime import date
from pathlib import Path
from typing import Any

from .models import RunRecord, TaskRecord, now_iso


PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPS_DIR = PROJECT_ROOT / "ops"
RUNTIME_DIR = PROJECT_ROOT / "runtime"
TASKS_DIR = RUNTIME_DIR / "tasks"
RUNS_DIR = RUNTIME_DIR / "runs"
MEMORY_DIR = RUNTIME_DIR / "memory"
ARTIFACTS_DIR = RUNTIME_DIR / "artifacts"

PROJECT_MEMORY_PATH = OPS_DIR / "project_memory.json"
TASK_INDEX_PATH = TASKS_DIR / "index.json"


def ensure_layout() -> None:
    for path in [OPS_DIR, TASKS_DIR, RUNS_DIR, MEMORY_DIR, ARTIFACTS_DIR]:
        path.mkdir(parents=True, exist_ok=True)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def machine_name() -> str:
    return socket.gethostname()


def today_runs_dir() -> Path:
    return RUNS_DIR / date.today().isoformat()


def task_path(task_id: str) -> Path:
    return TASKS_DIR / f"{task_id}.json"


def run_path(run_id: str) -> Path:
    return today_runs_dir() / f"{run_id}.json"


def load_project_memory() -> dict[str, Any]:
    return load_json(PROJECT_MEMORY_PATH, {})


def load_task_index() -> list[dict[str, Any]]:
    return load_json(TASK_INDEX_PATH, [])


def save_task(task: TaskRecord) -> Path:
    ensure_layout()
    task.updated_at = now_iso()
    path = task_path(task.task_id)
    save_json(path, task.to_dict())

    index = load_task_index()
    slim = {
        "task_id": task.task_id,
        "title": task.title,
        "source": task.source,
        "status": task.status,
        "updated_at": task.updated_at,
        "summary": task.summary,
    }
    index = [item for item in index if item.get("task_id") != task.task_id]
    index.insert(0, slim)
    save_json(TASK_INDEX_PATH, index)
    return path


def load_task(task_id: str) -> dict[str, Any]:
    return load_json(task_path(task_id), {})


def save_run(run: RunRecord) -> Path:
    ensure_layout()
    run.updated_at = now_iso()
    if run.status in {"success", "failed", "done"} and not run.finished_at:
        run.finished_at = run.updated_at
    path = run_path(run.run_id)
    save_json(path, run.to_dict())
    return path


def list_recent_runs(limit: int = 10) -> list[dict[str, Any]]:
    ensure_layout()
    runs: list[dict[str, Any]] = []
    for path in sorted(RUNS_DIR.glob("*/*.json"), reverse=True):
        runs.append(load_json(path, {}))
        if len(runs) >= limit:
            break
    return runs


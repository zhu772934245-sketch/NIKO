from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .models import RunRecord, TaskRecord
from .store import load_task, machine_name, save_run, save_task


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class WorkflowStep:
    name: str
    status: str = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class WorkflowTracker:
    """Thin persistence layer for workflow scripts on any machine."""

    def __init__(
        self,
        task_id: str,
        title: str,
        *,
        source: str,
        entrypoint: str,
        run_id: str,
        summary: str = "",
        context: dict[str, Any] | None = None,
        machine: str | None = None,
    ) -> None:
        self.task_id = task_id
        self.run_id = run_id
        self.entrypoint = entrypoint
        self.machine = machine or machine_name()
        self.task = TaskRecord(
            task_id=task_id,
            title=title,
            source=source,
            status="in_progress",
            summary=summary,
            context=context or {},
        )
        existing = load_task(task_id)
        if existing:
            self.task.steps = existing.get("steps", [])
            self.task.artifacts = existing.get("artifacts", [])
            self.task.context = {**existing.get("context", {}), **self.task.context}
            if not self.task.summary:
                self.task.summary = existing.get("summary", "")

        self.run = RunRecord(
            run_id=run_id,
            task_id=task_id,
            machine=self.machine,
            entrypoint=entrypoint,
            status="started",
            summary=summary,
            inputs=self.task.context,
        )
        self._persist()

    def _persist(self) -> None:
        save_task(self.task)
        save_run(self.run)

    def start_step(self, name: str, *, message: str = "", details: dict[str, Any] | None = None) -> None:
        step = WorkflowStep(
            name=name,
            status="in_progress",
            started_at=now_iso(),
            message=message,
            details=details or {},
        )
        self.task.steps.append(step.to_dict())
        self.run.summary = f"{name} in progress"
        self.run.status = "in_progress"
        self._persist()

    def finish_step(
        self,
        name: str,
        *,
        status: str = "done",
        message: str = "",
        details: dict[str, Any] | None = None,
    ) -> None:
        for step in reversed(self.task.steps):
            if step.get("name") == name and step.get("status") in {"pending", "in_progress"}:
                step["status"] = status
                step["finished_at"] = now_iso()
                if message:
                    step["message"] = message
                if details:
                    step["details"] = {**step.get("details", {}), **details}
                break
        self.run.summary = message or f"{name} {status}"
        self.run.status = "in_progress" if status not in {"failed"} else "failed"
        if status == "failed":
            self.run.errors.append(
                {
                    "step": name,
                    "message": message,
                    "details": details or {},
                }
            )
        self._persist()

    def add_artifact(self, path: str) -> None:
        if path not in self.task.artifacts:
            self.task.artifacts.append(path)
        self._persist()

    def update_summary(self, summary: str) -> None:
        self.task.summary = summary
        self.run.summary = summary
        self._persist()

    def complete(
        self,
        *,
        status: str = "done",
        summary: str = "",
        outputs: dict[str, Any] | None = None,
    ) -> None:
        self.task.status = status
        self.run.status = "success" if status == "done" else status
        self.run.finished_at = now_iso()
        if summary:
            self.task.summary = summary
            self.run.summary = summary
        if outputs:
            self.run.outputs.update(outputs)
        self._persist()

    def fail(
        self,
        *,
        summary: str,
        error: str,
        step: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.task.status = "failed"
        self.task.summary = summary
        self.run.status = "failed"
        self.run.summary = summary
        self.run.finished_at = now_iso()
        self.run.errors.append(
            {
                "step": step or "",
                "message": error,
                "details": details or {},
            }
        )
        self._persist()


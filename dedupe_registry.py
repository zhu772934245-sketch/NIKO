from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path


OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)
REGISTRY_FILE = OUTPUT_DIR / "processed_task_registry.json"


def _read_registry() -> dict[str, dict[str, object]]:
    if not REGISTRY_FILE.exists():
        return {}
    try:
        return json.loads(REGISTRY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_registry(data: dict[str, dict[str, object]]) -> None:
    REGISTRY_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _normalize_amount(value: object) -> str:
    if value in (None, ""):
        return ""
    try:
        return f"{float(value):.2f}"
    except Exception:
        return str(value).strip()


def task_identity_keys(task: dict) -> list[str]:
    server_task_id = str(task.get("server_task_id") or "").strip()
    if server_task_id:
        return [f"server_task:{server_task_id}"]

    base = [
        str(task.get("action") or "").strip(),
        str(task.get("store") or "").strip(),
        str(task.get("coach") or "").strip(),
        str(task.get("member_name") or "").strip(),
        str(task.get("phone") or "").strip(),
        str(task.get("card_name") or "").strip(),
        _normalize_amount(task.get("amount")),
        str(task.get("days") or "").strip(),
        str(task.get("source") or "").strip(),
        str(task.get("trial_date") or "").strip(),
        str(task.get("raw_text") or "").strip(),
    ]
    digest = hashlib.sha1("|".join(base).encode("utf-8")).hexdigest()
    return [f"fingerprint:{digest}"]


def find_processed_task(task: dict) -> dict[str, object] | None:
    registry = _read_registry()
    for key in task_identity_keys(task):
        if key in registry:
            return registry[key]
    return None


def mark_task_processed(task: dict, result: str = "") -> None:
    registry = _read_registry()
    payload = {
        "processed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "action": str(task.get("action") or "").strip(),
        "store": str(task.get("store") or "").strip(),
        "member_name": str(task.get("member_name") or "").strip(),
        "phone": str(task.get("phone") or "").strip(),
        "card_name": str(task.get("card_name") or "").strip(),
        "result": result,
    }
    for key in task_identity_keys(task):
        registry[key] = payload
    _write_registry(registry)

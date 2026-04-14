from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
RUNTIME_DIR = PROJECT_ROOT / "runtime"
TASKS_DIR = RUNTIME_DIR / "tasks"
RUNS_DIR = RUNTIME_DIR / "runs"
WORKFLOW_FILES = [
    PROJECT_ROOT / "cloud" / "data" / "workflow-status.json",
    PROJECT_ROOT / "cloud" / "data" / "workflow-latest.log",
]

DEFAULT_SERVER = "admin@lattehncs.xyz"
TARGETS = {
    "internal": "/home/admin/latte_server/data/runtime",
    "public": "/var/www/company-site/data/runtime",
}
SSH_COMMON_OPTS = [
    "-o",
    "BatchMode=yes",
    "-o",
    "StrictHostKeyChecking=no",
    "-o",
    "ConnectTimeout=10",
]


def run_cmd(cmd: list[str], *, dry_run: bool = False, timeout_sec: int = 120) -> int:
    print("$", " ".join(cmd))
    if dry_run:
        return 0
    try:
        result = subprocess.run(cmd, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        print(f"[error] command timeout after {timeout_sec}s")
        return 124
    return result.returncode


def collect_runtime_files(include_all_runs: bool) -> list[Path]:
    files: list[Path] = []
    files.extend(sorted(TASKS_DIR.glob("*.json")))

    if include_all_runs:
        run_files = sorted(RUNS_DIR.glob("*/*.json"))
    else:
        run_files = sorted((RUNS_DIR / date.today().isoformat()).glob("*.json"))

    files.extend(run_files)
    files.extend(write_run_indexes(run_files))

    files.extend([p for p in WORKFLOW_FILES if p.exists()])
    return files


def write_run_indexes(run_files: list[Path]) -> list[Path]:
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    grouped: dict[str, list[dict]] = {}
    flat: list[dict] = []

    for path in run_files:
        if path.name == "index.json":
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue

        try:
            rel = path.relative_to(RUNS_DIR)
            day = rel.parts[0]
        except Exception:
            continue

        item = {
            "date": day,
            "file": path.name,
            "run_id": data.get("run_id", ""),
            "task_id": data.get("task_id", ""),
            "status": data.get("status", ""),
            "updated_at": data.get("updated_at", ""),
            "summary": data.get("summary", ""),
            "machine": data.get("machine", ""),
            "entrypoint": data.get("entrypoint", ""),
        }
        grouped.setdefault(day, []).append(item)
        flat.append(item)

    flat.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    global_index = RUNS_DIR / "index.json"
    global_index.write_text(json.dumps(flat, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    created = [global_index]
    for day, items in grouped.items():
        items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
        day_dir = RUNS_DIR / day
        day_dir.mkdir(parents=True, exist_ok=True)
        day_index = day_dir / "index.json"
        day_index.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        created.append(day_index)
    return created


def destination_suffix(path: Path) -> str:
    if path.is_relative_to(TASKS_DIR):
        return f"tasks/{path.name}"
    if path.is_relative_to(RUNS_DIR):
        rel = path.relative_to(RUNS_DIR).as_posix()
        return f"runs/{rel}"
    if path in WORKFLOW_FILES:
        return f"workflow/{path.name}"
    raise ValueError(f"Unsupported file path: {path}")


def ensure_remote_dirs(server: str, base: str, files: list[Path], *, dry_run: bool) -> int:
    dirs = {f"{base}/tasks", f"{base}/workflow"}
    for path in files:
        suffix = destination_suffix(path)
        parent = suffix.rsplit("/", 1)[0]
        dirs.add(f"{base}/{parent}")

    mkdir_cmd = ["ssh", *SSH_COMMON_OPTS, server, "mkdir", "-p", *sorted(dirs)]
    return run_cmd(mkdir_cmd, dry_run=dry_run, timeout_sec=30)


def upload_files(server: str, base: str, files: list[Path], *, dry_run: bool) -> int:
    uploaded = 0
    for path in files:
        suffix = destination_suffix(path)
        remote = f"{server}:{base}/{suffix}"
        code = run_cmd(["scp", *SSH_COMMON_OPTS, str(path), remote], dry_run=dry_run, timeout_sec=120)
        if code != 0:
            print(f"[error] upload failed: {path} -> {remote}")
            return code
        uploaded += 1
    print(f"[ok] uploaded {uploaded} files to {base}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync runtime/workflow state to server")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="SSH server target")
    parser.add_argument(
        "--target",
        choices=["all", "internal", "public"],
        default="all",
        help="Remote target set",
    )
    parser.add_argument(
        "--today-only-runs",
        action="store_true",
        help="Sync only today's run files",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print commands only")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    include_all_runs = not args.today_only_runs
    files = collect_runtime_files(include_all_runs=include_all_runs)
    if not files:
        print("[warn] no runtime/workflow files found")
        return 1

    targets: list[str]
    if args.target == "all":
        targets = ["internal", "public"]
    else:
        targets = [args.target]

    print(f"[info] server={args.server} target={','.join(targets)} files={len(files)}")
    for path in files:
        print(f"  - {path}")

    for name in targets:
        base = TARGETS[name]
        code = ensure_remote_dirs(args.server, base, files, dry_run=args.dry_run)
        if code != 0:
            return code
        code = upload_files(args.server, base, files, dry_run=args.dry_run)
        if code != 0:
            return code

    print("[done] runtime sync completed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

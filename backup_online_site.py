from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from shutil import which


PROJECT_ROOT = Path(__file__).resolve().parent
BACKUP_ROOT = PROJECT_ROOT / "backups" / "online_site"
CLOUD_DIR = PROJECT_ROOT / "cloud"
REMOTE_HOST = "admin@lattehncs.xyz"
REMOTE_DIR = "/var/www/company-site"
REMOTE = f"{REMOTE_HOST}:{REMOTE_DIR}"
SCP_EXE = Path(which("scp") or r"C:\Windows\System32\OpenSSH\scp.exe")
SSH_EXE = Path(which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe")

LOCAL_PATHS = [
    CLOUD_DIR,
    PROJECT_ROOT / "build_all_json.py",
    PROJECT_ROOT / "deploy_to_server.bat",
    PROJECT_ROOT / "daily_workflow.py",
    PROJECT_ROOT / "run_workflow.py",
    PROJECT_ROOT / "company-site.remote.conf",
]


def copy_local_snapshot(target_dir: Path) -> list[str]:
    copied: list[str] = []
    local_dir = target_dir / "local"
    local_dir.mkdir(parents=True, exist_ok=True)

    for source in LOCAL_PATHS:
        if not source.exists():
            continue
        destination = local_dir / source.name
        if source.is_dir():
            shutil.copytree(source, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(source, destination)
        copied.append(str(source))

    return copied


def run_scp(args: list[str], log_file: Path, required: bool = True) -> bool:
    result = subprocess.run(
        [str(SCP_EXE), *args],
        cwd=PROJECT_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    if result.stdout:
        with log_file.open("a", encoding="utf-8") as fp:
            fp.write("$ scp " + " ".join(args) + "\n")
            fp.write(result.stdout + "\n")
    return result.returncode == 0 or not required


def copy_remote_snapshot(target_dir: Path, include_assets: bool = False) -> bool:
    remote_dir = target_dir / "remote_company_site"
    remote_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "remote_backup.log"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    remote_archive = f"/tmp/company-site-backup-{stamp}.tgz"
    local_archive = target_dir / "remote_company_site.tgz"

    top_level_patterns = [
        "-name '*.html'",
        "-name '*.conf'",
        "-name '*.csv'",
        "-name '*.md'",
        "-name '*.txt'",
    ]
    if include_assets:
        top_level_patterns.extend(
            [
                "-name '*.png'",
                "-name '*.jpg'",
                "-name '*.jpeg'",
                "-name '*.webp'",
                "-name '*.gif'",
                "-name '*.mp3'",
                "-name '*.wav'",
                "-name '*.mp4'",
            ]
        )
    find_expr = " -o ".join(top_level_patterns)
    remote_command = (
        f"cd {REMOTE_DIR} && "
        f"{{ find . -maxdepth 1 -type f \\( {find_expr} \\); "
        f"find data reports -type f 2>/dev/null; }} "
        f"| tar -czf {remote_archive} -T - && "
        f"ls -lh {remote_archive}"
    )

    with log_file.open("a", encoding="utf-8") as fp:
        fp.write("$ ssh " + remote_command + "\n")
    result = subprocess.run(
        [str(SSH_EXE), REMOTE_HOST, remote_command],
        cwd=PROJECT_ROOT,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
    )
    with log_file.open("a", encoding="utf-8") as fp:
        fp.write(result.stdout or "")
        fp.write("\n")
    if result.returncode != 0:
        return False

    ok = run_scp([f"{REMOTE_HOST}:{remote_archive}", str(local_archive)], log_file, required=True)
    subprocess.run(
        [str(SSH_EXE), REMOTE_HOST, f"rm -f {remote_archive}"],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if not ok:
        return False

    shutil.unpack_archive(str(local_archive), str(remote_dir))
    return True


def write_manifest(target_dir: Path, reason: str, local_paths: list[str], remote_ok: bool) -> None:
    manifest = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "reason": reason,
        "project_root": str(PROJECT_ROOT),
        "remote": REMOTE,
        "local_paths": local_paths,
        "remote_backup_ok": remote_ok,
    }
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup online site files and local workflow data.")
    parser.add_argument("--reason", default="manual", help="Reason written to manifest.json")
    parser.add_argument(
        "--local-only",
        action="store_true",
        help="Only copy local cloud/workflow files; skip remote scp pull.",
    )
    parser.add_argument(
        "--include-assets",
        action="store_true",
        help="Also copy top-level images/audio/video from the online site.",
    )
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target_dir = BACKUP_ROOT / stamp
    target_dir.mkdir(parents=True, exist_ok=True)

    print(f"[backup] Target: {target_dir}")
    local_paths = copy_local_snapshot(target_dir)
    print(f"[backup] Local snapshot copied: {len(local_paths)} item(s)")

    remote_ok = False
    if args.local_only:
        print("[backup] Remote snapshot skipped (--local-only)")
    else:
        print(f"[backup] Pull remote site: {REMOTE}")
        remote_ok = copy_remote_snapshot(target_dir, include_assets=args.include_assets)
        if remote_ok:
            print("[backup] Remote snapshot copied")
        else:
            print("[backup] Remote snapshot failed; see remote_backup_error.log")

    write_manifest(target_dir, args.reason, local_paths, remote_ok)
    print("[backup] Done")
    return 0 if args.local_only or remote_ok else 1


if __name__ == "__main__":
    sys.exit(main())

from __future__ import annotations

import argparse
import sys

from .calc_increment import calculate_increment
from .download_detail import download_questionnaire_details
from .fetch_list import fetch_questionnaire_list
from .logger import get_logger
from .merge_master import build_monthly_stats, merge_customer_master


logger = get_logger("wjx_main")


def preflight_session() -> None:
    """
    运行前检查 session 状态。
    - storage state 文件不存在 → 尝试从持久化 profile 静默刷新
    - 文件存在 → 直接使用（失效时 fetch/download 会自动重试）
    """
    from .config import STORAGE_STATE_FILE
    if not STORAGE_STATE_FILE.exists():
        logger.info("storage state 不存在，尝试自动刷新……")
        from .login import refresh_session
        ok = refresh_session(silent=False)
        if not ok:
            print(
                "\n[需要登录] storage state 不存在且自动刷新失败。\n"
                "请先运行：python -m wjx_data_tool.login\n"
                "扫码登录一次后，后续将自动保持登录状态。"
            )
            sys.exit(1)
    else:
        logger.info("storage state 存在，跳过预检（失效时会自动刷新）")


# ──────────────────────────────────────────────
# Step runners
# ──────────────────────────────────────────────

def run_fetch():
    output = fetch_questionnaire_list()
    print(f"[A] 快照已生成: {output}")
    return output


def run_increment():
    output = calculate_increment()
    print(f"[B] 新增量表已生成: {output}")
    return output


def run_download():
    files = download_questionnaire_details()
    print(f"[D] 下载完成，共 {len(files)} 个文件:")
    for f in files:
        print(f"    {f}")
    return files


def run_merge():
    output = merge_customer_master()
    print(f"[E] 总表已更新: {output}")
    return output


def run_stats():
    output = build_monthly_stats()
    print(f"[S] 月度统计已更新: {output}")
    return output


def run_abc():
    """A+B: 快照 → 新增量"""
    run_fetch()
    run_increment()
    logger.info("A+B 完成")


def run_de():
    """D+E: 下载明细 → 合并总表"""
    run_download()
    run_merge()
    logger.info("D+E 完成")


def run_all():
    """全链路: 快照 → 新增量 → 下载明细 → 合并总表"""
    run_fetch()
    run_increment()
    run_download()
    run_merge()  # merge already rebuilds monthly stats
    logger.info("全链路完成")


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

COMMANDS = {
    "fetch":     ("A  抓取问卷列表快照",           run_fetch),
    "increment": ("B  计算今日新增量",             run_increment),
    "ab":        ("AB 快照 + 新增量",              run_abc),
    "download":  ("D  下载当日新增答卷 Excel",     run_download),
    "merge":     ("E  合并明细到总表+新课资源表",   run_merge),
    "de":        ("DE 下载 + 合并",                run_de),
    "stats":     ("S  重新生成月度统计表",          run_stats),
    "all":       ("全链路 A+B+D+E+S",              run_all),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="问卷星数据工具",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    choices_help = "\n".join(f"  {k:12s}  {v[0]}" for k, v in COMMANDS.items())
    parser.add_argument(
        "command",
        nargs="?",
        default="ab",
        choices=list(COMMANDS.keys()),
        metavar="command",
        help=f"可用命令:\n{choices_help}\n默认: ab",
    )
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    command = args.command or "ab"

    preflight_session()

    _, fn = COMMANDS[command]
    try:
        fn()
    except Exception as exc:
        logger.error("命令 [%s] 失败: %s", command, exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""LeetCode Hot 100 刷题调度、新题抽取与间隔复习状态脚本；仅使用 Python 标准库。"""

import argparse
from pathlib import Path

from lc_core.catalog import (
    draw_questions,
    load_slugs,
    mark_question_done_in_lists,
    matches_group,
    question_link,
    read_questions,
)
from lc_core.config import (
    ACTIVE,
    ASSETS_DIR,
    DONE,
    GROUP_SPECS,
    HEADERS,
    HOT100_FILENAME,
    LEGACY_EXTRA_FILENAME,
    MISSING_LINK,
    PENDING,
    REVIEW_FILENAME,
    SKIPPED,
    SOLVED,
    ensure_data_files,
    paths_payload,
    resolve_runtime_config,
)
from lc_core.review import (
    read_due_reviews,
    read_review_completed,
    read_review_entries,
    read_review_stats,
    review_result,
)
from lc_core.workflow import (
    batch_date,
    draw,
    field,
    format_status,
    mark_solved,
    read_batches,
    skip_current,
    status_snapshot,
)

__all__ = [
    "ACTIVE",
    "ASSETS_DIR",
    "DONE",
    "GROUP_SPECS",
    "HEADERS",
    "HOT100_FILENAME",
    "LEGACY_EXTRA_FILENAME",
    "MISSING_LINK",
    "PENDING",
    "REVIEW_FILENAME",
    "SKIPPED",
    "SOLVED",
    "batch_date",
    "draw",
    "draw_questions",
    "ensure_data_files",
    "field",
    "format_status",
    "load_slugs",
    "mark_question_done_in_lists",
    "mark_solved",
    "matches_group",
    "paths_payload",
    "question_link",
    "read_batches",
    "read_due_reviews",
    "read_questions",
    "read_review_completed",
    "read_review_entries",
    "read_review_stats",
    "resolve_runtime_config",
    "review_result",
    "skip_current",
    "status_snapshot",
]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=None, help="临时覆盖刷题数据目录")
    parser.add_argument(
        "--force",
        action="store_true",
        help="仅与 --draw 联用：越过到期复习，并在今日批次完成后开新批",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="只读输出当前路由状态与生效路径（默认）")
    action.add_argument("--draw", action="store_true", help="清理旧批次并抽取或恢复当天新题；到期复习默认优先")
    action.add_argument("--skip", action="store_true", help="跳过当天正在解的新题并继续调度")
    action.add_argument("--mark-solved", metavar="题号", help="完成题单勾选、首次复习登记并标记为 ✅")
    action.add_argument(
        "--review-result",
        nargs=2,
        metavar=("题号", "pass|fail"),
        help="保存一轮旧题考核结果并推进复习阶段",
    )
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    try:
        if args.force and not args.draw:
            raise ValueError("--force 只与 --draw 联用。")

        config = resolve_runtime_config(args.data_dir)
        if args.draw:
            print(draw(config, force=args.force))
        elif args.skip:
            print(skip_current(config))
        elif args.mark_solved:
            print(mark_solved(config, args.mark_solved))
        elif args.review_result:
            print(review_result(config, args.review_result[0], args.review_result[1]))
        else:
            print(format_status(config))
    except (OSError, ValueError, KeyError, StopIteration) as error:
        parser.exit(1, f"lt-hot100 执行失败：{error}\n")


if __name__ == "__main__":
    main()

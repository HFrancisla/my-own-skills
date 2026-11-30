#!/usr/bin/env python3
"""抽取五题、保存随机顺序，并输出当前一道题；仅使用 Python 标准库。"""

import argparse
from pathlib import Path

from lc_core.catalog import (
    draw_questions,
    load_slugs,
    mark_question_done_in_lists,
    matches_group,
    question_link,
    read_questions,
    validate_hot100_set,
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
    OFFICIAL_HOT100_NUMBERS,
    PENDING,
    REVIEW_FILENAME,
    SKIPPED,
    SOLVED,
    format_paths,
    init_config,
    initialize_data_files,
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
    mark_noted,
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
    "OFFICIAL_HOT100_NUMBERS",
    "PENDING",
    "REVIEW_FILENAME",
    "SKIPPED",
    "SOLVED",
    "batch_date",
    "draw",
    "draw_questions",
    "field",
    "format_paths",
    "format_status",
    "init_config",
    "initialize_data_files",
    "load_slugs",
    "mark_noted",
    "mark_question_done_in_lists",
    "mark_solved",
    "matches_group",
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
    "validate_hot100_set",
]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="临时覆盖刷题数据目录；与 --init 联用时写入唯一 config.json",
    )
    parser.add_argument("--site-base-url", default=None, help="与 --init 联用：设置题目站点前缀（默认力扣中文站）")
    parser.add_argument(
        "--extra-list",
        action="append",
        default=None,
        metavar="路径",
        help="与 --init 联用：配置扩展题单；相对路径按 data_dir 解析，可重复传入",
    )
    parser.add_argument(
        "--reference-dir",
        action="append",
        default=None,
        metavar="目录",
        help="与 --init 联用：配置本地算法参考目录；相对路径按 data_dir 解析，可重复传入",
    )
    parser.add_argument(
        "--style-guide",
        default=None,
        metavar="文件",
        help="与 --init 联用：配置代码命名规范；相对路径按 data_dir 解析",
    )
    parser.add_argument(
        "--force-new",
        action="store_true",
        help="仅与 --draw 联用：用户明确要求先做新题时，允许越过到期复习",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--show-paths", action="store_true", help="只读输出初始化状态与全部生效路径")
    action.add_argument("--status", action="store_true", help="只读输出当前路由状态；无动作参数时默认执行")
    action.add_argument("--init", action="store_true", help="初始化或修复配置与必需数据文件；不覆盖已有记录")
    action.add_argument("--draw", action="store_true", help="抽取或恢复一道新题；📝 不阻塞，到期复习默认优先")
    action.add_argument("--new-batch", action="store_true", help="今天当前批次结束后显式再开一批新题，并越过到期复习")
    action.add_argument("--skip", action="store_true", help="明确跳过当前正在解的新题并继续本批下一题")
    action.add_argument("--mark-solved", metavar="题号", help="完成题单与首次复习登记后标记为 📝；仅表示缺题解笔记")
    action.add_argument("--mark-noted", metavar="题号", help="确认题解笔记已落盘后，将 📝 升级为 ✅；不改复习进度")
    action.add_argument(
        "--review-result",
        nargs=2,
        metavar=("题号", "pass|fail"),
        help="保存一轮旧题考核结果并推进复习阶段；pass 通过，fail 未通过",
    )
    return parser


def main() -> None:
    parser = _build_parser()
    args = parser.parse_args()
    try:
        if args.init:
            config = init_config(
                cli_data_dir=args.data_dir,
                site_base_url=args.site_base_url,
                extra_lists=args.extra_list,
                reference_dirs=args.reference_dir,
                style_guide=args.style_guide,
            )
            print(format_paths(config))
            return

        if args.force_new and not args.draw:
            if args.new_batch:
                raise ValueError("--new-batch 已经表示显式继续新题，不需要 --force-new。")
            raise ValueError("--force-new 只与 --draw 联用。")

        config = resolve_runtime_config(args.data_dir)
        if args.show_paths:
            print(format_paths(config))
        elif args.draw:
            print(draw(config, force_new=args.force_new))
        elif args.new_batch:
            print(draw(config, force_new=True, new_batch=True))
        elif args.skip:
            print(skip_current(config))
        elif args.mark_solved:
            print(mark_solved(config, args.mark_solved))
        elif args.mark_noted:
            print(mark_noted(config, args.mark_noted))
        elif args.review_result:
            print(review_result(config, args.review_result[0], args.review_result[1]))
        else:
            print(format_status(config))
    except (OSError, ValueError, KeyError, StopIteration) as error:
        parser.exit(1, f"lt-hot100 执行失败：{error}\n")


if __name__ == "__main__":
    main()

"""每日抽取批次管理与核心状态流转（status / draw / skip / mark-solved）。"""

import json
import re
from pathlib import Path

from .catalog import (
    draw_questions,
    find_reference_files,
    load_slugs,
    mark_question_done_in_lists,
    question_link,
    read_questions,
)
from .config import (
    ACTIVE,
    DONE,
    HEADERS,
    MISSING_LINK,
    PENDING,
    SKIPPED,
    SOLVED,
    ensure_data_files,
    paths_payload,
    today_iso,
)
from .markdown_io import iter_table_rows, write_text_atomic
from .review import (
    default_note_path,
    ensure_initial_review_registration,
    read_review_completed,
    read_review_entries,
    review_note_path,
    review_output,
    review_plan,
)

COMPLETED_STATUSES = {SOLVED, DONE}


def field(row: dict, name: str) -> str:
    return row["cells"][row["headers"].index(name)]


def set_status(row: dict, status: str, lines: list[str]) -> None:
    row["cells"][row["headers"].index("状态")] = status
    lines[row["index"]] = "| " + " | ".join(row["cells"]) + " |"


def read_batches(lines: list[str]) -> list:
    batches_by_seq: dict[int, dict] = {}
    for seq, title, index, headers, cells in iter_table_rows(
        lines,
        heading_pattern=r"^#{2,3}\s+(.+)$",
        required_headers=("题号", "状态"),
        id_column="题号",
    ):
        batch = batches_by_seq.setdefault(seq, {"title": title, "rows": []})
        batch["rows"].append({"index": index, "headers": headers, "cells": cells})
    return list(batches_by_seq.values())


def batch_date(batch: dict) -> str:
    match = re.match(r"(\d{4})-?(\d{2})-?(\d{2})(?:\s|$)", batch["title"])
    return "-".join(match.groups()) if match else ""


def prune_old_batches(lines: list[str], today: str) -> list[str]:
    """清理旧批次，只保留已完成行；未完成题自动回到抽题池。"""
    removed_indices = set()
    headings = [i for i, line in enumerate(lines) if re.match(r"^#{1,6}\s+", line)]
    for batch in read_batches(lines):
        recorded_date = batch_date(batch)
        if not recorded_date or recorded_date >= today:
            continue
        retained = [
            row for row in batch["rows"] if field(row, "状态") in COMPLETED_STATUSES
        ]
        if not retained:
            first_row_idx = batch["rows"][0]["index"]
            heading_idx = max(i for i in headings if i < first_row_idx)
            next_heading_idx = next(
                (i for i in headings if i > heading_idx), len(lines)
            )
            removed_indices.update(range(heading_idx, next_heading_idx))
        else:
            removed_indices.update(
                row["index"]
                for row in batch["rows"]
                if field(row, "状态") not in COMPLETED_STATUSES
            )
    return [line for i, line in enumerate(lines) if i not in removed_indices]


def append_batch(
    lines: list[str],
    questions: list,
    today: str,
    batches: list,
    slugs: dict[str, str],
    site_base_url: str,
) -> None:
    titles = [batch["title"] for batch in batches if batch_date(batch) == today]
    numbers = [
        int(match.group(1)) if (match := re.search(r"第\s*(\d+)\s*批", title)) else 1
        for title in titles
    ]
    batch_number = max(numbers, default=0) + 1
    rows = []
    for index, question in enumerate(questions, 1):
        cells = [
            str(index),
            question["number"],
            question["name"],
            question_link(question, slugs, site_base_url),
            question["source"],
            question["category"],
            question["idea"],
            PENDING,
        ]
        rows.append("| " + " | ".join(cells) + " |")
    lines.extend(
        [
            "",
            f"## {today} · 第 {batch_number} 批",
            "",
            "| " + " | ".join(HEADERS) + " |",
            "|" + "---|" * len(HEADERS),
            *rows,
            "",
        ]
    )


def _row_payload(row: dict) -> dict[str, str]:
    return {header: field(row, header) for header in row["headers"]}


def _today_active_context(
    batches: list[dict], today: str
) -> tuple[dict, list[dict]] | tuple[None, None]:
    for batch in reversed(batches):
        if batch_date(batch) != today:
            continue
        for row in reversed(batch["rows"]):
            if field(row, "状态") == ACTIVE:
                return row, batch["rows"]
    return None, None


def _first_pending_context(
    batches: list[dict], today: str
) -> tuple[dict, list[dict]] | tuple[None, None]:
    for batch in batches:
        if batch_date(batch) != today:
            continue
        for row in batch["rows"]:
            if field(row, "状态") == PENDING:
                return row, batch["rows"]
    return None, None


def save_record(record_path: Path, lines: list[str], original_text: str) -> None:
    updated = "\n".join(lines).rstrip() + "\n" if lines else ""
    if updated == original_text:
        return
    write_text_atomic(record_path, updated)


def _find_record_row(batches: list[dict], number: str) -> dict | None:
    candidates = [
        row
        for batch in batches
        for row in batch["rows"]
        if field(row, "题号") == number
    ]
    if not candidates:
        return None
    for wanted in (ACTIVE, DONE, SOLVED, PENDING, SKIPPED):
        for row in reversed(candidates):
            if field(row, "状态") == wanted:
                return row
    return candidates[-1]


def _question_as_row(question: dict) -> dict:
    return {
        "headers": HEADERS,
        "cells": [
            "",
            question["number"],
            question["name"],
            question.get("url", ""),
            question["source"],
            question["category"],
            question["idea"],
            ACTIVE,
        ],
    }


def _resolve_question_url(
    number: str,
    record_row: dict | None,
    questions: dict,
    slugs: dict[str, str],
    site_base_url: str,
) -> str:
    if record_row is not None and "链接" in record_row["headers"]:
        recorded = field(record_row, "链接")
        if recorded and recorded != MISSING_LINK:
            return recorded
    if number in questions:
        return question_link(questions[number], slugs, site_base_url)
    if number in slugs:
        return f"{site_base_url.rstrip('/')}/{slugs[number]}/"
    return MISSING_LINK


def _resolve_note_path(
    config: dict, number: str, name: str, review_entries: dict[str, dict[str, str]]
) -> Path:
    if number in review_entries:
        return review_note_path(config["review_file"], review_entries[number])
    return default_note_path(config, number, name)


def _review_status(entry: dict[str, str] | None) -> str:
    if entry is None:
        return "unregistered"
    return "graduated" if "已毕业" in entry.get("_section", "") else "pending"


def question_info(config: dict, number: str) -> dict:
    """只读查询指定题号的链接、笔记路径、复习状态与本地参考。"""
    record_path: Path = config["record_file"]
    review_path: Path = config["review_file"]
    lines = (
        record_path.read_text(encoding="utf-8").splitlines()
        if record_path.exists()
        else []
    )
    batches = read_batches(lines)
    record_row = _find_record_row(batches, number)
    review_entries = read_review_entries(review_path)
    review_entry = review_entries.get(number)
    questions = read_questions(config)
    question = questions.get(number)
    if record_row is None and review_entry is None and question is None:
        raise ValueError(f"题号 {number} 未在题单、每日记录或复习表中找到。")

    slugs = load_slugs(config)
    name = (
        (review_entry.get("题名") if review_entry else None)
        or (
            field(record_row, "题名")
            if record_row and "题名" in record_row["headers"]
            else None
        )
        or (question["name"] if question else "")
    )
    topic = (
        (review_entry.get("专题") if review_entry else None)
        or (
            field(record_row, "专题")
            if record_row and "专题" in record_row["headers"]
            else None
        )
        or (question["category"] if question else "")
    )
    url = _resolve_question_url(
        number, record_row, questions, slugs, config["site_base_url"]
    )
    note_path = _resolve_note_path(config, number, name, review_entries)
    clean_review = (
        {k: v for k, v in review_entry.items() if k != "_section"}
        if review_entry
        else None
    )
    return {
        "number": number,
        "name": name,
        "topic": topic,
        "url": url,
        "note_path": str(note_path),
        "note_exists": note_path.exists(),
        "review_status": _review_status(review_entry),
        "review_entry": clean_review,
        "reference_files": find_reference_files(config, number),
    }


def format_info(config: dict, number: str) -> str:
    return json.dumps(question_info(config, number), ensure_ascii=False, indent=2)


def status_snapshot(config: dict, *, excluded: set[str] | None = None) -> dict:
    """返回纯只读路由状态与生效路径；不创建或修改任何记录。"""
    today = today_iso()
    record_path: Path = config["record_file"]
    review_path: Path = config["review_file"]

    lines = (
        record_path.read_text(encoding="utf-8").splitlines()
        if record_path.exists()
        else []
    )
    batches = read_batches(lines)
    review_entries = read_review_entries(review_path)
    questions = read_questions(config)
    slugs = load_slugs(config)
    missing_note_rows = [
        {
            **{key: value for key, value in entry.items() if key != "_section"},
            "note_path": str(review_note_path(review_path, entry)),
        }
        for entry in review_entries.values()
        if not review_note_path(review_path, entry).exists()
    ]
    today_rows = [
        row for batch in batches if batch_date(batch) == today for row in batch["rows"]
    ]
    active, _ = _today_active_context(batches, today)
    due, progress = review_plan(config, today, excluded=excluded)
    enriched_due = []
    for item in due:
        number = item["题号"]
        note_path = review_note_path(review_path, item)
        enriched_due.append(
            {
                **item,
                "url": _resolve_question_url(
                    number,
                    _find_record_row(batches, number),
                    questions,
                    slugs,
                    config["site_base_url"],
                ),
                "note_path": str(note_path),
                "note_exists": note_path.exists(),
                "reference_files": find_reference_files(config, number),
            }
        )
    current_new = None
    if active is not None:
        number = field(active, "题号")
        name = field(active, "题名")
        note_path = _resolve_note_path(config, number, name, review_entries)
        current_new = {
            **_row_payload(active),
            "url": _resolve_question_url(
                number, active, questions, slugs, config["site_base_url"]
            ),
            "note_path": str(note_path),
            "note_exists": note_path.exists(),
            "reference_files": find_reference_files(config, number),
        }

    if enriched_due:
        action = "review"
    elif active:
        action = "resume_new"
    elif today_rows and not any(field(row, "状态") == PENDING for row in today_rows):
        action = "day_complete"
    else:
        action = "draw_new"

    return {
        "recommended_action": action,
        "due_reviews": enriched_due,
        "review_progress": progress,
        "current_new_question": current_new,
        "missing_notes": missing_note_rows,
        "paths": paths_payload(config),
    }


def format_status(config: dict, *, excluded: set[str] | None = None) -> str:
    return json.dumps(
        status_snapshot(config, excluded=excluded), ensure_ascii=False, indent=2
    )


def mark_solved(config: dict, number: str) -> str:
    """完成题单勾选、首次复习登记，并在每日记录中标记为 ✅。"""
    ensure_data_files(config)
    record_path: Path = config["record_file"]
    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = prune_old_batches(text.splitlines(), today_iso())
    today = today_iso()

    row = _find_record_row(read_batches(lines), number)
    has_record = row is not None
    if row is None:
        question = read_questions(config).get(number)
        if question is None:
            raise ValueError(f"题号 {number} 未在当前题单中找到，无法登记完成。")
        row = _question_as_row(question)
    current = field(row, "状态")
    if current not in {ACTIVE, SOLVED, DONE, SKIPPED}:
        raise ValueError(
            f"题号 {number} 当前状态为 {current}，不是已解题状态，未修改记录。"
        )

    ensure_initial_review_registration(config, row, today)
    mark_question_done_in_lists(config, number)
    if has_record and current != DONE:
        set_status(row, DONE, lines)
        save_record(record_path, lines, text)

    entry = read_review_entries(config["review_file"])[number]
    note_path = review_note_path(config["review_file"], entry)
    schedule = (
        f"下次复习 {entry['下次复习']}" if "下次复习" in entry else "保留既有毕业状态"
    )
    record_text = "" if has_record else "；本次为题单直接登记，没有每日抽取记录"
    return f"✅ {number} 已完成并进入复习；{schedule}{record_text}。\n笔记路径：{note_path}"


def _current_question_output(
    config: dict, row: dict, rows: list[dict], questions: dict, slugs: dict[str, str]
) -> list[str]:
    number = field(row, "题号")
    name = field(row, "题名")
    link = field(row, "链接") if "链接" in row["headers"] else ""
    if not link or link == MISSING_LINK:
        question_obj = questions.get(
            number, {"number": number, "source": field(row, "来源")}
        )
        link = question_link(question_obj, slugs, config["site_base_url"])
    note_path = _resolve_note_path(
        config, number, name, read_review_entries(config["review_file"])
    )
    remaining = sum(field(item, "状态") == PENDING for item in rows)
    output = [
        f"🎯 本批第 {field(row, '出题顺序')} 题（共 {len(rows)} 题，剩余 {remaining} 题）",
        "",
        f"{number}. {name}",
        link,
        "",
        "先自己完成；做完贴代码。",
        f"笔记路径：{note_path}",
    ]
    if link == MISSING_LINK:
        output.append(
            "提示：该扩展题暂无链接映射，可在题单行内补充链接或写入数据目录的 problem-slugs.json。"
        )
    if len(rows) < 5:
        output.append(f"未完成题目不足 5 道，本批抽取了剩余 {len(rows)} 道。")
    return output


def draw(config: dict, *, force: bool = False, excluded: set[str] | None = None) -> str:
    """抽取或恢复一道新题；到期复习默认优先。force=True 时越过复习，并在今日批次完成后开新批。"""
    ensure_data_files(config)
    today = today_iso()
    questions = read_questions(config)
    slugs = load_slugs(config)
    record_path: Path = config["record_file"]
    review_path: Path = config["review_file"]

    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = prune_old_batches(text.splitlines(), today)
    batches = read_batches(lines)
    today_rows = [
        row for batch in batches if batch_date(batch) == today for row in batch["rows"]
    ]
    active, active_rows = _today_active_context(batches, today)

    due, _ = review_plan(config, today, excluded=excluded)
    if due and not force:
        save_record(record_path, lines, text)
        return "\n".join(review_output(config, today, excluded=excluded))

    if active is not None:
        save_record(record_path, lines, text)
        return "\n".join(
            [
                *review_output(config, today, excluded=excluded),
                "",
                *_current_question_output(
                    config, active, active_rows, questions, slugs
                ),
            ]
        )

    completed = read_review_completed(review_path)
    for batch in batches:
        for row in batch["rows"]:
            if field(row, "状态") in COMPLETED_STATUSES:
                completed.add(field(row, "题号"))

    should_create_batch = not today_rows or (
        force and not any(field(row, "状态") == PENDING for row in today_rows)
    )
    if should_create_batch:
        selected = draw_questions(questions, completed)
        if selected:
            append_batch(
                lines, selected, today, batches, slugs, config["site_base_url"]
            )
            batches = read_batches(lines)
            today_rows = [
                row
                for batch in batches
                if batch_date(batch) == today
                for row in batch["rows"]
            ]
        elif force and today_rows:
            save_record(record_path, lines, text)
            return "\n".join(
                [
                    *review_output(config, today, excluded=excluded),
                    "",
                    "🎉 当前题单已经全部完成，没有可创建的新批次。",
                ]
            )

    current, current_rows = _first_pending_context(batches, today)
    if current is not None:
        set_status(current, ACTIVE, lines)
        save_record(record_path, lines, text)
        return "\n".join(
            [
                *review_output(config, today, excluded=excluded),
                "",
                *_current_question_output(
                    config, current, current_rows, questions, slugs
                ),
            ]
        )

    save_record(record_path, lines, text)
    if today_rows:
        done_count = sum(field(row, "状态") in COMPLETED_STATUSES for row in today_rows)
        skipped_count = sum(field(row, "状态") == SKIPPED for row in today_rows)
        return "\n".join(
            [
                *review_output(config, today, excluded=excluded),
                "",
                f"今天累计：已完成 {done_count}/{len(today_rows)}，已跳过 {skipped_count}。如需加练，执行 --draw --force。",
            ]
        )
    return "\n".join(
        [
            *review_output(config, today, excluded=excluded),
            "",
            "🎉 题单全部完成，进入复习巩固阶段。",
        ]
    )


def skip_current(config: dict) -> str:
    """明确跳过今日正在解的一题；随后按默认优先级调度。"""
    ensure_data_files(config)
    record_path: Path = config["record_file"]
    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = text.splitlines()
    active, _ = _today_active_context(read_batches(lines), today_iso())
    if active is None:
        raise ValueError("当前没有正在解的新题可跳过。")
    set_status(active, SKIPPED, lines)
    save_record(record_path, lines, text)
    return draw(config)

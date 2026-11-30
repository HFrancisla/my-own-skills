"""每日抽取批次管理与核心状态流转（status / draw / skip / mark-solved / mark-noted）。"""

import json
from pathlib import Path
import re

from .catalog import draw_questions, load_slugs, mark_question_done_in_lists, question_link, read_questions
from .config import ACTIVE, DONE, HEADERS, MISSING_LINK, PENDING, SKIPPED, SOLVED, require_ready, today_iso
from .markdown_io import iter_table_rows, write_text_atomic
from .review import (
    ensure_initial_review_registration,
    read_due_reviews,
    read_review_completed,
    read_review_entries,
    review_note_path,
    review_output,
)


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
    """清理旧批次，但保留正在解与已完成行，保证跨天可续接当前题和缺笔记状态。"""
    removed_indices = set()
    headings = [i for i, line in enumerate(lines) if re.match(r"^#{1,6}\s+", line)]
    for batch in read_batches(lines):
        recorded_date = batch_date(batch)
        if not recorded_date or recorded_date >= today:
            continue
        retained = [row for row in batch["rows"] if field(row, "状态") in {ACTIVE, SOLVED, DONE}]
        if not retained:
            first_row_idx = batch["rows"][0]["index"]
            heading_idx = max(i for i in headings if i < first_row_idx)
            next_heading_idx = next((i for i in headings if i > heading_idx), len(lines))
            removed_indices.update(range(heading_idx, next_heading_idx))
        else:
            removed_indices.update(
                row["index"] for row in batch["rows"] if field(row, "状态") not in {ACTIVE, SOLVED, DONE}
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
    numbers = [int(match.group(1)) if (match := re.search(r"第\s*(\d+)\s*批", title)) else 1 for title in titles]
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


def _latest_active_context(batches: list[dict]) -> tuple[dict, list[dict]] | tuple[None, None]:
    for batch in reversed(batches):
        for row in reversed(batch["rows"]):
            if field(row, "状态") == ACTIVE:
                return row, batch["rows"]
    return None, None


def _first_pending_context(batches: list[dict], today: str) -> tuple[dict, list[dict]] | tuple[None, None]:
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
    candidates = [row for batch in batches for row in batch["rows"] if field(row, "题号") == number]
    if not candidates:
        return None
    for wanted in (ACTIVE, SOLVED, DONE, PENDING, SKIPPED):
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


def status_snapshot(config: dict) -> dict:
    """返回纯只读路由状态；不得创建、清理或修改任何记录。"""
    state = config["initialization_state"]
    snapshot = {
        "initialization_state": state,
        "recommended_action": "initialize" if state == "uninitialized" else "repair" if state == "broken" else "",
        "missing_notes": [],
        "due_reviews": [],
        "current_new_question": None,
    }
    if state != "ready":
        return snapshot

    today = today_iso()
    record_path: Path = config["record_file"]
    lines = record_path.read_text(encoding="utf-8").splitlines() if record_path.exists() else []
    batches = read_batches(lines)
    review_entries = read_review_entries(config["review_file"])
    missing_note_rows = [
        {key: value for key, value in entry.items() if key != "_section"}
        for entry in review_entries.values()
        if not review_note_path(config["review_file"], entry).exists()
    ]
    today_rows = [row for batch in batches if batch_date(batch) == today for row in batch["rows"]]
    active, _ = _latest_active_context(batches)
    due = read_due_reviews(config["review_file"], today)

    snapshot["missing_notes"] = missing_note_rows
    snapshot["due_reviews"] = due
    snapshot["current_new_question"] = _row_payload(active) if active else None
    if active:
        snapshot["recommended_action"] = "resume_new"
    elif due:
        snapshot["recommended_action"] = "review"
    elif today_rows and not any(field(row, "状态") == PENDING for row in today_rows):
        snapshot["recommended_action"] = "day_complete"
    else:
        snapshot["recommended_action"] = "draw_new"
    return snapshot


def format_status(config: dict) -> str:
    return json.dumps(status_snapshot(config), ensure_ascii=False, indent=2)


def mark_solved(config: dict, number: str) -> str:
    """将已解出的题完成登记并标记为 📝；📝 与 ✅ 仅差题解笔记。"""
    require_ready(config)
    record_path: Path = config["record_file"]
    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = text.splitlines()
    row = _find_record_row(read_batches(lines), number)
    has_record = row is not None
    if row is None:
        question = read_questions(config).get(number)
        if question is None:
            raise ValueError(f"题号 {number} 未在当前题单中找到，无法登记完成。")
        row = _question_as_row(question)
    current = field(row, "状态")
    if current not in {ACTIVE, SOLVED, DONE}:
        raise ValueError(f"题号 {number} 当前状态为 {current}，不是已解题状态，未修改记录。")

    today = today_iso()
    registered = ensure_initial_review_registration(config, row, today)
    mark_question_done_in_lists(config, number)
    if has_record and current == DONE:
        return f"✅ {number} 已完成，题解笔记已存在；复习排期保持不变。"
    if has_record and current == SOLVED:
        suffix = "；已补齐首次复习登记" if registered else ""
        return f"📝 {number} 已完成并进入正常复习，只缺题解笔记{suffix}。"

    if has_record:
        set_status(row, SOLVED, lines)
        save_record(record_path, lines, text)
    entry = read_review_entries(config["review_file"])[number]
    schedule = f"下次复习 {entry['下次复习']}" if "下次复习" in entry else "保留既有毕业状态"
    record_text = "" if has_record else "；本次为题单直接登记，没有每日抽取记录"
    return f"📝 {number} 已完成并进入正常复习；{schedule}{record_text}。当前只缺题解笔记，不影响继续下一题或后续复习。"


def mark_noted(config: dict, number: str) -> str:
    """确认题解笔记已经落盘，将 📝 升级为 ✅；不修改任何复习排期或统计。"""
    require_ready(config)
    review_path: Path = config["review_file"]
    entry = read_review_entries(review_path).get(number)
    if entry is None:
        raise ValueError(f"题号 {number} 尚未写入复习表，不能标记题解完成。")
    note_path = review_note_path(review_path, entry)
    if not note_path.exists():
        raise ValueError(f"题号 {number} 的题解尚未写入 {note_path}。")

    record_path: Path = config["record_file"]
    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = text.splitlines()
    row = _find_record_row(read_batches(lines), number)
    if row is None:
        return f"题号 {number} 的题解已存在；没有每日抽取记录，无需更新状态。"
    current = field(row, "状态")
    if current == DONE:
        return f"✅ {number} 的题解已存在，状态无需修改。"
    if current != SOLVED:
        raise ValueError(f"题号 {number} 当前状态为 {current}，只有 {SOLVED} 才能升级为 {DONE}。")
    set_status(row, DONE, lines)
    save_record(record_path, lines, text)
    return f"✅ {number} 题解已补齐；复习阶段、日期、次数与统计均保持不变。"


def _current_question_output(config: dict, row: dict, rows: list[dict], questions: dict, slugs: dict[str, str]) -> list[str]:
    number = field(row, "题号")
    link = field(row, "链接") if "链接" in row["headers"] else ""
    if not link or link == MISSING_LINK:
        question_obj = questions.get(number, {"number": number, "source": field(row, "来源")})
        link = question_link(question_obj, slugs, config["site_base_url"])
    remaining = sum(field(item, "状态") == PENDING for item in rows)
    output = [
        f"🎯 本批第 {field(row, '出题顺序')} 题（共 {len(rows)} 题，剩余 {remaining} 题）",
        "",
        f"{number}. {field(row, '题名')}",
        link,
        "",
        "先自己完成；做完贴代码。解法和理解确认通过后会直接登记完成并进入复习，缺笔记不会阻塞下一题。",
    ]
    if link == MISSING_LINK:
        output.append("提示：该扩展题暂无链接映射，可在题单行内补充链接或写入数据目录的 problem-slugs.json。")
    if len(rows) < 5:
        output.append(f"未完成题目不足 5 道，本批抽取了剩余 {len(rows)} 道。")
    return output


def draw(config: dict, *, force_new: bool = False, new_batch: bool = False) -> str:
    """抽取或恢复一道新题。📝 不阻塞新题；到期复习默认优先。"""
    require_ready(config)
    today = today_iso()
    questions = read_questions(config)
    slugs = load_slugs(config)
    record_path: Path = config["record_file"]
    review_path: Path = config["review_file"]

    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = prune_old_batches(text.splitlines(), today)
    batches = read_batches(lines)
    today_rows = [row for batch in batches if batch_date(batch) == today for row in batch["rows"]]
    active, active_rows = _latest_active_context(batches)

    if active is not None:
        save_record(record_path, lines, text)
        return "\n".join([*review_output(review_path, today), "", *_current_question_output(config, active, active_rows, questions, slugs)])

    due = read_due_reviews(review_path, today)
    if due and not force_new:
        save_record(record_path, lines, text)
        return "\n".join(review_output(review_path, today))

    completed = read_review_completed(review_path)
    for batch in batches:
        for row in batch["rows"]:
            if field(row, "状态") in {SOLVED, DONE}:
                completed.add(field(row, "题号"))

    should_create_batch = not today_rows or (
        new_batch and not any(field(row, "状态") == PENDING for row in today_rows)
    )
    if should_create_batch:
        selected = draw_questions(questions, completed)
        if selected:
            append_batch(lines, selected, today, batches, slugs, config["site_base_url"])
            batches = read_batches(lines)
            today_rows = [row for batch in batches if batch_date(batch) == today for row in batch["rows"]]
        elif new_batch:
            save_record(record_path, lines, text)
            return "\n".join([*review_output(review_path, today), "", "🎉 当前题单已经全部完成，没有可创建的新批次。"])

    current, current_rows = _first_pending_context(batches, today)
    if current is not None:
        set_status(current, ACTIVE, lines)
        save_record(record_path, lines, text)
        return "\n".join([*review_output(review_path, today), "", *_current_question_output(config, current, current_rows, questions, slugs)])

    save_record(record_path, lines, text)
    if today_rows:
        done_count = sum(field(row, "状态") == DONE for row in today_rows)
        recap_count = sum(field(row, "状态") == SOLVED for row in today_rows)
        skipped_count = sum(field(row, "状态") == SKIPPED for row in today_rows)
        return "\n".join([
            *review_output(review_path, today),
            "",
            f"今天累计：题解已补齐 {done_count}/{len(today_rows)}，缺题解 {recap_count}，已跳过 {skipped_count}。如需继续新题，显式执行 --new-batch。",
        ])
    return "\n".join([*review_output(review_path, today), "", "🎉 题单全部完成，进入复习巩固阶段。"])


def skip_current(config: dict) -> str:
    """明确跳过当前正在解的一题；若它来自旧批次则转入今天的新批次。"""
    require_ready(config)
    record_path: Path = config["record_file"]
    text = record_path.read_text(encoding="utf-8") if record_path.exists() else ""
    lines = text.splitlines()
    active, _ = _latest_active_context(read_batches(lines))
    if active is None:
        raise ValueError("当前没有正在解的新题可跳过。")
    set_status(active, SKIPPED, lines)
    save_record(record_path, lines, text)
    return draw(config, force_new=True)

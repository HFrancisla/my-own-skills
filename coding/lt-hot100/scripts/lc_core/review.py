"""复习表（_复习表.md）读写、打卡统计、到期查询与考核阶段推进。"""

import datetime as dt
from datetime import timedelta
from pathlib import Path
import re

from .config import NOTES_DIRNAME, ensure_data_files, today_iso
from .markdown_io import append_section_table_row, iter_table_rows, write_text_atomic


def read_review_entries(path: Path) -> dict[str, dict[str, str]]:
    """读取待复习与已毕业条目，按题号返回；同题仅保留首次出现的持久记录。"""
    if not path.exists():
        return {}
    entries: dict[str, dict[str, str]] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    for _, section, _, headers, cells in iter_table_rows(lines, required_headers=("题号",)):
        if ("待复习 / 进行中" not in section) and ("已毕业" not in section):
            continue
        row = dict(zip(headers, cells, strict=True))
        number = row.get("题号", "")
        if number not in entries:
            row["_section"] = section
            entries[number] = row
    return entries


def read_review_completed(path: Path) -> set[str]:
    """收集复习表中所有已登记或已毕业的题号，与题单和每日记录取并集。"""
    return set(read_review_entries(path))


def read_review_stats(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    frontmatter = text.split("---", 2)[1]
    return dict(re.findall(r"^(streak|total_done):\s*(\d+)\s*$", frontmatter, re.M))


def read_due_reviews(path: Path, today: str) -> list[dict[str, str]]:
    due: list[dict[str, str]] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    for _, section, _, headers, cells in iter_table_rows(lines, required_headers=("题号", "下次复习")):
        if "待复习 / 进行中" not in section:
            continue
        row = dict(zip(headers, cells, strict=True))
        due_date = row["下次复习"]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_date) and due_date <= today:
            due.append(row)
    return sorted(due, key=lambda row: row["下次复习"])


def review_output(path: Path, today: str) -> list[str]:
    stats = read_review_stats(path)
    output = [f"🔥 连续打卡 {stats.get('streak', '0')} 天 ｜ 已完成 {stats.get('total_done', '0')} 题", ""]
    due = read_due_reviews(path, today)
    if due:
        output.append(f"📺 今日复习（{len(due)} 题到期）")
        for row in due:
            output.append(f"  - {row['题号']}. {row['题名']} ｜ 阶段{row['阶段']}（到期复习）")
        if len(due) > 3:
            output.append("今天复习有点多，可以只攻最久没碰的 2-3 道。")
    else:
        output.append("今天没有要复习的，专心攻今日新题 👍")
    return output


def review_note_path(review_path: Path, entry: dict[str, str]) -> Path:
    note_cell = entry.get("笔记", "")
    note_match = re.search(r"\[[^\]]+\]\(([^)]+)\)", note_cell)
    if note_match is None:
        raise ValueError(f"题号 {entry.get('题号', '')} 的复习表缺少有效题解链接。")
    note_target = Path(note_match.group(1))
    return note_target if note_target.is_absolute() else (review_path.parent / note_target).resolve()


def _safe_note_filename(number: str, name: str) -> str:
    prefix = f"{int(number):04d}" if number.isdigit() else number
    safe_name = re.sub(r"[^\w.-]+", "-", name, flags=re.UNICODE).strip("-._") or "题解"
    return f"{prefix}-{safe_name}.md"


def _update_review_activity(text: str, today: str, *, increment_done: bool) -> str:
    def read_int(key: str, default: int = 0) -> int:
        match = re.search(rf"(?m)^{re.escape(key)}:\s*(\d+)\s*$", text)
        return int(match.group(1)) if match else default

    last_match = re.search(r'(?m)^last_active:\s*"?([^"\n]*)"?\s*$', text)
    last_active = last_match.group(1).strip() if last_match else ""
    streak = read_int("streak")
    total_done = read_int("total_done")
    yesterday = (dt.date.fromisoformat(today) - timedelta(days=1)).isoformat()

    if last_active == today:
        new_streak = streak
    elif last_active == yesterday:
        new_streak = streak + 1
    else:
        new_streak = 1
    new_total = total_done + (1 if increment_done else 0)

    replacements = {
        "streak": str(new_streak),
        "last_active": f'"{today}"',
        "total_done": str(new_total),
    }
    updated = text
    for key, value in replacements.items():
        pattern = rf"(?m)^{re.escape(key)}:\s*.*$"
        if not re.search(pattern, updated):
            raise ValueError(f"复习表 frontmatter 缺少字段 {key}。")
        updated = re.sub(pattern, f"{key}: {value}", updated, count=1)
    return updated


def _insert_initial_review_row(text: str, *, number: str, name: str, topic: str, today: str) -> str:
    lines = text.splitlines()
    clean_name = name.replace("|", "／").strip()
    clean_topic = topic.replace("|", "／").strip()
    note_name = _safe_note_filename(number, clean_name)
    next_review = (dt.date.fromisoformat(today) + timedelta(days=3)).isoformat()
    review_row = (
        f"| {number} | {clean_name} | {clean_topic} | [笔记](./{NOTES_DIRNAME}/{note_name}) | "
        f"0 | {next_review} | 🌱 | 0 |"
    )
    append_section_table_row(
        lines,
        section_heading="## 待复习 / 进行中",
        row_text=review_row,
        missing_section_msg="复习表缺少『待复习 / 进行中』章节。",
        broken_table_msg="复习表待复习表格结构不完整。",
    )
    return "\n".join(lines).rstrip() + "\n"


def ensure_initial_review_registration(config: dict, row: dict, today: str) -> bool:
    """首次解出时登记阶段0并立即排期；已登记或已毕业时保持现有复习进度。"""
    review_path: Path = config["review_file"]
    headers = row["headers"]
    cells = row["cells"]
    number = cells[headers.index("题号")]
    if number in read_review_completed(review_path):
        return False
    text = review_path.read_text(encoding="utf-8")
    updated = _insert_initial_review_row(
        text,
        number=number,
        name=cells[headers.index("题名")],
        topic=cells[headers.index("专题")],
        today=today,
    )
    updated = _update_review_activity(updated, today, increment_done=True)
    write_text_atomic(review_path, updated)
    return True


def _find_pending_review_row(lines: list[str], number: str) -> tuple[int, list[str], list[str]]:
    for _, section, index, headers, cells in iter_table_rows(lines, required_headers=("题号",)):
        if "待复习 / 进行中" in section and cells[headers.index("题号")] == number:
            return index, headers, cells
    raise ValueError(f"题号 {number} 不在待复习表中，无法登记本轮复习结果。")


def review_result(config: dict, number: str, outcome: str) -> str:
    """原子保存一轮旧题考核结果，并推进或重置复习阶段。"""
    ensure_data_files(config)
    normalized = outcome.strip().lower()
    if normalized not in {"pass", "fail"}:
        raise ValueError("复习结果只能是 pass 或 fail。")

    review_path: Path = config["review_file"]
    lines = review_path.read_text(encoding="utf-8").splitlines()
    row_index, headers, cells = _find_pending_review_row(lines, number)
    row = dict(zip(headers, cells, strict=True))
    try:
        stage = int(row["阶段"])
        review_count = int(row["复习次数"])
    except (KeyError, ValueError) as error:
        raise ValueError(f"题号 {number} 的复习阶段或复习次数无效。") from error
    if stage not in {0, 1, 2}:
        raise ValueError(f"题号 {number} 的复习阶段 {stage} 无效。")

    today = today_iso()
    if normalized == "pass" and stage == 2:
        del lines[row_index]
        append_section_table_row(
            lines,
            section_heading="## 已毕业 🎓",
            row_text=f"| {number} | {row['题名']} | {row['专题']} | {row['笔记']} | {today} |",
            missing_section_msg="复习表缺少『已毕业 🎓』章节。",
            broken_table_msg="复习表毕业表格结构不完整。",
        )
        updated = _update_review_activity("\n".join(lines).rstrip() + "\n", today, increment_done=False)
        write_text_atomic(review_path, updated)
        return f"🎓 {number} 本轮通过，已从阶段2毕业；毕业日期 {today}。"

    if normalized == "pass":
        next_stage = stage + 1
        interval = 7 if next_stage == 1 else 15
        mastery = "🌿" if next_stage == 1 else "🌳"
    else:
        next_stage = 0
        interval = 3
        mastery = "🌱"
    next_review = (dt.date.fromisoformat(today) + timedelta(days=interval)).isoformat()

    updates = {
        "阶段": str(next_stage),
        "下次复习": next_review,
        "掌握度": mastery,
        "复习次数": str(review_count + 1),
    }
    for key, value in updates.items():
        if key not in headers:
            raise ValueError(f"复习表缺少字段 {key}。")
        cells[headers.index(key)] = value
    lines[row_index] = "| " + " | ".join(cells) + " |"
    updated = _update_review_activity("\n".join(lines).rstrip() + "\n", today, increment_done=False)
    write_text_atomic(review_path, updated)
    result_text = "通过" if normalized == "pass" else "未通过"
    return f"{number} 本轮{result_text}；阶段 {next_stage}，下次复习 {next_review}，复习次数 {review_count + 1}。"

#!/usr/bin/env python3
"""抽取五题、保存随机顺序，并输出当前一道题；仅使用 Python 标准库。"""

import argparse
import datetime as dt
import json
import os
import random
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_ROOT / "assets"
DEFAULT_DATA_DIRNAME = "data"

HOT100_FILENAME = "_题单-hot100.md"
LEGACY_EXTRA_FILENAME = "_题单-非hot100.md"
EXTRA_LISTS_DIRNAME = "lists"
REVIEW_FILENAME = "_复习表.md"
RECORD_FILENAME = "_每日抽取题目记录.md"
NOTES_DIRNAME = "题解"
CONFIG_FILENAME = "config.json"
DEFAULT_SITE_BASE_URL = "https://leetcode.cn/problems/"
DEFAULT_CONFIG = {
    "data_dir": "",
    "site_base_url": DEFAULT_SITE_BASE_URL,
    "extra_lists": [],
    "reference_dirs": [],
    "style_guide": "",
}

PENDING = "⬜"
ACTIVE = "▶️"
SOLVED = "📝"
DONE = "✅"
SKIPPED = "⏭️"
MISSING_LINK = "待补充"

HEADERS = ["出题顺序", "题号", "题名", "链接", "来源", "专题", "算法思想", "状态"]
GROUP_SPECS = [
    (
        {"六", "七", "八", "九"},
        ("二叉树", "二叉搜索树", "bst", "二叉堆", "堆", "heap", "字典树", "前缀树", "trie", "tree"),
    ),
    (
        {"十一", "十二"},
        ("回溯", "backtracking", "backtrack", "动态规划", "dynamic programming", "dp"),
    ),
    (
        {"十"},
        ("图", "graph"),
    ),
]

QUESTION_PATTERN = re.compile(r"^- \[([ xX])\]\s+([A-Za-z0-9_.-]+)\.\s+(.+)$")
MARKDOWN_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
RAW_URL_PATTERN = re.compile(r"(https?://\S+)")
DIFFICULTY_TAGS = {"基础", "简单", "中等", "难", "困难"}

OFFICIAL_HOT100_NUMBERS = frozenset(
    """
    1 2 3 4 5 11 15 17 19 20 21 22 23 24 25 31 32 33 34 35
    39 41 42 45 46 48 49 51 53 54 55 56 62 64 70 72 73 74 75
    76 78 79 84 94 98 101 102 104 105 108 114 118 121 124 128
    131 136 138 139 141 142 146 148 152 153 155 160 169 189 198
    199 200 206 207 208 215 226 230 234 236 238 239 240 279 283
    287 295 300 322 347 394 416 437 438 543 560 739 763 994 1143
    """.split()
)

INITIAL_REVIEW_TABLE = """---
tags:
  - leetcode
  - 复习表
title: LeetCode 复习台账
streak: 0
last_active: ""
total_done: 0
---

# LeetCode 复习台账

> [!info] 字段说明
>
> - **复习阶段 / 间隔**：新题进入 📝 时即登记阶段0并安排 +3 天首次复习；✅ 只表示题解笔记已存在，不改变排期。之后通过 → 阶段1（+7 天）→ 阶段2（+15 天）→ 阶段3 毕业 🎓；复习没通过则回到阶段0并 +3 天。
> - **掌握度**：🌱 生疏 / 🌿 熟悉 / 🌳 掌握。
> - 这张表由复盘与复习流程自动维护，一般不用手改。

## 待复习 / 进行中

| 题号 | 题名 | 专题 | 笔记 | 阶段 | 下次复习 | 掌握度 | 复习次数 |
| --- | --- | --- | --- | --- | --- | --- | --- |

## 已毕业 🎓

| 题号 | 题名 | 专题 | 笔记 | 毕业日期 |
|---|---|---|---|---|
"""


def _read_json_if_exists(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"无法解析配置文件 {path}：{error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"配置文件 {path} 顶层必须是 JSON 对象。")
    return data


def _resolve_path_value(raw: str, base_dir: Path) -> Path:
    expanded = Path(raw).expanduser()
    if expanded.is_absolute():
        return expanded.resolve()
    return (base_dir / expanded).resolve()


def _default_config_dir(config_dir: Path | None = None) -> Path:
    if config_dir is not None:
        return config_dir.expanduser().resolve()
    return (Path.home() / ".config" / "lt-hot100").resolve()


def _normalize_source_name(path: Path) -> str:
    stem = path.stem
    if stem == "_题单-非hot100":
        return "非 Hot 100"
    if stem.startswith("_题单-"):
        stem = stem[len("_题单-") :]
    return stem or "扩展题单"


def _build_runtime_config(
    payload: dict,
    *,
    data_dir: Path,
    config_dir: Path,
    config_path: Path,
    skill_root: Path,
    persisted_config_applies: bool,
) -> dict:
    """将唯一配置文件与目标数据目录解析为运行时配置。相对路径统一相对 data_dir。"""
    site_base_url = str(payload.get("site_base_url") or DEFAULT_SITE_BASE_URL).strip()
    if not site_base_url.endswith("/"):
        site_base_url += "/"

    extra_lists: list[dict] = []
    seen_paths: set[Path] = set()
    hot100_path = (data_dir / HOT100_FILENAME).resolve()

    raw_extra_lists = payload.get("extra_lists")
    if isinstance(raw_extra_lists, list) and raw_extra_lists:
        for entry in raw_extra_lists:
            if isinstance(entry, str) and entry.strip():
                list_path = _resolve_path_value(entry.strip(), data_dir)
                source_name = _normalize_source_name(list_path)
            elif isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry["path"].strip():
                list_path = _resolve_path_value(entry["path"].strip(), data_dir)
                source_name = str(entry.get("name") or "").strip() or _normalize_source_name(list_path)
            else:
                raise ValueError("config.json 中的 extra_lists 条目必须是路径字符串或包含 path 的对象。")
            if list_path == hot100_path or list_path in seen_paths:
                continue
            seen_paths.add(list_path)
            extra_lists.append({"name": source_name, "path": list_path, "explicit": True})

    # 显式配置的扩展题单与数据目录内自动发现的扩展题单合并去重，避免新增 --extra-list 时静默丢弃已有题单。
    legacy_extra = (data_dir / LEGACY_EXTRA_FILENAME).resolve()
    if legacy_extra.exists() and legacy_extra != hot100_path and legacy_extra not in seen_paths:
        seen_paths.add(legacy_extra)
        extra_lists.append({"name": "非 Hot 100", "path": legacy_extra, "explicit": False})
    lists_dir = data_dir / EXTRA_LISTS_DIRNAME
    if lists_dir.is_dir():
        for md_file in sorted(lists_dir.glob("*.md")):
            resolved = md_file.resolve()
            if resolved == hot100_path or resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            extra_lists.append({"name": _normalize_source_name(resolved), "path": resolved, "explicit": False})

    reference_dirs: list[Path] = []
    raw_ref_dirs = payload.get("reference_dirs")
    if isinstance(raw_ref_dirs, list):
        for item in raw_ref_dirs:
            if isinstance(item, str) and item.strip():
                reference_dirs.append(_resolve_path_value(item.strip(), data_dir))

    style_guide = None
    raw_style = payload.get("style_guide")
    if isinstance(raw_style, str) and raw_style.strip():
        style_guide = _resolve_path_value(raw_style.strip(), data_dir)

    review_path = (data_dir / REVIEW_FILENAME).resolve()
    record_path = (data_dir / RECORD_FILENAME).resolve()
    notes_dir = (data_dir / NOTES_DIRNAME).resolve()
    required_ready = hot100_path.exists() and review_path.exists()
    target_has_footprint = any(path.exists() for path in (hot100_path, review_path, record_path, notes_dir))
    if required_ready:
        initialization_state = "ready"
    elif target_has_footprint or (persisted_config_applies and config_path.exists()):
        initialization_state = "broken"
    else:
        initialization_state = "uninitialized"

    return {
        "skill_root": skill_root.resolve(),
        "assets_dir": (skill_root / "assets").resolve(),
        "config_dir": config_dir.resolve(),
        "config_file": config_path.resolve(),
        "initialization_state": initialization_state,
        "data_dir": data_dir.resolve(),
        "hot100_list": hot100_path,
        "extra_lists": extra_lists,
        "review_file": review_path,
        "record_file": record_path,
        "notes_dir": notes_dir,
        "site_base_url": site_base_url,
        "reference_dirs": reference_dirs,
        "style_guide": style_guide,
    }


def resolve_runtime_config(
    cli_data_dir: Path | None = None,
    skill_root: Path = SKILL_ROOT,
    config_dir: Path | None = None,
) -> dict:
    """按 CLI > LT_HOT100_DATA_DIR > config.json > 默认 ~/.config/lt-hot100/data 解析运行时配置。"""
    resolved_config_dir = _default_config_dir(config_dir)
    default_data_dir = (resolved_config_dir / DEFAULT_DATA_DIRNAME).resolve()
    config_path = resolved_config_dir / CONFIG_FILENAME
    payload = dict(DEFAULT_CONFIG)
    payload.update(_read_json_if_exists(config_path))

    env_data_dir = os.environ.get("LT_HOT100_DATA_DIR", "").strip()
    explicit_target = cli_data_dir is not None or bool(env_data_dir)
    if cli_data_dir is not None:
        data_dir = cli_data_dir.expanduser().resolve()
    elif env_data_dir:
        data_dir = Path(env_data_dir).expanduser().resolve()
    elif isinstance(payload.get("data_dir"), str) and payload["data_dir"].strip():
        data_dir = _resolve_path_value(payload["data_dir"].strip(), resolved_config_dir)
    else:
        data_dir = default_data_dir

    return _build_runtime_config(
        payload,
        data_dir=data_dir,
        config_dir=resolved_config_dir,
        config_path=config_path,
        skill_root=skill_root,
        persisted_config_applies=not explicit_target,
    )


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def initialize_data_files(config: dict) -> None:
    """创建目标数据目录的种子题单与空复习表；不写配置文件，不覆盖已有记录。"""
    data_dir: Path = config["data_dir"]
    hot100_dest: Path = config["hot100_list"]
    if not hot100_dest.exists():
        seed_path = config["assets_dir"] / "hot100.md"
        if not seed_path.exists():
            raise FileNotFoundError(f"缺少内置 Hot 100 种子题单：{seed_path}")

    data_dir.mkdir(parents=True, exist_ok=True)

    if not hot100_dest.exists():
        shutil.copyfile(seed_path, hot100_dest)

    review_dest: Path = config["review_file"]
    if not review_dest.exists():
        review_dest.write_text(INITIAL_REVIEW_TABLE, encoding="utf-8")


def init_config(
    *,
    cli_data_dir: Path | None = None,
    site_base_url: str | None = None,
    extra_lists: list[str] | None = None,
    reference_dirs: list[str] | None = None,
    style_guide: str | None = None,
    skill_root: Path = SKILL_ROOT,
    config_dir: Path | None = None,
) -> dict:
    """初始化或更新唯一 config.json；数据文件成功准备后才提交配置。"""
    resolved_config_dir = _default_config_dir(config_dir)
    default_data_dir = (resolved_config_dir / DEFAULT_DATA_DIRNAME).resolve()
    config_path = resolved_config_dir / CONFIG_FILENAME
    payload = dict(DEFAULT_CONFIG)
    payload.update(_read_json_if_exists(config_path))

    if cli_data_dir is not None:
        resolved_target = cli_data_dir.expanduser().resolve()
        payload["data_dir"] = "" if resolved_target == default_data_dir else str(resolved_target)
    if site_base_url is not None:
        cleaned_url = site_base_url.strip() or DEFAULT_SITE_BASE_URL
        if not cleaned_url.endswith("/"):
            cleaned_url += "/"
        payload["site_base_url"] = cleaned_url
    if extra_lists is not None:
        payload["extra_lists"] = [item.strip() for item in extra_lists if item.strip()]
    if reference_dirs is not None:
        payload["reference_dirs"] = [item.strip() for item in reference_dirs if item.strip()]
    if style_guide is not None:
        payload["style_guide"] = style_guide.strip()

    env_data_dir = os.environ.get("LT_HOT100_DATA_DIR", "").strip()
    if cli_data_dir is not None:
        data_dir = cli_data_dir.expanduser().resolve()
    elif env_data_dir:
        data_dir = Path(env_data_dir).expanduser().resolve()
    elif isinstance(payload.get("data_dir"), str) and payload["data_dir"].strip():
        data_dir = _resolve_path_value(payload["data_dir"].strip(), resolved_config_dir)
    else:
        data_dir = default_data_dir

    candidate = _build_runtime_config(
        payload,
        data_dir=data_dir,
        config_dir=resolved_config_dir,
        config_path=config_path,
        skill_root=skill_root,
        persisted_config_applies=False,
    )
    initialize_data_files(candidate)
    _write_json_atomic(config_path, payload)
    return resolve_runtime_config(skill_root=skill_root, config_dir=resolved_config_dir)


def require_ready(config: dict) -> None:
    state = config["initialization_state"]
    if state == "ready":
        return
    if state == "uninitialized":
        raise ValueError("尚未初始化；先执行 --show-paths 确认路径，再执行 --init。")
    raise ValueError("初始化状态异常；数据文件不完整，请检查 --show-paths 输出后重新执行 --init 修复。")

def validate_hot100_set(hot100_numbers: set[str]) -> None:
    extra = hot100_numbers - OFFICIAL_HOT100_NUMBERS
    missing = OFFICIAL_HOT100_NUMBERS - hot100_numbers
    errors = []
    if extra:
        errors.append(f"Hot 100 多余题号: {', '.join(sorted(extra, key=lambda x: (0, int(x)) if x.isdigit() else (1, x)))}")
    if missing:
        errors.append(f"Hot 100 缺少题号: {', '.join(sorted(missing, key=int))}")
    if errors:
        raise ValueError("题单校验失败：" + "；".join(errors))


def _parse_question_line(line: str, category: str, source: str) -> dict | None:
    match = QUESTION_PATTERN.match(line)
    if not match:
        return None
    checked, number, description = match.groups()
    tags = re.findall(r"`([^`]+)`", description)
    cleaned = re.sub(r"`[^`]+`", "", description).strip()

    inline_url = ""
    link_match = MARKDOWN_LINK_PATTERN.search(cleaned)
    if link_match:
        link_text, inline_url = link_match.groups()
        # 若整个题名写在 [题名](url) 里则保留文本；若作为末尾 [链接](url) 则去掉标签文本。
        without_link = MARKDOWN_LINK_PATTERN.sub("", cleaned, count=1).strip()
        cleaned = without_link if without_link else link_text.strip()
    else:
        raw_url_match = RAW_URL_PATTERN.search(cleaned)
        if raw_url_match:
            inline_url = raw_url_match.group(1)
            cleaned = RAW_URL_PATTERN.sub("", cleaned, count=1).strip()

    name = re.sub(r"\[[^\]]+\]", "", cleaned).strip()
    idea = "、".join(tag for tag in tags if tag not in DIFFICULTY_TAGS) or category
    return {
        "number": number,
        "name": name,
        "category": category,
        "source": source,
        "idea": idea,
        "done": checked.lower() == "x",
        "url": inline_url,
    }


def _read_single_list(path: Path, source: str) -> list[dict]:
    category = ""
    parsed: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            category = line[3:].split(" (")[0].strip()
            continue
        item = _parse_question_line(line, category, source)
        if item is not None:
            parsed.append(item)
    return parsed


def read_questions(config: dict) -> dict:
    questions: dict[str, dict] = {}
    hot100_numbers: set[str] = set()

    for item in _read_single_list(config["hot100_list"], "Hot 100"):
        number = item["number"]
        hot100_numbers.add(number)
        if number in questions:
            questions[number]["done"] |= item["done"]
            if not questions[number]["url"] and item["url"]:
                questions[number]["url"] = item["url"]
        else:
            questions[number] = item

    validate_hot100_set(hot100_numbers)

    for extra in config["extra_lists"]:
        path: Path = extra["path"]
        if not path.exists():
            if extra.get("explicit"):
                raise FileNotFoundError(f"配置的扩展题单不存在：{path}")
            continue
        for item in _read_single_list(path, extra["name"]):
            number = item["number"]
            if number in questions:
                # 扩展题单与 Hot 100 或前置题单重叠时，保留原阶段归属并合并完成勾选。
                questions[number]["done"] |= item["done"]
                if not questions[number]["url"] and item["url"]:
                    questions[number]["url"] = item["url"]
            else:
                questions[number] = item

    return questions


def _is_data_id(cell: str) -> bool:
    return bool(cell) and not (set(cell) <= {"-", ":"})


def read_batches(lines: list[str]) -> list:
    batches = []
    batch = None
    headers = []
    for index, line in enumerate(lines):
        heading = re.match(r"^#{2,3}\s+(.+)$", line)
        if heading:
            batch = {"title": heading.group(1), "rows": []}
            batches.append(batch)
            headers = []
        elif batch is not None and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if "题号" in cells and "状态" in cells:
                headers = cells
            elif headers and len(cells) == len(headers) and _is_data_id(cells[headers.index("题号")]):
                batch["rows"].append({"index": index, "headers": headers, "cells": cells})
    return [batch for batch in batches if batch["rows"]]


def read_review_entries(path: Path) -> dict[str, dict[str, str]]:
    """读取待复习与已毕业条目，按题号返回；同题仅保留首次出现的持久记录。"""
    if not path.exists():
        return {}
    entries: dict[str, dict[str, str]] = {}
    section = ""
    headers: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            headers = []
        elif (("待复习 / 进行中" in section) or ("已毕业" in section)) and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if "题号" in cells:
                headers = cells
            elif headers and len(cells) == len(headers):
                row = dict(zip(headers, cells, strict=True))
                number = row.get("题号", "")
                if _is_data_id(number) and number not in entries:
                    row["_section"] = section
                    entries[number] = row
    return entries


def read_review_completed(path: Path) -> set[str]:
    """收集复习表中所有已登记或已毕业的题号，与题单和每日记录取并集。"""
    return set(read_review_entries(path))


def _safe_note_filename(number: str, name: str) -> str:
    prefix = f"{int(number):04d}" if number.isdigit() else number
    safe_name = re.sub(r"[^\w.-]+", "-", name, flags=re.UNICODE).strip("-._") or "题解"
    return f"{prefix}-{safe_name}.md"


def _review_row_exists(path: Path, number: str) -> bool:
    return number in read_review_completed(path)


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


def _insert_initial_review_row(text: str, row: dict, today: str) -> str:
    lines = text.splitlines()
    section_index = next((i for i, line in enumerate(lines) if line.strip() == "## 待复习 / 进行中"), None)
    if section_index is None:
        raise ValueError("复习表缺少『待复习 / 进行中』章节。")
    next_section = next(
        (i for i in range(section_index + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    table_indices = [i for i in range(section_index + 1, next_section) if lines[i].startswith("|")]
    if len(table_indices) < 2:
        raise ValueError("复习表待复习表格结构不完整。")

    number = field(row, "题号")
    name = field(row, "题名").replace("|", "／").strip()
    topic = field(row, "专题").replace("|", "／").strip()
    note_name = _safe_note_filename(number, name)
    next_review = (dt.date.fromisoformat(today) + timedelta(days=3)).isoformat()
    review_row = (
        f"| {number} | {name} | {topic} | [笔记](./{NOTES_DIRNAME}/{note_name}) | "
        f"0 | {next_review} | 🌱 | 0 |"
    )
    lines.insert(table_indices[-1] + 1, review_row)
    return "\n".join(lines).rstrip() + "\n"


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(text, encoding="utf-8")
    temporary_path.replace(path)


def ensure_initial_review_registration(config: dict, row: dict, today: str) -> bool:
    """首次解出时登记阶段0并立即排期；已登记或已毕业时保持现有复习进度。"""
    review_path: Path = config["review_file"]
    number = field(row, "题号")
    if _review_row_exists(review_path, number):
        return False
    text = review_path.read_text(encoding="utf-8")
    updated = _insert_initial_review_row(text, row, today)
    updated = _update_review_activity(updated, today, increment_done=True)
    _write_text_atomic(review_path, updated)
    return True


def _find_pending_review_row(lines: list[str], number: str) -> tuple[int, list[str], list[str]]:
    section = ""
    headers: list[str] = []
    for index, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
            headers = []
            continue
        if "待复习 / 进行中" not in section or not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if "题号" in cells:
            headers = cells
            continue
        if headers and len(cells) == len(headers) and cells[headers.index("题号")] == number:
            return index, headers, cells
    raise ValueError(f"题号 {number} 不在待复习表中，无法登记本轮复习结果。")


def _append_graduated_row(lines: list[str], *, number: str, name: str, topic: str, note: str, today: str) -> None:
    section_index = next((i for i, line in enumerate(lines) if line.strip() == "## 已毕业 🎓"), None)
    if section_index is None:
        raise ValueError("复习表缺少『已毕业 🎓』章节。")
    next_section = next(
        (i for i in range(section_index + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    table_indices = [i for i in range(section_index + 1, next_section) if lines[i].startswith("|")]
    if len(table_indices) < 2:
        raise ValueError("复习表毕业表格结构不完整。")
    insert_at = table_indices[-1] + 1
    lines.insert(insert_at, f"| {number} | {name} | {topic} | {note} | {today} |")


def review_result(config: dict, number: str, outcome: str) -> str:
    """原子保存一轮旧题考核结果，并推进或重置复习阶段。"""
    require_ready(config)
    normalized = outcome.strip().lower()
    if normalized not in {"pass", "fail"}:
        raise ValueError("复习结果只能是 pass 或 fail。")

    review_path: Path = config["review_file"]
    text = review_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    row_index, headers, cells = _find_pending_review_row(lines, number)
    row = dict(zip(headers, cells, strict=True))
    try:
        stage = int(row["阶段"])
        review_count = int(row["复习次数"])
    except (KeyError, ValueError) as error:
        raise ValueError(f"题号 {number} 的复习阶段或复习次数无效。") from error
    if stage not in {0, 1, 2}:
        raise ValueError(f"题号 {number} 的复习阶段 {stage} 无效。")

    today = date.today().isoformat()
    if normalized == "pass" and stage == 2:
        del lines[row_index]
        _append_graduated_row(
            lines,
            number=number,
            name=row["题名"],
            topic=row["专题"],
            note=row["笔记"],
            today=today,
        )
        updated = "\n".join(lines).rstrip() + "\n"
        updated = _update_review_activity(updated, today, increment_done=False)
        _write_text_atomic(review_path, updated)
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
    updated = "\n".join(lines).rstrip() + "\n"
    updated = _update_review_activity(updated, today, increment_done=False)
    _write_text_atomic(review_path, updated)
    result_text = "通过" if normalized == "pass" else "未通过"
    return f"{number} 本轮{result_text}；阶段 {next_stage}，下次复习 {next_review}，复习次数 {review_count + 1}。"


def mark_question_done_in_lists(config: dict, number: str) -> bool:
    """将题目在所属题单中勾选为完成；已勾选时保持幂等。"""
    paths = [config["hot100_list"], *(item["path"] for item in config["extra_lists"])]
    escaped = re.escape(number)
    unchecked = re.compile(rf"^- \[ \] {escaped}\. ")
    checked = re.compile(rf"^- \[[xX]\] {escaped}\. ")
    for path in paths:
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if checked.match(line):
                return False
            if unchecked.match(line):
                lines[index] = line.replace("- [ ] ", "- [x] ", 1)
                _write_text_atomic(path, "\n".join(lines).rstrip() + "\n")
                return True
    raise ValueError(f"题号 {number} 未在当前题单中找到，无法完成题单勾选。")


def _review_note_path(review_path: Path, entry: dict[str, str]) -> Path:
    note_cell = entry.get("笔记", "")
    note_match = re.search(r"\[[^\]]+\]\(([^)]+)\)", note_cell)
    if note_match is None:
        raise ValueError(f"题号 {entry.get('题号', '')} 的复习表缺少有效题解链接。")
    note_target = Path(note_match.group(1))
    return note_target if note_target.is_absolute() else (review_path.parent / note_target).resolve()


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


def field(row: dict, name: str) -> str:
    return row["cells"][row["headers"].index(name)]


def set_status(row: dict, status: str, lines: list[str]) -> None:
    row["cells"][row["headers"].index("状态")] = status
    lines[row["index"]] = "| " + " | ".join(row["cells"]) + " |"


def matches_group(category: str, group_spec: tuple[set[str], tuple[str, ...]]) -> bool:
    prefixes, keywords = group_spec
    prefix = category.split("、")[0].strip()
    if prefix in prefixes:
        return True
    lowered = category.lower()
    return any(keyword in lowered for keyword in keywords)


def draw_questions(questions: dict, completed: set[str]) -> list:
    pool = {
        number: question
        for number, question in questions.items()
        if not question["done"] and number not in completed
    }
    # 先锁定整批的题库阶段：只要 Hot 100 还有未完成题，绝不混入扩展题单。
    hot100_pool = {number: question for number, question in pool.items() if question["source"] == "Hot 100"}
    if hot100_pool:
        pool = hot100_pool

    selected = []
    for group_spec in [*GROUP_SPECS, None, None]:
        if not pool:
            break
        candidates = [
            question
            for question in pool.values()
            if group_spec is None or matches_group(question["category"], group_spec)
        ]
        if not candidates:
            candidates = list(pool.values())
        question = random.choice(candidates)
        selected.append(question)
        del pool[question["number"]]
    random.shuffle(selected)
    return selected


def load_slugs(config: dict) -> dict[str, str]:
    catalog_path = config["assets_dir"] / "problem-slugs.json"
    try:
        slugs = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"无法读取内置题目链接映射 {catalog_path}：{error}") from error
    if not isinstance(slugs, dict):
        raise ValueError(f"题目链接映射格式错误：{catalog_path}")

    # 若数据目录存在可选补充映射文件，自动合并覆盖（只读资产永不被修改）。
    local_slugs_path = config["data_dir"] / "problem-slugs.json"
    if local_slugs_path.exists():
        extra_slugs = _read_json_if_exists(local_slugs_path)
        slugs.update({str(k): str(v) for k, v in extra_slugs.items()})
    return slugs


def question_link(question: dict, slugs: dict[str, str], site_base_url: str = DEFAULT_SITE_BASE_URL) -> str:
    if question.get("url"):
        return question["url"]
    number = question["number"]
    if number in slugs:
        return f"{site_base_url.rstrip('/')}/{slugs[number]}/"
    if question.get("source") == "Hot 100":
        raise ValueError(f"Hot 100 题号 {number} 缺少链接映射，请检查 assets/problem-slugs.json。")
    return MISSING_LINK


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


def read_review_stats(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    frontmatter = text.split("---", 2)[1]
    return dict(re.findall(r"^(streak|total_done):\s*(\d+)\s*$", frontmatter, re.M))


def read_due_reviews(path: Path, today: str) -> list[dict[str, str]]:
    due: list[dict[str, str]] = []
    in_section = False
    headers: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_section = "待复习 / 进行中" in line
            headers = []
        elif in_section and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if "下次复习" in cells:
                headers = cells
            elif headers and len(cells) == len(headers) and _is_data_id(cells[0]):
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


def format_paths(config: dict) -> str:
    payload = {
        "initialization_state": config["initialization_state"],
        "config_file": str(config["config_file"]),
        "skill_root": str(config["skill_root"]),
        "data_dir": str(config["data_dir"]),
        "hot100_list": str(config["hot100_list"]),
        "extra_lists": [{"name": item["name"], "path": str(item["path"])} for item in config["extra_lists"]],
        "review_file": str(config["review_file"]),
        "record_file": str(config["record_file"]),
        "notes_dir": str(config["notes_dir"]),
        "site_base_url": config["site_base_url"],
        "reference_dirs": [str(path) for path in config["reference_dirs"]],
        "style_guide": str(config["style_guide"]) if config["style_guide"] else "",
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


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

    today = date.today().isoformat()
    record_path: Path = config["record_file"]
    lines = record_path.read_text(encoding="utf-8").splitlines() if record_path.exists() else []
    batches = read_batches(lines)
    review_entries = read_review_entries(config["review_file"])
    missing_note_rows = []
    for entry in review_entries.values():
        if not _review_note_path(config["review_file"], entry).exists():
            missing_note_rows.append({key: value for key, value in entry.items() if key != "_section"})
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


def _save_record(record_path: Path, lines: list[str], original_text: str) -> None:
    updated = "\n".join(lines).rstrip() + "\n" if lines else ""
    if updated == original_text:
        return
    record_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = record_path.with_suffix(".md.tmp")
    temporary_path.write_text(updated, encoding="utf-8")
    temporary_path.replace(record_path)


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

    today = date.today().isoformat()
    registered = ensure_initial_review_registration(config, row, today)
    mark_question_done_in_lists(config, number)
    if has_record and current == DONE:
        return f"✅ {number} 已完成，题解笔记已存在；复习排期保持不变。"
    if has_record and current == SOLVED:
        suffix = "；已补齐首次复习登记" if registered else ""
        return f"📝 {number} 已完成并进入正常复习，只缺题解笔记{suffix}。"

    if has_record:
        set_status(row, SOLVED, lines)
        _save_record(record_path, lines, text)
    entry = read_review_entries(config["review_file"])[number]
    if "下次复习" in entry:
        schedule = f"下次复习 {entry['下次复习']}"
    else:
        schedule = "保留既有毕业状态"
    record_text = "" if has_record else "；本次为题单直接登记，没有每日抽取记录"
    return f"📝 {number} 已完成并进入正常复习；{schedule}{record_text}。当前只缺题解笔记，不影响继续下一题或后续复习。"


def mark_noted(config: dict, number: str) -> str:
    """确认题解笔记已经落盘，将 📝 升级为 ✅；不修改任何复习排期或统计。"""
    require_ready(config)
    review_path: Path = config["review_file"]
    entry = read_review_entries(review_path).get(number)
    if entry is None:
        raise ValueError(f"题号 {number} 尚未写入复习表，不能标记题解完成。")
    note_path = _review_note_path(review_path, entry)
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
    _save_record(record_path, lines, text)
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
    today = date.today().isoformat()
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
        _save_record(record_path, lines, text)
        return "\n".join([*review_output(review_path, today), "", *_current_question_output(config, active, active_rows, questions, slugs)])

    due = read_due_reviews(review_path, today)
    if due and not force_new:
        _save_record(record_path, lines, text)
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
            _save_record(record_path, lines, text)
            return "\n".join([*review_output(review_path, today), "", "🎉 当前题单已经全部完成，没有可创建的新批次。"])

    current, current_rows = _first_pending_context(batches, today)
    if current is not None:
        set_status(current, ACTIVE, lines)
        _save_record(record_path, lines, text)
        return "\n".join([*review_output(review_path, today), "", *_current_question_output(config, current, current_rows, questions, slugs)])

    _save_record(record_path, lines, text)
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
    _save_record(record_path, lines, text)
    return draw(config, force_new=True)


def main() -> None:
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
        config = resolve_runtime_config(args.data_dir)
        if args.show_paths:
            print(format_paths(config))
        elif args.draw:
            print(draw(config, force_new=args.force_new))
        elif args.new_batch:
            if args.force_new:
                raise ValueError("--new-batch 已经表示显式继续新题，不需要 --force-new。")
            print(draw(config, force_new=True, new_batch=True))
        elif args.skip:
            if args.force_new:
                raise ValueError("--force-new 只与 --draw 联用。")
            print(skip_current(config))
        elif args.mark_solved:
            if args.force_new:
                raise ValueError("--force-new 只与 --draw 联用。")
            print(mark_solved(config, args.mark_solved))
        elif args.mark_noted:
            if args.force_new:
                raise ValueError("--force-new 只与 --draw 联用。")
            print(mark_noted(config, args.mark_noted))
        elif args.review_result:
            if args.force_new:
                raise ValueError("--force-new 只与 --draw 联用。")
            print(review_result(config, args.review_result[0], args.review_result[1]))
        else:
            if args.force_new:
                raise ValueError("--force-new 只与 --draw 联用。")
            print(format_status(config))
    except (OSError, ValueError, KeyError, StopIteration) as error:
        parser.exit(1, f"lt-hot100 执行失败：{error}\n")


if __name__ == "__main__":
    main()

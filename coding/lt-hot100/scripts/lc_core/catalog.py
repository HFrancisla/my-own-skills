"""题单解析、链接映射、题单勾选与专题抽题。"""

import json
import os
import random
import re
from pathlib import Path

from .config import DEFAULT_SITE_BASE_URL, DIFFICULTY_TAGS, GROUP_SPECS, MISSING_LINK
from .markdown_io import read_json_if_exists, write_text_atomic

QUESTION_PATTERN = re.compile(r"^- \[([ xX])\]\s+([A-Za-z0-9_.-]+)\.\s+(.+)$")
MARKDOWN_LINK_PATTERN = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
RAW_URL_PATTERN = re.compile(r"(https?://\S+)")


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

    hot100_path: Path = config["hot100_list"]
    if not hot100_path.exists():
        seed_path = config["assets_dir"] / "hot100.md"
        hot100_path = seed_path if seed_path.exists() else hot100_path
    if hot100_path.exists():
        for item in _read_single_list(hot100_path, "Hot 100"):
            number = item["number"]
            if number in questions:
                questions[number]["done"] |= item["done"]
                if not questions[number]["url"] and item["url"]:
                    questions[number]["url"] = item["url"]
            else:
                questions[number] = item

    for extra in config["extra_lists"]:
        path: Path = extra["path"]
        if not path.exists():
            if extra.get("explicit"):
                raise FileNotFoundError(f"配置的扩展题单不存在：{path}")
            continue
        for item in _read_single_list(path, extra["name"]):
            number = item["number"]
            if number in questions:
                questions[number]["done"] |= item["done"]
                if not questions[number]["url"] and item["url"]:
                    questions[number]["url"] = item["url"]
            else:
                questions[number] = item

    return questions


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
                write_text_atomic(path, "\n".join(lines).rstrip() + "\n")
                return True
    raise ValueError(f"题号 {number} 未在当前题单中找到，无法完成题单勾选。")


def load_slugs(config: dict) -> dict[str, str]:
    catalog_path = config["assets_dir"] / "problem-slugs.json"
    try:
        slugs = json.loads(catalog_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"无法读取内置题目链接映射 {catalog_path}：{error}") from error
    if not isinstance(slugs, dict):
        raise ValueError(f"题目链接映射格式错误：{catalog_path}")

    local_slugs_path = config["data_dir"] / "problem-slugs.json"
    if local_slugs_path.exists():
        extra_slugs = read_json_if_exists(local_slugs_path)
        slugs.update({str(k): str(v) for k, v in extra_slugs.items()})
    return slugs


def question_link(
    question: dict, slugs: dict[str, str], site_base_url: str = DEFAULT_SITE_BASE_URL
) -> str:
    if question.get("url"):
        return question["url"]
    number = question["number"]
    if number in slugs:
        return f"{site_base_url.rstrip('/')}/{slugs[number]}/"
    if question.get("source") == "Hot 100":
        raise ValueError(
            f"Hot 100 题号 {number} 缺少链接映射，请检查 assets/problem-slugs.json。"
        )
    return MISSING_LINK


def find_reference_files(config: dict, number: str, *, limit: int = 10) -> list[str]:
    """在 reference_dirs 中按题号匹配本地参考文件，跳过隐藏目录。"""
    dirs: list[Path] = config.get("reference_dirs") or []
    if not dirs or not number:
        return []
    if number.isdigit():
        pattern = re.compile(rf"(?<!\d)0*{int(number)}(?!\d)")
    else:
        pattern = re.compile(
            rf"(?<![A-Za-z0-9]){re.escape(number)}(?![A-Za-z0-9])", re.IGNORECASE
        )

    matched: list[str] = []
    seen: set[Path] = set()
    for root_dir in dirs:
        if not root_dir.is_dir():
            continue
        for current_root, subdirs, files in os.walk(root_dir):
            subdirs[:] = sorted(d for d in subdirs if not d.startswith("."))
            for filename in sorted(files):
                if filename.startswith(".") or not pattern.search(filename):
                    continue
                full_path = (Path(current_root) / filename).resolve()
                if full_path in seen:
                    continue
                seen.add(full_path)
                matched.append(str(full_path))
                if len(matched) >= limit:
                    return matched
    return matched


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
    hot100_pool = {
        number: question
        for number, question in pool.items()
        if question["source"] == "Hot 100"
    }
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

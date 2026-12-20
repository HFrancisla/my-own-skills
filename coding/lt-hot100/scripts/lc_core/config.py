"""常量定义、运行时路径解析与种子文件自动准备。"""

import os
import shutil
from datetime import date
from pathlib import Path

from .markdown_io import read_json_if_exists

SKILL_ROOT = Path(__file__).resolve().parent.parent.parent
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
DEFAULT_DAILY_REVIEW_LIMIT = 10
DEFAULT_CONFIG = {
    "data_dir": "",
    "site_base_url": DEFAULT_SITE_BASE_URL,
    "extra_lists": [],
    "reference_dirs": [],
    "style_guide": "",
    "daily_review_limit": DEFAULT_DAILY_REVIEW_LIMIT,
}

PENDING = "⬜"
ACTIVE = "▶️"
SOLVED = "📝"  # 兼容读取历史记录中的旧完成态
DONE = "✅"
SKIPPED = "⏭️"
MISSING_LINK = "待补充"

HEADERS = ["出题顺序", "题号", "题名", "链接", "来源", "专题", "算法思想", "状态"]
GROUP_SPECS = [
    (
        {"六", "七", "八", "九"},
        (
            "二叉树",
            "二叉搜索树",
            "bst",
            "二叉堆",
            "堆",
            "heap",
            "字典树",
            "前缀树",
            "trie",
            "tree",
        ),
    ),
    (
        {"十一", "十二"},
        ("回溯", "backtracking", "backtrack", "动态规划", "dynamic programming", "dp"),
    ),
    ({"十"}, ("图", "graph")),
]
DIFFICULTY_TAGS = {"基础", "简单", "中等", "难", "困难"}

INITIAL_REVIEW_TABLE = """---
tags:
  - leetcode
  - 复习表
title: LeetCode 复习台账
streak: 0
last_active: ""
total_done: 0
daily_review_date: ""
daily_review_count: 0
---

# LeetCode 复习台账

> [!info] 字段说明
>
> - **复习阶段 / 间隔**：新题解出时即登记阶段0并安排 +3 天首次复习；之后通过 → 阶段1（+7 天）→ 阶段2（+15 天）→ 阶段3 毕业 🎓；复习没通过则回到阶段0并 +3 天。
> - **掌握度**：🌱 生疏 / 🌿 熟悉 / 🌳 掌握。
> - 这张表由复盘与复习流程自动维护，一般不用手改。

## 待复习 / 进行中

| 题号 | 题名 | 专题 | 笔记 | 阶段 | 下次复习 | 掌握度 | 复习次数 |
| --- | --- | --- | --- | --- | --- | --- | --- |

## 已毕业 🎓

| 题号 | 题名 | 专题 | 笔记 | 毕业日期 |
|---|---|---|---|---|
"""


def today_iso() -> str:
    return date.today().isoformat()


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
    stem = stem.removeprefix("_题单-")
    return stem or "扩展题单"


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
    payload.update(read_json_if_exists(config_path))

    env_data_dir = os.environ.get("LT_HOT100_DATA_DIR", "").strip()
    if cli_data_dir is not None:
        data_dir = cli_data_dir.expanduser().resolve()
    elif env_data_dir:
        data_dir = Path(env_data_dir).expanduser().resolve()
    elif isinstance(payload.get("data_dir"), str) and payload["data_dir"].strip():
        data_dir = _resolve_path_value(payload["data_dir"].strip(), resolved_config_dir)
    else:
        data_dir = default_data_dir

    site_base_url = str(payload.get("site_base_url") or DEFAULT_SITE_BASE_URL).strip()
    if not site_base_url.endswith("/"):
        site_base_url += "/"

    daily_review_limit = payload["daily_review_limit"]
    if type(daily_review_limit) is not int or daily_review_limit < 1:
        raise ValueError("config.json 中的 daily_review_limit 必须为正整数。")

    hot100_path = (data_dir / HOT100_FILENAME).resolve()
    extra_lists: list[dict] = []
    seen_paths: set[Path] = set()

    raw_extra_lists = payload.get("extra_lists")
    if isinstance(raw_extra_lists, list):
        for entry in raw_extra_lists:
            if isinstance(entry, str) and entry.strip():
                list_path = _resolve_path_value(entry.strip(), data_dir)
                source_name = _normalize_source_name(list_path)
            elif (
                isinstance(entry, dict)
                and isinstance(entry.get("path"), str)
                and entry["path"].strip()
            ):
                list_path = _resolve_path_value(entry["path"].strip(), data_dir)
                source_name = str(
                    entry.get("name") or ""
                ).strip() or _normalize_source_name(list_path)
            else:
                raise ValueError(
                    "config.json 中的 extra_lists 条目必须是路径字符串或包含 path 的对象。"
                )
            if list_path == hot100_path or list_path in seen_paths:
                continue
            seen_paths.add(list_path)
            extra_lists.append(
                {"name": source_name, "path": list_path, "explicit": True}
            )

    # 合并数据目录内自动发现的扩展题单（兼容历史 _题单-非hot100.md 及 lists/*.md）。
    legacy_extra = (data_dir / LEGACY_EXTRA_FILENAME).resolve()
    if (
        legacy_extra.exists()
        and legacy_extra != hot100_path
        and legacy_extra not in seen_paths
    ):
        seen_paths.add(legacy_extra)
        extra_lists.append(
            {"name": "非 Hot 100", "path": legacy_extra, "explicit": False}
        )
    lists_dir = data_dir / EXTRA_LISTS_DIRNAME
    if lists_dir.is_dir():
        for md_file in sorted(lists_dir.glob("*.md")):
            resolved = md_file.resolve()
            if resolved == hot100_path or resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            extra_lists.append(
                {
                    "name": _normalize_source_name(resolved),
                    "path": resolved,
                    "explicit": False,
                }
            )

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

    return {
        "skill_root": skill_root.resolve(),
        "assets_dir": (skill_root / "assets").resolve(),
        "config_file": config_path.resolve(),
        "data_dir": data_dir.resolve(),
        "hot100_list": hot100_path,
        "extra_lists": extra_lists,
        "review_file": (data_dir / REVIEW_FILENAME).resolve(),
        "record_file": (data_dir / RECORD_FILENAME).resolve(),
        "notes_dir": (data_dir / NOTES_DIRNAME).resolve(),
        "site_base_url": site_base_url,
        "reference_dirs": reference_dirs,
        "style_guide": style_guide,
        "daily_review_limit": daily_review_limit,
    }


def ensure_data_files(config: dict) -> None:
    """首次写入时自动补齐种子题单与空复习表；不覆盖已有记录。"""
    hot100_dest: Path = config["hot100_list"]
    review_dest: Path = config["review_file"]
    if hot100_dest.exists() and review_dest.exists():
        return

    seed_path = config["assets_dir"] / "hot100.md"
    if not hot100_dest.exists() and not seed_path.exists():
        raise FileNotFoundError(f"缺少内置 Hot 100 种子题单：{seed_path}")

    config["data_dir"].mkdir(parents=True, exist_ok=True)
    if not hot100_dest.exists():
        shutil.copyfile(seed_path, hot100_dest)
    if not review_dest.exists():
        review_dest.write_text(INITIAL_REVIEW_TABLE, encoding="utf-8")


def paths_payload(config: dict) -> dict:
    return {
        "config_file": str(config["config_file"]),
        "data_dir": str(config["data_dir"]),
        "hot100_list": str(config["hot100_list"]),
        "extra_lists": [
            {"name": item["name"], "path": str(item["path"])}
            for item in config["extra_lists"]
        ],
        "review_file": str(config["review_file"]),
        "record_file": str(config["record_file"]),
        "notes_dir": str(config["notes_dir"]),
        "site_base_url": config["site_base_url"],
        "reference_dirs": [str(path) for path in config["reference_dirs"]],
        "style_guide": str(config["style_guide"]) if config["style_guide"] else "",
    }

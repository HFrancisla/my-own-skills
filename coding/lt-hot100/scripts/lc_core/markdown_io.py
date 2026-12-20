"""原子文件读写与 Markdown 表格/章节通用操作。"""

import json
import re
from collections.abc import Iterator
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(text, encoding="utf-8")
    temporary_path.replace(path)


def write_json_atomic(path: Path, payload: dict) -> None:
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def read_json_if_exists(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"无法解析配置文件 {path}：{error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"配置文件 {path} 顶层必须是 JSON 对象。")
    return data


def is_data_id(cell: str) -> bool:
    return bool(cell) and not (set(cell) <= {"-", ":"})


def parse_table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def iter_table_rows(
    lines: list[str],
    *,
    heading_pattern: str = r"^##\s+(.+)$",
    required_headers: tuple[str, ...] = ("题号",),
    id_column: str = "题号",
) -> Iterator[tuple[int, str, int, list[str], list[str]]]:
    """按章节顺序扫描 Markdown 表格数据行。

    返回 (section_seq, section_title, line_index, headers, cells)。
    """
    pattern = re.compile(heading_pattern)
    section_seq = -1
    section_title = ""
    headers: list[str] = []

    for index, line in enumerate(lines):
        heading = pattern.match(line)
        if heading:
            section_seq += 1
            section_title = heading.group(1).strip()
            headers = []
            continue
        if section_seq < 0 or not line.startswith("|"):
            continue
        cells = parse_table_cells(line)
        if all(col in cells for col in required_headers):
            headers = cells
            continue
        if headers and len(cells) == len(headers):
            id_cell = (
                cells[headers.index(id_column)] if id_column in headers else cells[0]
            )
            if is_data_id(id_cell):
                yield section_seq, section_title, index, headers, cells


def append_section_table_row(
    lines: list[str],
    *,
    section_heading: str,
    row_text: str,
    missing_section_msg: str,
    broken_table_msg: str,
) -> None:
    """向指定二级标题下的 Markdown 表格末尾追加一行（原地修改 lines）。"""
    section_index = next(
        (i for i, line in enumerate(lines) if line.strip() == section_heading), None
    )
    if section_index is None:
        raise ValueError(missing_section_msg)
    next_section = next(
        (i for i in range(section_index + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    table_indices = [
        i for i in range(section_index + 1, next_section) if lines[i].startswith("|")
    ]
    if len(table_indices) < 2:
        raise ValueError(broken_table_msg)
    lines.insert(table_indices[-1] + 1, row_text)

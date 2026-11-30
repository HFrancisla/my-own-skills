import json
import os
import random
import re
import shutil
import tempfile
import unittest
from datetime import date as RealDate
from pathlib import Path
from unittest import mock

import lc_go
from lc_core import config as lc_config, markdown_io, workflow as lc_workflow
from lc_go import (
    ACTIVE,
    ASSETS_DIR,
    DONE,
    MISSING_LINK,
    OFFICIAL_HOT100_NUMBERS,
    SOLVED,
    draw,
    draw_questions,
    mark_noted,
    init_config,
    initialize_data_files,
    mark_solved,
    matches_group,
    read_batches,
    read_questions,
    read_review_completed,
    read_review_entries,
    read_review_stats,
    review_result,
    resolve_runtime_config,
    skip_current,
    status_snapshot,
    validate_hot100_set,
)


def question(number, category, source="Hot 100", done=False, url=""):
    return {
        "number": number,
        "name": f"Q{number}",
        "category": category,
        "source": source,
        "idea": category,
        "done": done,
        "url": url,
    }


def make_fake_skill_root(base: Path) -> Path:
    skill_root = base / "lt-hot100"
    shutil.copytree(ASSETS_DIR, skill_root / "assets")
    return skill_root


def init_fake_skill(base: Path) -> tuple[Path, dict]:
    skill_root = make_fake_skill_root(base)
    config_dir = base / "config"
    config = init_config(skill_root=skill_root, config_dir=config_dir)
    return skill_root, config


def record_rows(config: dict) -> list[dict]:
    if not config["record_file"].exists():
        return []
    return [
        row
        for batch in read_batches(config["record_file"].read_text(encoding="utf-8").splitlines())
        for row in batch["rows"]
    ]


def status_for(config: dict, number: str) -> str | None:
    for row in record_rows(config):
        if lc_go.field(row, "题号") == number:
            return lc_go.field(row, "状态")
    return None


def create_reserved_note(config: dict, number: str) -> Path:
    entry = read_review_entries(config["review_file"])[number]
    match = re.search(r"\[[^\]]+\]\(([^)]+)\)", entry["笔记"])
    assert match is not None
    note = (config["review_file"].parent / match.group(1)).resolve()
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"# {number} test\n", encoding="utf-8")
    return note


def review_rows(config: dict) -> list[dict[str, str]]:
    rows = []
    section = ""
    headers: list[str] = []
    for line in config["review_file"].read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            headers = []
        elif section and line.startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if "题号" in cells:
                headers = cells
            elif headers and len(cells) == len(headers) and markdown_io.is_data_id(cells[0]):
                row = dict(zip(headers, cells, strict=True))
                row["_section"] = section
                rows.append(row)
    return rows


def set_review_frontmatter(config: dict, *, streak: int, last_active: str, total_done: int) -> None:
    path = config["review_file"]
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^streak:\s*\d+\s*$", f"streak: {streak}", text)
    text = re.sub(r'(?m)^last_active:\s*.*$', f'last_active: "{last_active}"', text)
    text = re.sub(r"(?m)^total_done:\s*\d+\s*$", f"total_done: {total_done}", text)
    path.write_text(text, encoding="utf-8")


class CatalogValidationTests(unittest.TestCase):
    def test_official_hot100_catalog_passes(self):
        validate_hot100_set(set(OFFICIAL_HOT100_NUMBERS))

    def test_hot100_catalog_rejects_wrong_membership(self):
        hot100_numbers = set(OFFICIAL_HOT100_NUMBERS)
        hot100_numbers.remove("148")
        hot100_numbers.add("289")
        with self.assertRaisesRegex(ValueError, r"多余题号: 289.*缺少题号: 148"):
            validate_hot100_set(hot100_numbers)

    def test_seed_assets_hot100_is_clean_and_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            config = resolve_runtime_config(skill_root=skill_root, config_dir=config_dir)
            initialize_data_files(config)
            config = resolve_runtime_config(skill_root=skill_root, config_dir=config_dir)
            questions = read_questions(config)
            self.assertEqual(len(questions), 100)
            self.assertTrue(all(not q["done"] for q in questions.values()))


class DrawQuestionsTests(unittest.TestCase):
    def test_empty_graph_group_falls_back_to_hot100(self):
        questions = {
            str(i): question(str(i), category)
            for i, category in enumerate(["六、二叉树", "十一、回溯", "一、数组", "二、链表", "四、栈"])
        }
        questions["752"] = question("752", "十、图", "非 Hot 100")
        selected = draw_questions(questions, set())
        self.assertEqual(len(selected), 5)
        self.assertEqual({q["source"] for q in selected}, {"Hot 100"})
        self.assertEqual(len({q["number"] for q in selected}), 5)

    def test_last_hot100_batch_never_mixes_sources(self):
        questions = {
            "1": question("1", "一、数组"),
            "2": question("2", "二、链表", done=True),
            "3": question("3", "三、哈希"),
            "752": question("752", "十、图", "非 Hot 100"),
        }
        selected = draw_questions(questions, {"3"})
        self.assertEqual([q["number"] for q in selected], ["1"])

    def test_extra_pool_opens_only_after_all_hot100_done(self):
        questions = {
            "1": question("1", "一、数组", done=True),
            "2": question("2", "二、链表"),
            "752": question("752", "十、图", "非 Hot 100"),
            "695": question("695", "十、图", "非 Hot 100"),
        }
        selected = draw_questions(questions, {"2", "695"})
        self.assertEqual([q["number"] for q in selected], ["752"])

    def test_topic_slots_preserved_for_chinese_and_keyword_headers(self):
        questions = {
            "t": question("t", "Binary Tree & Heap"),
            "d": question("d", "Dynamic Programming"),
            "g": question("g", "Graph Search"),
            "a1": question("a1", "Array"),
            "a2": question("a2", "Array"),
            "a3": question("a3", "Array"),
        }
        selected = draw_questions(questions, set())
        self.assertEqual(len(selected), 5)
        self.assertTrue({"t", "d", "g"} <= {q["number"] for q in selected})

    def test_matches_group_keywords(self):
        self.assertTrue(matches_group("Tree / Trie", lc_go.GROUP_SPECS[0]))
        self.assertTrue(matches_group("回溯专项", lc_go.GROUP_SPECS[1]))
        self.assertTrue(matches_group("Graph BFS", lc_go.GROUP_SPECS[2]))
        self.assertFalse(matches_group("一、数组", lc_go.GROUP_SPECS[2]))

    def test_empty_pool(self):
        self.assertEqual(draw_questions({}, set()), [])
        self.assertEqual(draw_questions({"1": question("1", "一、数组")}, {"1"}), [])


class InitializationAndConfigTests(unittest.TestCase):
    def test_uninitialized_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            cfg = resolve_runtime_config(skill_root=skill_root, config_dir=config_dir)
            self.assertEqual(cfg["initialization_state"], "uninitialized")
            self.assertFalse(config_dir.exists())
            snapshot = status_snapshot(cfg)
            self.assertEqual(snapshot["recommended_action"], "initialize")
            self.assertFalse(config_dir.exists())

    def test_init_commits_config_after_required_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            custom_data = root / "my-lc-data"
            cfg = init_config(cli_data_dir=custom_data, skill_root=skill_root, config_dir=config_dir)
            self.assertEqual(cfg["initialization_state"], "ready")
            self.assertEqual(cfg["data_dir"], custom_data.resolve())
            self.assertTrue((config_dir / "config.json").exists())
            self.assertFalse((skill_root / ".record").exists())
            self.assertTrue((custom_data / lc_go.HOT100_FILENAME).exists())
            self.assertTrue((custom_data / lc_go.REVIEW_FILENAME).exists())

    def test_empty_cli_data_dir_is_not_initialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            empty = root / "does-not-exist"
            cfg = resolve_runtime_config(cli_data_dir=empty, skill_root=skill_root, config_dir=config_dir)
            self.assertEqual(cfg["initialization_state"], "uninitialized")

    def test_existing_empty_data_dir_is_still_uninitialized(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            empty = root / "empty-data"
            empty.mkdir()
            cfg = resolve_runtime_config(cli_data_dir=empty, skill_root=skill_root, config_dir=config_dir)
            self.assertEqual(cfg["initialization_state"], "uninitialized")

    def test_failed_init_does_not_leave_partial_data_or_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            broken = root / "broken-skill"
            config_dir = root / "config"
            broken.mkdir()
            with self.assertRaises(FileNotFoundError):
                init_config(skill_root=broken, config_dir=config_dir)
            self.assertFalse((config_dir / "config.json").exists())
            self.assertFalse(config_dir.exists())
            cfg = resolve_runtime_config(skill_root=broken, config_dir=config_dir)
            self.assertEqual(cfg["initialization_state"], "uninitialized")

    def test_relative_config_paths_resolve_from_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            data = root / "data"
            cfg = init_config(
                cli_data_dir=data,
                extra_lists=["lists/extra.md"],
                reference_dirs=["refs"],
                style_guide="style.md",
                skill_root=skill_root,
                config_dir=config_dir,
            )
            self.assertEqual(cfg["extra_lists"][0]["path"], (data / "lists/extra.md").resolve())
            self.assertEqual(cfg["reference_dirs"], [(data / "refs").resolve()])
            self.assertEqual(cfg["style_guide"], (data / "style.md").resolve())

    def test_data_dir_local_config_is_not_a_second_source_of_truth(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            data = root / "data"
            data.mkdir()
            (data / "config.json").write_text('{"style_guide":"wrong.md"}', encoding="utf-8")
            cfg = resolve_runtime_config(cli_data_dir=data, skill_root=skill_root, config_dir=config_dir)
            self.assertIsNone(cfg["style_guide"])
            self.assertEqual(cfg["config_file"], (config_dir / "config.json").resolve())

    def test_config_redirect_env_and_cli_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            redirected = root / "from-config"
            env_dir = root / "from-env"
            cli_dir = root / "from-cli"
            init_config(cli_data_dir=redirected, skill_root=skill_root, config_dir=config_dir)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("LT_HOT100_DATA_DIR", None)
                self.assertEqual(
                    resolve_runtime_config(skill_root=skill_root, config_dir=config_dir)["data_dir"],
                    redirected.resolve(),
                )
            with mock.patch.dict(os.environ, {"LT_HOT100_DATA_DIR": str(env_dir)}, clear=False):
                self.assertEqual(
                    resolve_runtime_config(skill_root=skill_root, config_dir=config_dir)["data_dir"],
                    env_dir.resolve(),
                )
                self.assertEqual(
                    resolve_runtime_config(cli_data_dir=cli_dir, skill_root=skill_root, config_dir=config_dir)["data_dir"],
                    cli_dir.resolve(),
                )

    def test_init_uses_env_data_dir_when_cli_not_provided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            env_dir = root / "from-env"
            with mock.patch.dict(os.environ, {"LT_HOT100_DATA_DIR": str(env_dir)}, clear=False):
                cfg = init_config(skill_root=skill_root, config_dir=config_dir)
                self.assertEqual(cfg["initialization_state"], "ready")
                self.assertEqual(cfg["data_dir"], env_dir.resolve())
                self.assertTrue((env_dir / lc_go.HOT100_FILENAME).exists())
                self.assertTrue((env_dir / lc_go.REVIEW_FILENAME).exists())

    def test_default_config_dir_uses_home_and_ignores_skill_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            skill_root = make_fake_skill_root(root)
            with mock.patch.object(Path, "home", return_value=fake_home), mock.patch.dict(
                os.environ, {"SKILL_DATA_DIR": str(root / "ignored-skill-data")}, clear=False
            ):
                os.environ.pop("LT_HOT100_DATA_DIR", None)
                cfg = init_config(skill_root=skill_root)
                expected_config_dir = (fake_home / ".config" / "lt-hot100").resolve()
                self.assertEqual(cfg["config_file"], expected_config_dir / "config.json")
                self.assertEqual(cfg["data_dir"], expected_config_dir / "data")
                self.assertTrue((expected_config_dir / "config.json").exists())
                self.assertTrue((expected_config_dir / "data" / lc_go.HOT100_FILENAME).exists())
                self.assertFalse((skill_root / ".record").exists())
                self.assertFalse((root / "ignored-skill-data").exists())

    def test_initial_review_template_matches_current_note_semantics(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill_root, cfg = init_fake_skill(Path(tmp))
            text = cfg["review_file"].read_text(encoding="utf-8")
            self.assertIn("进入 📝 时即登记阶段0并安排 +3 天首次复习", text)
            self.assertIn("✅ 只表示题解笔记已存在，不改变排期", text)
            self.assertNotIn("阶段0但暂不计时", text)

    def test_extra_lists_autodiscovery_overlap_and_inline_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root, cfg = init_fake_skill(root)
            hot100_text = cfg["hot100_list"].read_text(encoding="utf-8").replace("- [ ] ", "- [x] ")
            cfg["hot100_list"].write_text(hot100_text, encoding="utf-8")
            lists_dir = cfg["data_dir"] / "lists"
            lists_dir.mkdir()
            custom_url = "https://leetcode.cn/problems/open-the-lock/"
            (lists_dir / "01-extra.md").write_text(
                "\n".join([
                    "## Graph",
                    "- [ ] 1. 两数之和 `哈希`",
                    f"- [ ] 9001. 自定义图题 [链接]({custom_url}) `BFS` `中等`",
                    "- [ ] LCR-123. 无链接扩展题 `DP`",
                ]) + "\n",
                encoding="utf-8",
            )
            cfg = resolve_runtime_config(skill_root=skill_root, config_dir=root / "config")
            questions = read_questions(cfg)
            self.assertEqual(questions["1"]["source"], "Hot 100")
            self.assertEqual(questions["9001"]["url"], custom_url)
            self.assertEqual(questions["LCR-123"]["source"], "01-extra")
            output = draw(cfg, force_new=True)
            self.assertIn("共 2 题", output)
            record_text = cfg["record_file"].read_text(encoding="utf-8")
            self.assertIn(custom_url, record_text)
            self.assertIn(MISSING_LINK, record_text)

    def test_explicit_extra_lists_merges_with_autodiscovery_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill_root = make_fake_skill_root(root)
            config_dir = root / "config"
            data = root / "data"
            data.mkdir()
            legacy = data / lc_go.LEGACY_EXTRA_FILENAME
            legacy.write_text("## Graph\n- [ ] 9001. 旧版扩展题 `BFS`\n", encoding="utf-8")
            lists_dir = data / "lists"
            lists_dir.mkdir()
            auto_list = lists_dir / "01-auto.md"
            auto_list.write_text("## DP\n- [ ] 9002. 目录扩展题 `DP`\n", encoding="utf-8")
            explicit_list = root / "external.md"
            explicit_list.write_text("## Tree\n- [ ] 9003. 显式扩展题 `树`\n", encoding="utf-8")

            cfg = init_config(
                cli_data_dir=data,
                extra_lists=[str(explicit_list), "lists/01-auto.md"],
                skill_root=skill_root,
                config_dir=config_dir,
            )
            paths = [item["path"] for item in cfg["extra_lists"]]
            self.assertEqual(
                paths,
                [explicit_list.resolve(), auto_list.resolve(), legacy.resolve()],
            )
            questions = read_questions(cfg)
            self.assertIn("9001", questions)
            self.assertIn("9002", questions)
            self.assertIn("9003", questions)


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skill_root, self.config = init_fake_skill(self.root)
        self.date_patch = mock.patch.object(lc_config, "date")
        self.mock_date = self.date_patch.start()
        self.mock_date.today.return_value = RealDate(2026, 1, 1)
        random.seed(7)

    def tearDown(self):
        self.date_patch.stop()
        self.tmp.cleanup()

    def first_active_number(self) -> str:
        draw(self.config)
        return next(
            lc_go.field(row, "题号")
            for row in record_rows(self.config)
            if lc_go.field(row, "状态") == ACTIVE
        )

    def test_draw_creates_one_active_question(self):
        output = draw(self.config)
        self.assertIn("🎯 本批第", output)
        active = [row for row in record_rows(self.config) if lc_go.field(row, "状态") == ACTIVE]
        self.assertEqual(len(active), 1)

    def test_mark_solved_registers_review_and_only_marks_note_missing(self):
        number = self.first_active_number()
        result = mark_solved(self.config, number)
        self.assertIn("只缺题解笔记", result)
        self.assertEqual(status_for(self.config, number), SOLVED)

        snapshot = status_snapshot(self.config)
        self.assertEqual(snapshot["recommended_action"], "draw_new")
        self.assertEqual(snapshot["missing_notes"][0]["题号"], number)

        row = read_review_entries(self.config["review_file"])[number]
        self.assertEqual(row["阶段"], "0")
        self.assertEqual(row["下次复习"], "2026-01-04")
        self.assertEqual(row["掌握度"], "🌱")
        self.assertEqual(row["复习次数"], "0")
        self.assertIn("./题解/", row["笔记"])
        stats = read_review_stats(self.config["review_file"])
        self.assertEqual(stats, {"streak": "1", "total_done": "1"})
        self.assertIn('last_active: "2026-01-01"', self.config["review_file"].read_text(encoding="utf-8"))

        hot100 = self.config["hot100_list"].read_text(encoding="utf-8")
        self.assertRegex(hot100, rf"(?m)^- \[x\] {re.escape(number)}\. ")

    def test_mark_solved_without_draw_registers_from_catalog(self):
        result = mark_solved(self.config, "1")
        self.assertIn("题单直接登记", result)
        row = read_review_entries(self.config["review_file"])["1"]
        self.assertEqual(row["阶段"], "0")
        self.assertEqual(row["下次复习"], "2026-01-04")
        self.assertFalse(self.config["record_file"].exists())
        snapshot = status_snapshot(self.config)
        self.assertEqual(snapshot["missing_notes"][0]["题号"], "1")

    def test_mark_solved_is_idempotent_for_review_registration_and_list(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        first_review = self.config["review_file"].read_text(encoding="utf-8")
        first_list = self.config["hot100_list"].read_text(encoding="utf-8")
        mark_solved(self.config, number)
        self.assertEqual(first_review, self.config["review_file"].read_text(encoding="utf-8"))
        self.assertEqual(first_list, self.config["hot100_list"].read_text(encoding="utf-8"))
        self.assertEqual(sum(row["题号"] == number for row in review_rows(self.config)), 1)
        self.assertEqual(read_review_stats(self.config["review_file"])["total_done"], "1")

    def test_mark_solved_preserves_existing_review_progress(self):
        number = self.first_active_number()
        set_review_frontmatter(self.config, streak=4, last_active="2025-12-30", total_done=8)
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                "## 已毕业 🎓",
                f"| {number} | existing | DP | [笔记](./题解/existing.md) | 2 | 2026-02-01 | 🌳 | 5 |\n\n## 已毕业 🎓",
            ),
            encoding="utf-8",
        )
        before = review.read_text(encoding="utf-8")
        mark_solved(self.config, number)
        self.assertEqual(review.read_text(encoding="utf-8"), before)
        row = read_review_entries(review)[number]
        self.assertEqual(row["阶段"], "2")
        self.assertEqual(row["下次复习"], "2026-02-01")
        self.assertEqual(row["复习次数"], "5")
        self.assertEqual(read_review_stats(review), {"streak": "4", "total_done": "8"})

    def test_mark_solved_preserves_graduated_entry(self):
        number = self.first_active_number()
        set_review_frontmatter(self.config, streak=6, last_active="2025-12-29", total_done=12)
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                "|---|---|---|---|---|",
                f"|---|---|---|---|---|\n| {number} | graduated | 图 | [笔记](./题解/g.md) | 2025-12-01 |",
                1,
            ),
            encoding="utf-8",
        )
        before = review.read_text(encoding="utf-8")
        mark_solved(self.config, number)
        self.assertEqual(review.read_text(encoding="utf-8"), before)
        rows = [row for row in review_rows(self.config) if row["题号"] == number]
        self.assertEqual(len(rows), 1)
        self.assertIn("已毕业", rows[0]["_section"])
        self.assertEqual(read_review_stats(review), {"streak": "6", "total_done": "12"})

    def test_mark_solved_keeps_active_when_review_registration_fails(self):
        number = self.first_active_number()
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace("## 待复习 / 进行中", "## broken"),
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "待复习 / 进行中"):
            mark_solved(self.config, number)
        self.assertEqual(status_for(self.config, number), ACTIVE)
        self.assertNotIn(number, read_review_completed(review))

    def test_mark_solved_recovers_record_write_failure_idempotently(self):
        number = self.first_active_number()
        with mock.patch.object(lc_workflow, "save_record", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(OSError, "write failed"):
                mark_solved(self.config, number)
        self.assertEqual(status_for(self.config, number), ACTIVE)
        self.assertIn(number, read_review_completed(self.config["review_file"]))
        self.assertEqual(read_review_stats(self.config["review_file"])["total_done"], "1")

        mark_solved(self.config, number)
        self.assertEqual(status_for(self.config, number), SOLVED)
        self.assertEqual(sum(row["题号"] == number for row in review_rows(self.config)), 1)
        self.assertEqual(read_review_stats(self.config["review_file"])["total_done"], "1")

    def test_missing_note_does_not_block_next_question(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        output = draw(self.config)
        self.assertIn("🎯 本批第", output)
        self.assertEqual(status_for(self.config, number), SOLVED)
        active_numbers = [
            lc_go.field(row, "题号")
            for row in record_rows(self.config)
            if lc_go.field(row, "状态") == ACTIVE
        ]
        self.assertEqual(len(active_numbers), 1)
        self.assertNotEqual(active_numbers[0], number)

    def test_missing_note_problem_enters_normal_review_when_due(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        self.mock_date.today.return_value = RealDate(2026, 1, 4)
        snapshot = status_snapshot(self.config)
        self.assertEqual(snapshot["recommended_action"], "review")
        self.assertTrue(any(row["题号"] == number for row in snapshot["due_reviews"]))
        self.assertEqual(snapshot["missing_notes"][0]["题号"], number)

    def test_manual_completion_disappears_from_missing_notes_after_note_created(self):
        mark_solved(self.config, "1")
        create_reserved_note(self.config, "1")
        result = mark_noted(self.config, "1")
        self.assertIn("没有每日抽取记录", result)
        self.assertEqual(status_snapshot(self.config)["missing_notes"], [])

    def test_mark_noted_requires_note_file_and_preserves_review_progress(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        before_entry = dict(read_review_entries(self.config["review_file"])[number])
        before_stats = dict(read_review_stats(self.config["review_file"]))
        with self.assertRaisesRegex(ValueError, "题解尚未写入"):
            mark_noted(self.config, number)
        self.assertEqual(status_for(self.config, number), SOLVED)

        create_reserved_note(self.config, number)
        result = mark_noted(self.config, number)
        self.assertIn("题解已补齐", result)
        self.assertEqual(status_for(self.config, number), DONE)
        self.assertEqual(read_review_entries(self.config["review_file"])[number], before_entry)
        self.assertEqual(read_review_stats(self.config["review_file"]), before_stats)

    def test_mark_noted_is_idempotent(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        create_reserved_note(self.config, number)
        mark_noted(self.config, number)
        before_review = self.config["review_file"].read_text(encoding="utf-8")
        result = mark_noted(self.config, number)
        self.assertIn("状态无需修改", result)
        self.assertEqual(self.config["review_file"].read_text(encoding="utf-8"), before_review)

    def test_review_result_pass_advances_stage_and_updates_activity(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        self.mock_date.today.return_value = RealDate(2026, 1, 4)
        result = review_result(self.config, number, "pass")
        row = read_review_entries(self.config["review_file"])[number]
        self.assertIn("本轮通过", result)
        self.assertEqual(row["阶段"], "1")
        self.assertEqual(row["下次复习"], "2026-01-11")
        self.assertEqual(row["掌握度"], "🌿")
        self.assertEqual(row["复习次数"], "1")
        self.assertIn('last_active: "2026-01-04"', self.config["review_file"].read_text(encoding="utf-8"))

    def test_review_result_fail_resets_to_stage_zero(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                " | 0 | 2026-01-04 | 🌱 | 0 |",
                " | 2 | 2026-01-04 | 🌳 | 4 |",
            ),
            encoding="utf-8",
        )
        self.mock_date.today.return_value = RealDate(2026, 1, 4)
        review_result(self.config, number, "fail")
        row = read_review_entries(self.config["review_file"])[number]
        self.assertEqual(row["阶段"], "0")
        self.assertEqual(row["下次复习"], "2026-01-07")
        self.assertEqual(row["掌握度"], "🌱")
        self.assertEqual(row["复习次数"], "5")

    def test_review_result_stage_two_pass_graduates(self):
        number = self.first_active_number()
        mark_solved(self.config, number)
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                " | 0 | 2026-01-04 | 🌱 | 0 |",
                " | 2 | 2026-01-04 | 🌳 | 2 |",
            ),
            encoding="utf-8",
        )
        self.mock_date.today.return_value = RealDate(2026, 1, 4)
        result = review_result(self.config, number, "pass")
        row = read_review_entries(self.config["review_file"])[number]
        self.assertIn("已从阶段2毕业", result)
        self.assertIn("已毕业", row["_section"])
        self.assertEqual(row["毕业日期"], "2026-01-04")

    def test_due_review_blocks_new_batch_without_side_effect(self):
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                "## 已毕业 🎓",
                "| 1 | 两数之和 | 哈希 | [笔记](./题解/1.md) | 0 | 2026-01-01 | 🌱 | 0 |\n\n## 已毕业 🎓",
            ),
            encoding="utf-8",
        )
        output = draw(self.config)
        self.assertIn("今日复习（1 题到期）", output)
        self.assertFalse(self.config["record_file"].exists())
        self.assertEqual(status_snapshot(self.config)["recommended_action"], "review")

    def test_force_new_can_override_due_review(self):
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                "## 已毕业 🎓",
                "| 1 | 两数之和 | 哈希 | [笔记](./题解/1.md) | 0 | 2026-01-01 | 🌱 | 0 |\n\n## 已毕业 🎓",
            ),
            encoding="utf-8",
        )
        output = draw(self.config, force_new=True)
        self.assertIn("🎯 本批第", output)
        self.assertTrue(self.config["record_file"].exists())

    def test_skip_current_activates_next_question(self):
        number = self.first_active_number()
        output = skip_current(self.config)
        self.assertIn("🎯 本批第", output)
        self.assertEqual(status_for(self.config, number), lc_go.SKIPPED)
        active = [row for row in record_rows(self.config) if lc_go.field(row, "状态") == ACTIVE]
        self.assertEqual(len(active), 1)

    def test_cross_day_active_question_is_resumed(self):
        number = self.first_active_number()
        self.mock_date.today.return_value = RealDate(2026, 1, 2)
        snapshot = status_snapshot(self.config)
        self.assertEqual(snapshot["recommended_action"], "resume_new")
        self.assertEqual(snapshot["current_new_question"]["题号"], number)
        output = draw(self.config)
        self.assertIn(f"{number}.", output)
        self.assertEqual(status_snapshot(self.config)["current_new_question"]["题号"], number)

    def test_cross_day_active_question_can_be_skipped(self):
        number = self.first_active_number()
        self.mock_date.today.return_value = RealDate(2026, 1, 2)
        output = skip_current(self.config)
        self.assertIn("🎯 本批第", output)
        active = status_snapshot(self.config)["current_new_question"]
        self.assertIsNotNone(active)
        self.assertNotEqual(active["题号"], number)

    def test_status_reports_day_complete_when_today_batch_is_exhausted(self):
        self.first_active_number()
        while True:
            snapshot = status_snapshot(self.config)
            active = snapshot["current_new_question"]
            if active is None:
                break
            mark_solved(self.config, active["题号"])
            if any(lc_go.field(row, "状态") == lc_go.PENDING for row in record_rows(self.config)):
                draw(self.config)
        self.assertEqual(status_snapshot(self.config)["recommended_action"], "day_complete")

    def test_explicit_new_batch_starts_second_batch_after_day_complete(self):
        self.first_active_number()
        while True:
            snapshot = status_snapshot(self.config)
            active = snapshot["current_new_question"]
            if active is None:
                break
            mark_solved(self.config, active["题号"])
            if any(lc_go.field(row, "状态") == lc_go.PENDING for row in record_rows(self.config)):
                draw(self.config)
        self.assertEqual(status_snapshot(self.config)["recommended_action"], "day_complete")
        output = draw(self.config, force_new=True, new_batch=True)
        self.assertIn("🎯 本批第", output)
        batches = lc_go.read_batches(self.config["record_file"].read_text(encoding="utf-8").splitlines())
        today_batches = [batch for batch in batches if lc_go.batch_date(batch) == "2026-01-01"]
        self.assertEqual(len(today_batches), 2)
        active = status_snapshot(self.config)["current_new_question"]
        self.assertIsNotNone(active)

    def test_new_batch_does_not_abandon_pending_questions(self):
        self.first_active_number()
        active_before = status_snapshot(self.config)["current_new_question"]["题号"]
        output = draw(self.config, force_new=True, new_batch=True)
        self.assertIn(f"{active_before}.", output)
        batches = lc_go.read_batches(self.config["record_file"].read_text(encoding="utf-8").splitlines())
        today_batches = [batch for batch in batches if lc_go.batch_date(batch) == "2026-01-01"]
        self.assertEqual(len(today_batches), 1)

    def test_new_batch_reports_when_catalog_is_fully_completed(self):
        hot100 = self.config["hot100_list"]
        hot100.write_text(hot100.read_text(encoding="utf-8").replace("- [ ] ", "- [x] "), encoding="utf-8")
        record = self.config["record_file"]
        record.write_text(
            "\n".join([
                "## 2026-01-01 · 第 1 批",
                "",
                "| " + " | ".join(lc_go.HEADERS) + " |",
                "|" + "---|" * len(lc_go.HEADERS),
                "| 1 | 1 | 两数之和 | x | Hot 100 | 哈希 | 哈希 | ✅ |",
                "",
            ]),
            encoding="utf-8",
        )
        output = draw(self.config, force_new=True, new_batch=True)
        self.assertIn("当前题单已经全部完成", output)

    def test_status_is_read_only(self):
        self.first_active_number()
        before = self.config["record_file"].read_bytes()
        snapshot = status_snapshot(self.config)
        after = self.config["record_file"].read_bytes()
        self.assertEqual(before, after)
        self.assertEqual(snapshot["recommended_action"], "resume_new")

    def test_review_completed_union_prevents_redraw(self):
        hot100_lines = self.config["hot100_list"].read_text(encoding="utf-8").splitlines()
        updated_lines = []
        for line in hot100_lines:
            if line.startswith("- [ ] 1. "):
                updated_lines.append(line)
            elif line.startswith("- [ ] "):
                updated_lines.append(line.replace("- [ ] ", "- [x] ", 1))
            else:
                updated_lines.append(line)
        self.config["hot100_list"].write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
        review = self.config["review_file"]
        review.write_text(
            review.read_text(encoding="utf-8").replace(
                "## 已毕业 🎓",
                "| 1 | 两数之和 | 哈希 | [笔记](./题解/0001.md) | 0 | 2099-01-01 | 🌱 | 0 |\n\n## 已毕业 🎓",
            ),
            encoding="utf-8",
        )
        self.assertIn("1", read_review_completed(self.config["review_file"]))
        output = draw(self.config)
        self.assertIn("题单全部完成", output)


if __name__ == "__main__":
    unittest.main()

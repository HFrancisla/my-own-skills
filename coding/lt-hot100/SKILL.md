---
name: lt-hot100
description: LeetCode 题单刷题调度与间隔复习。
disable-model-invocation: true
---

# lt-hot100

状态命令入口：`python3 scripts/lc_go.py`（在技能根目录执行）。

## 1. 入口与路由

新会话先运行只读命令 `--status`，获取生效路径 `paths`（若配置了 `style_guide`，一并读取并全程遵循）与 `recommended_action`，按表路由。

| `recommended_action` | 动作 |
|---|---|
| `review` | 读取 [references/review.md](./references/review.md) |
| `resume_new` / `draw_new` | 按「2. 新题出题与续接」执行 `--draw` |
| `day_complete` | 回报今日批次完成并收尾 |

**用户明确指令优先于 `--status`**：

- **先做新题或今日批次完成后加练**：执行 `--draw --force`，按「2. 新题出题与续接」出题。
- **跳过当前题**：直接切到下一题；新题执行 `--skip`，复习题按 [references/review.md](./references/review.md) 仅本轮排除。
- **提交新题代码或声明做完**（有无抽题上下文均可）：读取 [references/done.md](./references/done.md)。
- **复习专场、指定旧题、提交复习回答或超额复习加练**：读取 [references/review.md](./references/review.md)。
- **单独补写题解笔记**：读取 [references/note-template.md](./references/note-template.md) 直接写盘。
- **修改配置**：编辑 `paths.config_file`；扩展题单也可直接放入 `<data_dir>/lists/*.md`。
- **暂停或停止**：回报当前未完项（`▶️` 或到期复习）后直接收尾，保持状态不变。

## 2. 新题出题与续接

1. 执行 `python3 scripts/lc_go.py --draw`（或 `--draw --force`）获取当前题。
2. 按**盲考**发出题目并附本批进度，结束本轮回复。
3. 用户主动求助时，**按题取参考**给出渐进提示，把完整解法留给用户推导。
4. 收到代码或完成声明后，读取 [references/done.md](./references/done.md)。

## 3. 全局不变量

- **单题闭环**：当前题验收通过或用户明确跳过后，再推进同类下一题。
- **脚本唯一写入**：题单勾选、每日记录与复习台账经由 `python3 scripts/lc_go.py` 写入，`assets/` 只读；题解笔记与 `config.json` 由本会话直接写盘。每次脚本写入后运行 `--status` 路由下一步。
- **盲考**：每次仅出一道题，输出仅含题号、题名、链接（新题附本批进度），发题后立即结束本轮回复；待用户作答或求助后再展开专题、提示、历史笔记或解法。
- **会话范围与题号**：题号优先取用户明确指定，其次取当前对话题。收尾边界按会话范围执行：
  - **日常**（默认）：按 `--status` 连续推进至 `day_complete`。
  - **复习专场**：清完今日额度或当前可复习题即收尾；用户明确要求加练时才超额。
  - **单题**：完成该题登记或考核后即收尾。
- **按题取参考**：需要提示、讲解、核验代码或写笔记时，查 `reference_dirs` 中当前题的对应解法，有则优先基于该解法提供。

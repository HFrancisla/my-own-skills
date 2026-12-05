---
name: lt-hot100
description: LeetCode Hot 100 及可扩展题单的刷题调度、新题训练与间隔复习。
disable-model-invocation: true
---

# lt-hot100

状态命令入口：`python3 scripts/lc_go.py`（在技能根目录执行）。

## 1. 入口与路由

新会话或路径未知时，先运行 `--show-paths` 获取生效路径与 `initialization_state`：

- `uninitialized` / `broken`（或后续 `--status` 返回 `initialize` / `repair`）：运行 `--init`，确认返回 `ready` 后再运行 `--status`。
- `ready`：运行只读命令 `--status`，按 `recommended_action` 路由：

| `recommended_action` | 动作 |
|---|---|
| `resume_new` / `draw_new` | 按「2. 新题出题与续接」执行 `--draw` |
| `review` | 读取 [references/review.md](./references/review.md) |
| `day_complete` | 回报今日批次完成并收尾；用户明确加练时执行 `--new-batch` |

**用户明确指令优先于 `--status`**：

- **先做新题（越过到期复习）**：`python3 scripts/lc_go.py --draw --force-new`
- **今日批次完成后加练**：`python3 scripts/lc_go.py --new-batch`
- **跳过当前题**：表示未作答，不计 `fail`，不讲解；新题执行 `--skip`，复习题仅在本轮会话排除且不改复习记录。
- **提交新题代码或声明做完**（有无抽题上下文均可）：读取 [references/done.md](./references/done.md)
- **复习专场、指定旧题考核或提交复习回答**：读取 [references/review.md](./references/review.md)
- **单独补写或生成题解笔记**：读取 [references/note-template.md](./references/note-template.md)，写盘后执行 `python3 scripts/lc_go.py --mark-noted <题号>` 并重跑 `--status`
- **自定义或修改配置**（数据目录、站点、扩展题单、参考目录、规范）：先查 `--help` 再随 `--init` 传入；扩展题单也可直接放入 `<data_dir>/lists/*.md`
- **暂停或停止**：说明当前未完项（`▶️` 或到期复习）后直接收尾，保持持久状态不变

## 2. 新题出题与续接

1. 执行 `python3 scripts/lc_go.py --draw`（或上述覆盖参数）获取当前题；跨天未完成的 `▶️` 由脚本自动续接。
2. 按**盲考**规则发出题目并附本批进度，立即结束本轮回复。
3. 用户主动求助时，**按题取参考**给出渐进提示，把完整解法留给用户推导。
4. 收到代码或完成声明后，转入 [references/done.md](./references/done.md)。

## 3. 全局不变量

- **单题闭环**：除明确“跳过”外，当前题未做对不得进入下一题。
- **脚本唯一写入**：题单勾选、每日记录、复习台账与配置全部经由 `python3 scripts/lc_go.py` 写入（仅题解笔记文件直接写盘后再调 `--mark-noted`），`assets/` 保持只读。初始化、解题登记、补齐笔记或保存考核结果后，运行 `--status` 路由下一步。
- **`📝` 即完成**：`📝` 与 `✅` 均表示已解出、已勾题单并已入复习表，可直接推进抽题或复习；两者唯一区别是题解笔记文件是否已落盘。
- **盲考**：每次仅出一道待作答题，输出仅含题号、题名、链接（新题附本批进度）；发题后立即结束本轮回复，待用户独立作答或主动求助后再展开专题、提示、历史笔记或解法。
- **会话范围与题号**：题号优先取用户明确指定，其次取当前对话题。收尾边界按会话范围执行：
  - **日常**（默认）：按 `--status` 连续推进至 `day_complete`。
  - **复习专场**：清完本轮到期题即收尾。
  - **单题**：完成该题登记或考核后即收尾。
- **编码规范**：若配置了 `style_guide`，会话开始时先读取并全程遵循。
- **按题取参考**：需要提示、讲解、核验代码或写笔记时，查 `reference_dirs` 中当前题的对应解法，有则优先基于该解法提供。

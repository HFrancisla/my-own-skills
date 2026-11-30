---
name: lt-hot100
description: LeetCode Hot 100 及可扩展题单的刷题调度、新题训练与间隔复习。
disable-model-invocation: true
---

# lt-hot100

使用 `python3 scripts/lc_go.py` 管理刷题状态。主文件负责初始化、路由、新题出题与全局不变量，验收、复习与写笔记按分支加载对应文档。

## 1. 入口与路由

新会话或数据路径不明时，先运行 `python3 scripts/lc_go.py --show-paths` 获取生效路径与 `initialization_state`：

- `uninitialized` / `broken`：直接运行 `python3 scripts/lc_go.py --init`，成功后运行 `--status`（仅当用户要求自定义数据目录、站点、扩展题单、参考目录或规范时，先看 `--help` 再传对应参数；扩展题单也可直接放入 `<data_dir>/lists/*.md`）。
- `ready`：运行只读命令 `python3 scripts/lc_go.py --status`，以 `recommended_action` 路由：

| `recommended_action` | 动作 |
|---|---|
| `resume_new` / `draw_new` | 按「2. 新题出题与续接」执行 `--draw` |
| `review` | 读取 [references/review.md](./references/review.md) |
| `day_complete` | 回报今日批次完成并收尾；用户明确加练时执行 `--new-batch` |
| `initialize` / `repair` | 执行 `--init` 后重跑 `--status` |

**用户明确指令优先于 `--status`**：

- **先做新题（越过到期复习）**：`python3 scripts/lc_go.py --draw --force-new`
- **今日批次完成后加练**：`python3 scripts/lc_go.py --new-batch`
- **跳过当前新题（`▶️`）**：`python3 scripts/lc_go.py --skip`
- **跳过当前复习题**：仅在本轮会话排除该题、保留原复习日期（`--skip` 仅作用于新题）
- **提交新题代码 / 声明做完**（有无抽题上下文均可）：读取 [references/done.md](./references/done.md)
- **复习专场 / 指定旧题 / 提交复习回答**：读取 [references/review.md](./references/review.md)
- **暂停或停止**：说明当前未完项（`▶️` 或到期复习）后直接收尾，保持持久状态不变

## 2. 新题出题与续接

1. 执行 `python3 scripts/lc_go.py --draw`（或上述覆盖参数）获取当前题；跨天未完成的 `▶️` 由脚本自动续接。
2. **盲考呈现**：只展示题号、题名、链接与本批进度；发出题目后结束本轮回复，等用户作答或求助再讨论专题与思路。
3. 用户主动要提示时，仅读取 `reference_dirs` 中与当前题相关的材料，给出渐进提示，把完整解法留给用户推导。
4. 收到代码或完成声明后，转入 [references/done.md](./references/done.md)。

## 3. 按分支加载文档

| 触发分支 | 文档 |
|---|---|
| 提交新题代码或声明完成 | [references/done.md](./references/done.md) |
| `recommended_action=review`、复习专场、指定旧题考核或提交复习回答 | [references/review.md](./references/review.md) |
| 仅在生成或补齐题解笔记时 | [references/note-template.md](./references/note-template.md) |

## 4. 全局不变量

- **脚本唯一写入**：所有持久状态变更均通过 `python3 scripts/lc_go.py` 完成；每次状态变更后重跑 `--status` 路由下一步。`assets/` 只读。
- **`📝` 与 `✅` 等价完成**：两者均表示已解出、已勾题单、已入复习表且不阻塞后续抽题或复习；唯一区别是题解笔记文件是否存在。
- **单题与盲考**：每次只给一道待作答题；先让用户独立输出，再展开讲解、对比历史笔记或给出答案。
- **范围与题号**：题号优先取用户明确指定，其次当前对话题。日常范围按 `--status` 连续推进至 `day_complete`；复习专场清完到期题即收尾；单题范围完成该题登记后直接收尾。
- **参考与规范**：提示、讲解、考核或写笔记时，只读取 `reference_dirs` 中与当前题相关的材料；配置了 `style_guide` 时按其执行。

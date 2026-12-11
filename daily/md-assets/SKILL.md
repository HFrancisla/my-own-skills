---
name: md-assets
description: 将 Markdown 知识文档中的图像和 HTML 可视化持久化为 GitHub 图床图片，或按语义改写为准确的 Plaintext。
disable-model-invocation: true
---

# MD Assets

## 流程

1. **按内容类型路由**：按下方策略表确定每处内容的最终形式。纯文字内容直接写入 Markdown，跳过脚本与图床流程。
2. **转换或发布资产**：对需要转图床或转 Markdown 的资产，在 **Skill 根目录**运行 `scripts/publish.py`。发布前确认资产内容与元数据可公开；图片仅采纳 `status=success`、`kind=image`、`verified=true` 返回的 `markdown` 字段，`kind=text` 时直接采纳返回的 Markdown。
3. **异常兜底**：按脚本报错修复；无法修复时按语义改写为准确的 `plaintext`，禁止猜测或编造 URL。
4. **完成验收**：文档中每一处图像、展示型 HTML、文本图形与交互图均已转换为已验证图床链接、标准 Markdown/LaTeX 或语义 `plaintext`；全文零展示型 HTML、零文本图形渲染围栏、零本地预览路径。

## 内容路由策略

| 内容类型 | 最终形式 |
| --- | --- |
| 文字、列表、表格、公式 | Markdown / LaTeX；允许无属性的 `<sub>`、`<sup>`、`<kbd>` |
| 普通教学代码围栏 | 原样保留 |
| 新建图形 | 生成自包含静态 SVG（含 `xmlns` 及 `viewBox` 或宽高），发布到图床 |
| 已有 SVG / PNG / JPEG | 保留原格式，发布到图床 |
| 语义 HTML | 交由脚本转为 Markdown |
| 展示型 HTML | 优先提取独立 SVG 发布；否则由脚本截图为 PNG 发布（脚本自动禁用脚本与外部资源） |
| Mermaid / PlantUML / Graphviz 等文本图形 | 按语义改写为 `plaintext` 围栏，保留节点、关系、方向、数值、单位与结论 |
| Canvas / JS 交互图 | 发布原应用导出的静态图并文字补充交互信息；无法还原时改写为 `plaintext` 并说明缺失 |

## 脚本用法与环境

所有命令均在 **Skill 根目录**执行（通过 `uv run --locked` 复用锁定依赖；完整参数见 `--help`）：

```bash
# 发布资产到 GitHub 图床（必填 --alt）
uv run --locked python scripts/publish.py <源文件> --alt "准确描述" --publish

# 截取 HTML 指定区域为 PNG 并发布
uv run --locked python scripts/publish.py <源文件> --alt "准确描述" --selector "#diagram" --format png --publish

# 本地预览（仅用于检查效果，产出 verified=false，不可写入最终文档）
uv run --locked python scripts/publish.py <源文件> --alt "准确描述" --preview-dir <目录>
```

### 首次发布与按需依赖

- **图床配置**：运行 `--show-config` 查看状态；未初始化时先向用户确认公开仓库名，再执行 `uv run --locked python scripts/publish.py --init --repository <用户名/仓库名>`（可选 `--branch`、`--prefix`）。
- **认证**：脚本自动读取 `GITHUB_TOKEN` / `GH_TOKEN` 或 `gh auth token`；仅在报缺认证时引导执行 `gh auth login`。凭据保持不落盘、不输出到对话。
- **浏览器**：仅在 HTML 截图或 SVG 转 PNG 报缺 Chromium 时执行 `uv run --locked playwright install chromium`。

# 在线字幕下载与语音转录

## 在线视频字幕下载

先确认 `yt-dlp --version` 可用，再运行 `yt-dlp --no-playlist --list-subs "<视频URL>"`，分别检查人工字幕与自动字幕区。遇到登录或访问受限时先按 [`platform-auth.md`](platform-auth.md) 处理。

### 选轨规则（单轨下载）

每次尝试只选择一条轨道。人工轨道用 `--write-subs`，自动轨道用 `--write-auto-subs`；轨道类型不明确时先试 `--write-subs`，未生成 SRT 再改用 `--write-auto-subs`。

- **YouTube**：先省略 `--sub-langs` 使用默认轨道（英语）；不可用时优先选 `en`，其次第一条 `en.*`。列表出现自动字幕时，即使末尾显示 `has no subtitles`，仍用 `--write-auto-subs` 尝试下载。
- **Bilibili**：先选第一条非 `danmaku` 人工字幕，其次第一条非 `danmaku` 自动字幕，并使用其列表中的实际语言代码；仍不可用时回退一条中文轨道（`zh.*` 或 `ai-zh`）。所有 Bilibili 字幕下载命令均以 `--sub-langs "<实际语言代码>,-danmaku"` 排除弹幕。

### 下载命令

将 `<输出目录>` 替换为主流程目录，`<语言参数>` 按选轨规则填写（YouTube 默认选择时省略）：

```bash
yt-dlp --no-playlist --skip-download --write-subs \
  <语言参数> \
  --sub-format "srt/best" --convert-subs srt \
  -P "<输出目录>" -o "%(title)s.%(ext)s" "<视频URL>"
```

人工轨道不可用时改试自动轨道；默认轨道失败时按平台规则回退。所有字幕轨道均不可用或下载失败时，转入下方语音转录。

## 语音转录（本地音视频或无字幕回退）

本地音视频直接运行转录脚本。视频 URL 先获取音频（认证参数沿用字幕请求），以输出的最终文件路径作为转录输入：

```bash
yt-dlp --no-playlist --no-simulate -f "ba/b" -x --audio-format best \
  -P "<输出目录>" -o "%(title)s.%(ext)s" --print after_move:filepath "<视频URL>"
```

运行转录脚本：

```bash
python "<skill目录>/scripts/transcribe.py" "<音视频文件>" -o "<输出目录>"
```

脚本在 stdout 输出生成的 SRT 路径，取得后回到主流程第 2 步，并在最终交付时注明来源为语音转录；音频获取或转录失败时报告具体原因。

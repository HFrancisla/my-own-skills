# 登录与访问受限

## 认证重试

- **Cookie 路径**：Bilibili 使用 `~/.config/transcribe/bilibili.cookies.txt`，YouTube 使用 `~/.config/transcribe/youtube.cookies.txt`。
- **自动重试一次**：目标站点 Cookie 文件存在时，直接用于重试，无需逐次向用户确认。在 [`platform-subtitles.md`](platform-subtitles.md) 的 `yt-dlp` 命令（`--list-subs`、字幕下载、音频下载）中统一追加：

```bash
--cookies "$HOME/.config/transcribe/<站点>.cookies.txt"
```

- **凭据隔离**：仅将文件路径传给 `yt-dlp`；不读取、打印、记录 Cookie 内容，也不向用户索取密码、验证码或 Cookie 文本。

## 站点触发条件

- **Bilibili**：出现 `Subtitles are only available when logged in` 或仅列出 `danmaku` 时，带 Cookie 重运行 `--list-subs`，随后按 [`platform-subtitles.md`](platform-subtitles.md) 继续。
- **YouTube**：出现私人、年龄限制、会员内容或 `Sign in to confirm` 提示时，带 Cookie 重试一次。

## 失败处理

无可用 Cookie 或带 Cookie 仍被拒绝时，停止带登录态的重复尝试。若仍可获取音频则转入语音转录；否则报告具体阻碍，并提示用户可将对应站点的 Netscape 格式 Cookie 保存至 `~/.config/transcribe/<站点>.cookies.txt`（格式示例见 [`../auth/cookies.example.txt`](../auth/cookies.example.txt)）。

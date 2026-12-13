#!/usr/bin/env python3
"""按需将本地音视频转录为 SRT，优先 GPU，失败时回退 CPU。"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from itertools import pairwise
from pathlib import Path

from srt_to_txt import TIMESTAMP_RE

GPU_MODEL = "turbo"
CPU_MODEL = "small"


def cuda_env(executable: str) -> dict[str, str]:
    """从 uv tool 的实际安装位置查找 NVIDIA 动态库。"""
    root = Path(executable).resolve().parent.parent
    libraries = sorted(root.glob("lib/python*/site-packages/nvidia/*/lib"))
    env = os.environ.copy()
    paths = [str(path) for path in libraries if path.is_dir()]
    if paths:
        if env.get("LD_LIBRARY_PATH"):
            paths.append(env["LD_LIBRARY_PATH"])
        env["LD_LIBRARY_PATH"] = os.pathsep.join(paths)
    return env


def valid_srt(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeError:
        return False
    return any(
        TIMESTAMP_RE.fullmatch(line) and following.strip()
        for line, following in pairwise(lines)
    )


def transcribe(source: Path, output_dir: Path) -> Path:
    source = source.expanduser().absolute()
    if not source.is_file():
        raise RuntimeError(f"输入文件不存在：{source}")
    executable = shutil.which("whisper-ctranslate2")
    if not executable:
        raise RuntimeError("未找到 whisper-ctranslate2，请先安装对应 uv tool。")

    output_dir = output_dir.expanduser().absolute()
    output_dir.mkdir(parents=True, exist_ok=True)
    target = output_dir / f"{source.stem}.srt"
    attempts = (
        ("cuda", GPU_MODEL, "int8_float16", cuda_env(executable)),
        ("cpu", CPU_MODEL, "int8", None),
    )

    # 在独立临时目录生成字幕，避免把旧文件或失败时的残留输出视为成功。
    with tempfile.TemporaryDirectory(prefix=".transcribe-", dir=output_dir) as tmp:
        generated = Path(tmp) / target.name
        for device, model, compute_type, env in attempts:
            result = subprocess.run(
                [
                    executable,
                    str(source),
                    "--model",
                    model,
                    "--device",
                    device,
                    "--compute_type",
                    compute_type,
                    "--task",
                    "transcribe",
                    "--vad_filter",
                    "True",
                    "--output_format",
                    "srt",
                    "--output_dir",
                    tmp,
                ],
                check=False,
                env=env,
                stdout=sys.stderr,
            )
            if result.returncode == 0 and valid_srt(generated):
                generated.replace(target)
                return target
            generated.unlink(missing_ok=True)
            if device == "cuda":
                print(
                    f"GPU 转录失败或未生成有效 SRT（退出码 {result.returncode}），回退 CPU。",
                    file=sys.stderr,
                )
            else:
                raise RuntimeError(
                    f"CPU 转录失败或未生成有效 SRT（退出码 {result.returncode}）。"
                )

    raise RuntimeError("未生成有效 SRT。")


def main() -> None:
    parser = argparse.ArgumentParser(description="将本地音视频转录为 SRT")
    parser.add_argument("source", type=Path, help="输入音视频文件")
    parser.add_argument(
        "-o", "--output-dir", type=Path, help="输出目录（默认输入文件所在目录）"
    )
    args = parser.parse_args()
    try:
        target = transcribe(
            args.source, args.output_dir or args.source.expanduser().parent
        )
    except (RuntimeError, OSError) as exc:
        parser.exit(1, f"{exc}\n")
    print(target)


if __name__ == "__main__":
    main()

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import transcribe

SRT = "1\n00:00:00,000 --> 00:00:01,000\n测试字幕\n\n"


class TranscribeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "中文 音频.m4a"
        self.source.touch()
        self.out = self.root / "out"
        self.out.mkdir()
        self.target = self.out / "中文 音频.srt"
        self.cli = self.root / "tool" / "bin" / "whisper-ctranslate2"
        self.cli.parent.mkdir(parents=True)
        self.cli.touch()
        patcher = patch.object(transcribe.shutil, "which", return_value=str(self.cli))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_cuda_env_uses_resolved_tool_without_python_version(self):
        library = (
            self.cli.parent.parent / "lib/python3.99/site-packages/nvidia/cublas/lib"
        )
        library.mkdir(parents=True)
        link = self.root / "cli"
        link.symlink_to(self.cli)
        with patch.dict(os.environ, {"LD_LIBRARY_PATH": "/existing"}):
            env = transcribe.cuda_env(str(link))
            self.assertEqual(env["LD_LIBRARY_PATH"], f"{library}{os.pathsep}/existing")
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], "/existing")

    def test_gpu_success_and_cpu_fallback(self):
        for fail_gpu in (False, True):
            with self.subTest(fail_gpu=fail_gpu):
                devices = []

                def run(args, *, devices=devices, fail_gpu=fail_gpu, **kwargs):
                    device = args[args.index("--device") + 1]
                    devices.append(device)
                    output = (
                        Path(args[args.index("--output_dir") + 1]) / self.target.name
                    )
                    self.assertEqual(
                        args[args.index("--model") + 1],
                        "turbo" if device == "cuda" else "small",
                    )
                    self.assertEqual(
                        args[args.index("--compute_type") + 1],
                        "int8_float16" if device == "cuda" else "int8",
                    )
                    self.assertEqual(args[args.index("--vad_filter") + 1], "True")
                    output.write_text(
                        "invalid" if fail_gpu and device == "cuda" else SRT
                    )
                    return subprocess.CompletedProcess(args, 0)

                with patch.object(transcribe.subprocess, "run", side_effect=run):
                    self.assertEqual(
                        transcribe.transcribe(self.source, self.out), self.target
                    )
                self.assertEqual(devices, ["cuda", "cpu"] if fail_gpu else ["cuda"])
                self.assertEqual(self.target.read_text(), SRT)

    def test_both_fail_without_reusing_stale_subtitle(self):
        self.target.write_text(SRT)
        with (
            patch.object(
                transcribe.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 1),
            ) as run,
            self.assertRaisesRegex(RuntimeError, "CPU 转录失败"),
        ):
            transcribe.transcribe(self.source, self.out)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(self.target.read_text(), SRT)
        self.assertEqual(list(self.out.iterdir()), [self.target])


if __name__ == "__main__":
    unittest.main()

"""Convert and publish one asset; manage a per-user GitHub configuration."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import tomllib
from dataclasses import asdict
from pathlib import Path

from assets import AssetError, RenderConfig, convert
from storage import GitHub, StorageConfig, digest, markdown_image


def config_path() -> Path:
    return Path.home() / ".config" / "md-assets" / "config.toml"


def read_settings(path: Path) -> dict:
    try:
        with path.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        return {}


def parse_settings(settings: dict) -> tuple[StorageConfig | None, RenderConfig]:
    if set(settings) - {"storage", "render"}:
        raise AssetError("配置只支持 storage 和 render，不保存凭据")
    storage = settings.get("storage")
    render = RenderConfig(**settings.get("render", {}))
    if any(type(v) is not int or v <= 0 for v in asdict(render).values()):
        raise AssetError("render 参数必须为正整数")
    return StorageConfig(**storage) if storage is not None else None, render


def config_summary(path: Path, storage: StorageConfig | None, render: RenderConfig) -> dict:
    return {"status": "success", "initialization_state": "ready" if storage else "uninitialized",
            "config_file": str(path), "storage": asdict(storage) if storage else None,
            "render": asdict(render)}


def init_config(path: Path, *, repository: str | None = None,
                branch: str | None = None, prefix: str | None = None) -> dict:
    settings = read_settings(path)
    storage = dict(settings.get("storage", {}))
    storage.update({k: v for k, v in {"repository": repository, "branch": branch, "prefix": prefix}.items()
                    if v is not None})
    if not storage.get("repository"):
        raise AssetError("首次初始化须指定 --repository 用户名/仓库名（公开仓库）")
    settings["storage"] = storage
    cfg, render = parse_settings(settings)
    # TOML basic strings support the same quoted string escapes used here.
    content = "[storage]\n" + "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in asdict(cfg).items())
    if "render" in settings:
        content += "\n[render]\n" + "".join(f"{k} = {v}\n" for k, v in settings["render"].items())
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content)
            f.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    return config_summary(path, cfg, render)


def process(data: bytes, source_type: str, *, cfg: RenderConfig, store: GitHub | None = None,
            alt: str = "", format: str = "auto", selector: str | None = None,
            publish: bool = False, preview_dir: Path | None = None) -> dict:
    result = convert(data, source_type, cfg, format=format, selector=selector)
    if result.kind == "text":
        return {"status": "success", "kind": "text", "output_format": "md",
                "markdown": result.data.decode(), "verified": False}
    if not alt.strip():
        raise AssetError("图片必须提供准确的 --alt")
    if publish:
        if store is None:
            raise AssetError("尚未配置图床；执行 --init --repository 用户名/仓库名")
        return store.publish(result.data, result.format, alt)
    if preview_dir is None:
        raise AssetError("图片需要 --publish 或 --preview-dir")
    preview_dir.mkdir(parents=True, exist_ok=True)
    sha = digest(result.data)
    path = (preview_dir / f"{sha}.{result.format}").resolve()
    path.write_bytes(result.data)
    return {"status": "preview", "kind": "image", "output_format": result.format,
            "path": str(path), "sha256": sha, "verified": False,
            "markdown": markdown_image(alt, path.as_uri())}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, nargs="?")
    p.add_argument("--repository", help="与 --init 联用：公开 GitHub 仓库，用户名/仓库名")
    p.add_argument("--branch", help="与 --init 联用：分支，默认 main")
    p.add_argument("--prefix", help="与 --init 联用：存储目录，默认 images/ai")
    p.add_argument("--type", choices=["svg", "html", "htm", "png", "jpg", "jpeg"])
    p.add_argument("--format", choices=["auto", "svg", "png", "jpg", "markdown"], default="auto")
    p.add_argument("--selector")
    p.add_argument("--alt", default="")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="初始化或更新用户配置（不上传、不验证认证）")
    mode.add_argument("--show-config", action="store_true", help="只读查看用户配置，不检查认证")
    mode.add_argument("--publish", action="store_true", help="确认资产可公开并真实上传")
    mode.add_argument("--preview-dir", type=Path, help="本地预览，不上传")
    args = p.parse_args(argv)
    store = None
    try:
        path = config_path()
        if args.init or args.show_config:
            if args.source or args.type or args.selector or args.alt or args.format != "auto":
                raise AssetError("配置命令不接收资产参数")
        if not args.init and any(x is not None for x in (args.repository, args.branch, args.prefix)):
            raise AssetError("配置参数须与 --init 联用")
        if args.init:
            result = init_config(path, repository=args.repository, branch=args.branch, prefix=args.prefix)
        else:
            storage_cfg, render_cfg = parse_settings(read_settings(path))
            if args.show_config:
                result = config_summary(path, storage_cfg, render_cfg)
            else:
                if args.source is None:
                    raise AssetError("请指定源文件，或使用 --init / --show-config")
                if args.source.stat().st_size > render_cfg.max_bytes:
                    raise AssetError("输入超过大小限制")
                if args.publish and storage_cfg is not None:
                    store = GitHub(storage_cfg, max_bytes=render_cfg.max_bytes)
                result = process(args.source.read_bytes(), args.type or args.source.suffix.lower().lstrip("."),
                                 cfg=render_cfg, store=store, alt=args.alt, format=args.format,
                                 selector=args.selector, publish=args.publish, preview_dir=args.preview_dir)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (AssetError, OSError, ValueError, TypeError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        return 1
    finally:
        if store:
            store.close()


if __name__ == "__main__":
    sys.exit(main())

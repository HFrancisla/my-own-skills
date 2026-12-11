"""Content-addressed GitHub storage, immutable references and byte verification."""
from __future__ import annotations

import base64
import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

import httpx

from assets import AssetError

SHA = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class StorageConfig:
    repository: str
    branch: str = "main"
    prefix: str = "images/ai"

    def __post_init__(self):
        if not isinstance(self.repository, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", self.repository, re.ASCII) or any(part in {".", ".."} for part in self.repository.split("/")):
            raise AssetError("无效 GitHub 仓库")
        if not isinstance(self.branch, str) or not self.branch.strip() or any(ord(c) < 32 or ord(c) == 127 for c in self.branch) or not isinstance(self.prefix, str) or any(x in {"", ".", ".."} for x in self.prefix.split("/")) or not re.fullmatch(r"[\w./-]+", self.prefix, re.ASCII):
            raise AssetError("无效存储路径或分支")


def get_token() -> str:
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.getenv(name, "").strip():
            return os.environ[name].strip()
    try:
        result = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"],
                                capture_output=True, text=True, timeout=10, check=True)
        if result.stdout.strip():
            return result.stdout.strip()
    except FileNotFoundError as exc:
        raise AssetError("未找到 GitHub CLI（gh）；安装 gh 后执行 gh auth login，或配置 GITHUB_TOKEN / GH_TOKEN 环境变量") from exc
    except (OSError, subprocess.SubprocessError):
        pass
    raise AssetError("GitHub 尚未认证；执行 gh auth login，或配置 GITHUB_TOKEN / GH_TOKEN 环境变量")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def markdown_image(alt: str, url: str) -> str:
    alt = " ".join(alt.split()).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]").replace("<", "&lt;").replace(">", "&gt;")
    if not alt:
        raise AssetError("图片必须提供准确的替代文本")
    return f"![{alt}](<{url}>)"


class GitHub:
    def __init__(self, cfg: StorageConfig, *, client: httpx.Client | None = None, token: str | None = None,
                 max_bytes: int = 10 * 1024 * 1024):
        self.cfg = cfg
        self.client = client or httpx.Client(timeout=30, follow_redirects=False)
        self.token = token
        self.owned = client is None
        self.max_bytes = max_bytes

    def close(self):
        if self.owned:
            self.client.close()

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        if self.token is None:
            self.token = get_token()
        try:
            response = self.client.request(method, "https://api.github.com/repos/" + self.cfg.repository + path,
                headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                         "X-GitHub-Api-Version": "2022-11-28"}, **kwargs)
        except httpx.HTTPError as exc:
            raise AssetError(f"GitHub API 网络错误: {type(exc).__name__}") from exc
        return response

    @staticmethod
    def checked(response: httpx.Response, allowed=(200,)) -> dict:
        if response.status_code not in allowed:
            raise AssetError(f"GitHub API 返回 HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise AssetError("GitHub API 响应无效") from exc

    def head(self) -> str:
        data = self.checked(self.request("GET", "/branches/" + quote(self.cfg.branch, safe="")))
        sha = data.get("commit", {}).get("sha", "")
        if not SHA.fullmatch(sha):
            raise AssetError("GitHub 分支提交 SHA 无效")
        return sha

    def url(self, commit: str, path: str) -> str:
        if not SHA.fullmatch(commit):
            raise AssetError("GitHub 提交 SHA 无效")
        return f"https://raw.githubusercontent.com/{self.cfg.repository}/{commit}/{quote(path, safe='/')}"

    def verify(self, url: str, expected_hash: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != "raw.githubusercontent.com":
            raise AssetError("非受信的 GitHub raw URL")
        try:
            # No Authorization header sent to the public raw host.
            with self.client.stream("GET", url) as response:
                if response.status_code != 200:
                    raise AssetError(f"远程图片验证失败: HTTP {response.status_code}")
                h = hashlib.sha256()
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise AssetError("远程图片超过大小限制")
                    h.update(chunk)
                if h.hexdigest() != expected_hash:
                    raise AssetError("远程图片与本地字节不一致")
        except httpx.HTTPError as exc:
            raise AssetError(f"远程图片验证网络错误: {type(exc).__name__}") from exc

    def publish(self, data: bytes, fmt: str, alt: str) -> dict:
        if fmt not in {"svg", "png", "jpg"}:
            raise AssetError("不支持的上传格式")
        if not alt.strip():
            raise AssetError("图片必须提供准确的替代文本")
        repository = self.checked(self.request("GET", ""))
        if repository.get("visibility") != "public":
            raise AssetError("图床必须是公开 GitHub 仓库，未执行上传")
        if repository.get("permissions", {}).get("push") is False:
            raise AssetError("当前账号没有目标仓库写权限")
        sha256 = digest(data)
        path = f"{self.cfg.prefix}/{fmt}/{sha256}.{fmt}"
        endpoint = "/contents/" + quote(path, safe="/")
        # Snapshot lookup and create-only writes; retry concurrent create conflicts.
        deduplicated = False
        for attempt in range(3):
            commit = self.head()
            exists = self.request("GET", endpoint, params={"ref": commit})
            if exists.status_code == 200:
                self.checked(exists)
                deduplicated = True
                break
            if exists.status_code != 404:
                self.checked(exists)
            response = self.request("PUT", endpoint, json={
                "message": f"Add Markdown asset {sha256[:12]}",
                "content": base64.b64encode(data).decode(),
                "branch": self.cfg.branch,
            })
            if response.status_code in {409, 422} and attempt < 2:
                continue
            payload = self.checked(response, (201,))
            commit = payload.get("commit", {}).get("sha", "")
            break
        url = self.url(commit, path)
        self.verify(url, sha256)
        return {"status": "success", "kind": "image", "output_format": fmt,
                "repository_path": path, "commit": commit, "url": url,
                "markdown": markdown_image(alt, url), "sha256": sha256,
                "deduplicated": deduplicated, "verified": True}

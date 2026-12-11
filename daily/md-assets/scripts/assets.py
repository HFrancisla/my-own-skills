"""Deterministic conversion. No network or page scripts during HTML rendering."""
from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from defusedxml import ElementTree as ET
from markdownify import markdownify
from PIL import Image


class AssetError(Exception):
    pass


@dataclass(frozen=True)
class RenderConfig:
    viewport_width: int = 1440
    viewport_height: int = 900
    device_scale_factor: int = 2
    timeout_seconds: int = 30
    max_bytes: int = 10 * 1024 * 1024
    max_pixels: int = 24_000_000


@dataclass(frozen=True)
class Result:
    format: str
    data: bytes
    kind: str = "image"


TEXT_DIAGRAM_LANGUAGES = frozenset("""
mermaid mmd plantuml puml uml graphviz dot d2 nomnoml wavedrom
svgbob tikz ditaa blockdiag seqdiag actdiag nwdiag pikchr kroki
vega vega-lite vega_lite
""".split())
SEMANTIC_INLINE_TAGS = frozenset({"sub", "sup", "kbd"})


def is_text_diagram(language: str) -> bool:
    return language.lower().removeprefix("asset-") in TEXT_DIAGRAM_LANGUAGES


def reject_html_text_diagrams(soup: BeautifulSoup) -> None:
    # A CSS class such as "dot" may merely name a visual marker. Only treat
    # unprefixed, distinctive diagram markers as a source-language declaration.
    distinctive = TEXT_DIAGRAM_LANGUAGES - {"dot", "d2", "uml", "mmd"}
    for node in soup.find_all(True):
        classes = node.get("class", [])
        if isinstance(classes, str):
            classes = classes.split()
        for marker in [node.name, *classes]:
            marker = marker.lower()
            if marker in distinctive or (
                marker.startswith(("language-", "lang-", "asset-"))
                and is_text_diagram(marker.removeprefix("language-").removeprefix("lang-"))
            ):
                raise AssetError("HTML 包含文本型图形描述；请按语义重写为 Plaintext，不能截图源代码")


SVG_NS = "http://www.w3.org/2000/svg"
# Intentionally conservative: independent static SVG, not an HTML document.
SVG_TAGS = set("svg g defs symbol use path rect circle ellipse line polyline polygon text tspan title desc marker linearGradient radialGradient stop clipPath mask pattern filter feGaussianBlur feOffset feBlend feColorMatrix feComposite feFlood feMerge feMergeNode feDropShadow feComponentTransfer feFuncR feFuncG feFuncB feFuncA style".split())
URL_PATTERN = re.compile(r"url\s*\(\s*['\"]?(#[\w.:-]+)['\"]?\s*\)", re.I)


def safe_css(value: str, *, svg_style: bool = False) -> bool:
    # CSS escapes and comment obfuscation must not bypass the URL checks.
    value = re.sub(r"/\*.*?\*/", "", value, flags=re.S)
    remainder = URL_PATTERN.sub("", value)
    if svg_style:
        # Existing SVG assets may embed WOFF2 fonts and keyframes. Remote fonts
        # and CSS imports are not permitted.
        remainder = re.sub(r"""url\(\s*['"]?data:font/woff2;base64,[A-Za-z0-9+/=]+['"]?\s*\)""", "", remainder, flags=re.I)
        remainder = re.sub(r"@(?:keyframes|font-face)\b", "", remainder, flags=re.I)
    return not re.search(r"\\|@|url\s*\(|expression\s*\(|(?:https?|file|javascript|data):|/\*|image-set\s*\(|src\s*\(", remainder, re.I)


def validate_svg(data: bytes) -> None:
    # XML processing instructions are not represented in the parsed tree.
    if re.search(rb"<\?(?!xml\s)", data, re.I):
        raise AssetError("SVG 包含不支持的 XML 处理指令")
    try:
        root = ET.fromstring(data, forbid_dtd=True)
    except Exception as exc:
        raise AssetError("SVG XML 无效或包含 DTD/实体") from exc
    if root.tag != f"{{{SVG_NS}}}svg":
        raise AssetError("SVG 必须有标准 xmlns")
    if not root.get("viewBox") and not (root.get("width") and root.get("height")):
        raise AssetError("SVG 缺少 viewBox 或尺寸")
    viewbox = root.get("viewBox")
    if viewbox is not None:
        try:
            values = [float(v) for v in re.split(r"[\s,]+", viewbox.strip())]
            if len(values) != 4 or not all(map(math.isfinite, values)) or min(values[2:]) <= 0:
                raise ValueError
        except ValueError as exc:
            raise AssetError("SVG viewBox 无效") from exc
    for name in ("width", "height"):
        raw = root.get(name)
        if raw is None:
            continue
        match = re.fullmatch(r"([+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)(?:px|pt|pc|in|cm|mm|q|Q|em|ex|%)?", raw.strip())
        if not match or not math.isfinite(float(match[1])) or float(match[1]) <= 0:
            raise AssetError("SVG 尺寸无效")
    for node in root.iter():
        tag = node.tag.removeprefix(f"{{{SVG_NS}}}")
        if tag not in SVG_TAGS or not node.tag.startswith(f"{{{SVG_NS}}}"):
            raise AssetError(f"SVG 包含非静态或不支持的元素: {tag}")
        if tag == "style" and not safe_css(node.text or "", svg_style=True):
            raise AssetError("SVG 包含不安全 CSS")
        for key, value in node.attrib.items():
            name = key.rsplit("}", 1)[-1].lower()
            if key.startswith("{") and key not in {
                "{http://www.w3.org/1999/xlink}href", "{http://www.w3.org/XML/1998/namespace}space"
            }:
                raise AssetError("SVG 包含未知命名空间属性")
            if name.startswith("on") or name in {"src", "base", "srcset"}:
                raise AssetError("SVG 包含事件或外部资源属性")
            if name == "href":
                if not re.fullmatch(r"#[\w.:-]+", value):
                    raise AssetError("SVG 只允许文档内部 href")
            elif not safe_css(value):
                raise AssetError("SVG 包含外部引用或不安全 CSS")


def validate_raster(data: bytes, cfg: RenderConfig) -> str:
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = {"PNG": "png", "JPEG": "jpg"}.get(img.format)
            if not fmt or img.width * img.height > cfg.max_pixels or getattr(img, "n_frames", 1) != 1:
                raise AssetError("仅支持尺寸受限的静态 PNG/JPEG")
            img.verify()
        with Image.open(io.BytesIO(data)) as img:
            img.load()
        return fmt
    except AssetError:
        raise
    except Exception as exc:
        raise AssetError("位图损坏或无法解码") from exc


def render_page(source: str, cfg: RenderConfig, *, selector: str | None = None,
                svg: bool = False) -> bytes:
    import base64
    if svg:
        encoded = base64.b64encode(source.encode()).decode()
        source = f'<img id="asset" style="display:block;max-width:none" src="data:image/svg+xml;base64,{encoded}">'
        selector = "#asset"
    else:
        soup = BeautifulSoup(source, "html.parser")
        reject_html_text_diagrams(soup)
        # Static HTML only: external resources and executable components cannot be
        # faithfully captured by a network-disabled, JS-disabled browser.
        if soup.find(["script", "iframe", "object", "embed", "canvas", "video", "audio", "link", "base", "meta", "form"]):
            raise AssetError("HTML 包含脚本/动态组件或外部资源；请原生导出静态图像或提供准确文字")
        for node in soup.find_all(True):
            for key, val in node.attrs.items():
                if key.lower().startswith("on") or key.lower() in {"srcset", "ping"}:
                    raise AssetError("HTML 包含事件或外部资源")
                if key in {"src", "poster", "background"} or (key in {"href", "xlink:href"} and node.name != "a"):
                    if not isinstance(val, str) or not (val.startswith("#") or re.match(r"data:image/(?:png|jpeg);base64,", val, re.I)):
                        raise AssetError("HTML 含未内联资源")
                if key == "style" and not safe_css(str(val)):
                    raise AssetError("HTML CSS 含外部资源")
            if node.name == "style" and not safe_css(node.get_text()):
                raise AssetError("HTML CSS 含外部资源")
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as exc:
                if "Executable doesn't exist" in str(exc):
                    raise AssetError("未安装 Chromium；在 Skill 根目录执行 uv run --locked playwright install chromium") from exc
                raise AssetError("Chromium 无法启动；检查系统依赖及浏览器安装") from exc
            try:
                context = browser.new_context(
                    viewport={"width": cfg.viewport_width, "height": cfg.viewport_height},
                    device_scale_factor=cfg.device_scale_factor,
                    java_script_enabled=False, service_workers="block",
                    color_scheme="light", reduced_motion="reduce",
                )
                context.route("**/*", lambda route: route.abort())
                page = context.new_page()
                page.set_default_timeout(cfg.timeout_seconds * 1000)
                page.set_content(source, wait_until="load")
                if svg:
                    page.locator("#asset").evaluate("(img) => img.decode()")
                if selector:
                    target = page.locator(selector)
                    if target.count() != 1:
                        raise AssetError("截图 selector 必须唯一匹配")
                    box = target.bounding_box()
                    if not box or box["width"] <= 0 or box["height"] <= 0:
                        raise AssetError("目标不可见或尺寸为空")
                    width, height = box["width"], box["height"]
                else:
                    width, height = page.locator("html").evaluate(
                        "e => [Math.max(e.scrollWidth, e.clientWidth), Math.max(e.scrollHeight, e.clientHeight)]")
                    target = None
                if width * height * cfg.device_scale_factor ** 2 > cfg.max_pixels:
                    raise AssetError("渲染尺寸超限")
                if target is not None:
                    return target.screenshot(type="png", animations="disabled", timeout=cfg.timeout_seconds * 1000)
                return page.screenshot(type="png", full_page=True, animations="disabled", timeout=cfg.timeout_seconds * 1000)
            finally:
                browser.close()
    except AssetError:
        raise
    except Exception as exc:
        raise AssetError(f"Chromium 渲染失败: {type(exc).__name__}; 检查浏览器安装、尺寸和源文件") from exc


# Description lists (dl/dt/dd) are omitted so markdownify does not flatten term semantics.
SEMANTIC_TAGS = set("html head body main article section div span p br hr h1 h2 h3 h4 h5 h6 strong b em i s del blockquote pre code ul ol li table thead tbody tfoot tr th td a".split()) | SEMANTIC_INLINE_TAGS


def semantic_html(source: str) -> str | None:
    soup = BeautifulSoup(source, "html.parser")
    for node in soup.find_all(True):
        if node.name not in SEMANTIC_TAGS:
            return None
        # CSS layout, merged table cells, and custom attributes may encode meaning.
        if set(node.attrs) - ({"href", "title"} if node.name == "a" else set()):
            return None
        if node.name == "a":
            href = node.get("href", "")
            if urlsplit(href).scheme not in {"http", "https", "mailto", ""}:
                return None
        if node.name == "table":
            rows = node.find_all("tr")
            if not rows or not rows[0].find_all("th") or node.find("table"):
                return None
            counts = [len(row.find_all(["td", "th"], recursive=False)) for row in rows]
            if not counts[0] or len(set(counts)) != 1:
                return None
    return markdownify(str(soup), heading_style="ATX", bullets="-", sub_symbol="<sub>", sup_symbol="<sup>").strip()


def convert(data: bytes, source_type: str, cfg: RenderConfig, *, format: str = "auto",
            selector: str | None = None) -> Result:
    if is_text_diagram(source_type):
        raise AssetError("文本型图形描述不进行渲染；请按语义重写为 Plaintext")
    if not data or len(data) > cfg.max_bytes:
        raise AssetError("输入为空或超过大小限制")
    if source_type in {"jpg", "jpeg", "png"}:
        actual = validate_raster(data, cfg)
        expected = "jpg" if source_type == "jpeg" else source_type
        if actual != expected:
            raise AssetError("图片扩展名与内容不符")
        if format not in {"auto", actual}:
            raise AssetError("保留原始位图格式；不进行有损重编码")
        result = Result(actual, data)
    else:
        try:
            source = data.decode("utf-8-sig")
        except UnicodeError as exc:
            raise AssetError("源文件必须是 UTF-8") from exc
        if source_type == "svg":
            if format not in {"auto", "svg", "png"}:
                raise AssetError("SVG 输出只支持 SVG/PNG")
            validate_svg(source.encode())
            result = Result("png", render_page(source, cfg, svg=True)) if format == "png" else Result("svg", source.encode())
        elif source_type in {"html", "htm"}:
            if format not in {"auto", "svg", "png", "markdown"}:
                raise AssetError("HTML 输出只支持 Markdown/SVG/PNG")
            # HTML5 parsing preserves SVG's case-sensitive attributes (viewBox,
            # preserveAspectRatio, etc.). Only extract a genuinely standalone SVG;
            # wrapper CSS may alter an embedded diagram.
            soup = BeautifulSoup(source, "html5lib")
            reject_html_text_diagrams(soup)
            semantic = semantic_html(source) if not selector else None
            svgs = soup.find_all("svg")
            selected = soup.select_one(selector) if selector else None
            standalone = (
                len(svgs) == 1
                and (not selector or selected is svgs[0])
                and not any(x.strip() for x in soup.find_all(string=True) if not x.find_parent("svg"))
                and all(node.name in {"html", "head", "body", "div", "section", "main"} and not node.attrs
                        for node in soup.find_all(True) if node is not svgs[0] and not node.find_parent("svg"))
            )
            if format in {"auto", "markdown"} and semantic is not None:
                if not semantic:
                    raise AssetError("HTML 无可读内容")
                return Result("md", semantic.encode(), "text")
            if format == "markdown":
                raise AssetError("HTML 不能可靠转换为 Markdown")
            if format in {"auto", "svg"} and standalone:
                svg_data = str(svgs[0]).encode()
                try:
                    validate_svg(svg_data)
                    return Result("svg", svg_data)
                except AssetError:
                    if format == "svg":
                        raise
            if format == "svg":
                raise AssetError("任意 HTML 无法无损矢量化")
            result = Result("png", render_page(source, cfg, selector=selector))
        else:
            raise AssetError(f"不支持的源类型: {source_type}")
    if len(result.data) > cfg.max_bytes:
        raise AssetError("输出超过大小限制")
    if source_type not in {"jpg", "jpeg", "png"} and result.format in {"png", "jpg"}:
        validate_raster(result.data, cfg)
    return result

#!/usr/bin/env python3
"""
把 web/ 打包成可双击打开的单文件 HTML（断网也能演示）

两个产物：
    dist/智慧食堂总控大屏.html   ← web/index.html
    dist/营养模块.html           ← web/nutrition/index.html（03 营养独立站）

两个文件互相链接（总控 → 营养模块 → 总控），所以必须放在同一个目录里。

用法：
    python3 tools/build_single_file.py
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
DIST = ROOT / "dist"

LINK_RE = re.compile(r'<link rel="stylesheet" href="([^"]+)"\s*/?>')
SCRIPT_RE = re.compile(r'<script src="([^"]+)"></script>')

TOTAL_HTML = "智慧食堂总控大屏.html"
NUTRI_HTML = "营养模块.html"

# (入口文件, 产物名, 需要改写的链接)
TARGETS = [
    ("index.html", TOTAL_HTML, {"nutrition/index.html": NUTRI_HTML}),
    ("nutrition/index.html", NUTRI_HTML, {"../index.html": TOTAL_HTML}),
]


def inline(entry: str, href_fix: dict[str, str]) -> tuple[str, int, int]:
    src = WEB / entry
    base = src.parent
    html = src.read_text(encoding="utf-8")
    css_count = js_count = 0

    def inline_css(m: re.Match) -> str:
        nonlocal css_count
        css_count += 1
        return "<style>\n" + (base / m.group(1)).read_text(encoding="utf-8") + "\n</style>"

    def inline_js(m: re.Match) -> str:
        nonlocal js_count
        js_count += 1
        body = (base / m.group(1)).read_text(encoding="utf-8")
        body = body.replace("</script>", "<\\/script>")  # 防止提前闭合
        return "<script>\n" + body + "\n</script>"

    html = LINK_RE.sub(inline_css, html)
    html = SCRIPT_RE.sub(inline_js, html)
    for old, new in href_fix.items():
        html = html.replace('"' + old + '"', '"' + new + '"')
        # 带查询串/锚点的链接（如 nutrition/index.html?role=admin）也要改写
        html = html.replace('"' + old + '?', '"' + new + '?')
        html = html.replace('"' + old + '#', '"' + new + '#')
    # 只改第一个 <title>（head 里的那个）；内联进来的 JS 字符串里也可能出现 <title>
    html = html.replace(
        "<title>",
        "<!-- 单文件构建产物：由 tools/build_single_file.py 生成，请勿手改 -->\n  <title>",
        1,
    )
    return html, css_count, js_count


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    for entry, out_name, fix in TARGETS:
        html, css_count, js_count = inline(entry, fix)
        out = DIST / out_name
        out.write_text(html, encoding="utf-8")
        print(f"打包完成：{out.relative_to(ROOT)}")
        print(f"  内联 CSS {css_count} 个 / JS {js_count} 个 · {out.stat().st_size / 1024:.1f} KB")
    print("提示：两个文件需放在同一目录，互相跳转才有效")


if __name__ == "__main__":
    main()

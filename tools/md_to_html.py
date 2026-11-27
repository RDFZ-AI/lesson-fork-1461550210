# -*- coding: utf-8 -*-
"""把项目里用到的 Markdown 子集转成单文件网页（零 JS、零外链）。

支持的语法：# ~ ###### 标题、| 表格 |、- 无序列表、1. 有序列表、> 引用、
**加粗**、`行内代码`、--- 分隔线、普通段落。
用法：python3 tools/md_to_html.py 输入.md 输出.html "网页标题"
"""
import re
import sys
from pathlib import Path

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{
    --ink: #1d2b3a; --muted: #5a6b7d; --line: #dbe3ec;
    --brand: #17395c; --accent: #2b7a9e; --bg: #ffffff; --soft: #f6f9fc;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; background: #eef2f7; color: var(--ink);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
                 "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 15.5px; line-height: 1.85;
    -webkit-font-smoothing: antialiased;
  }}
  .page {{
    max-width: 900px; margin: 0 auto; background: var(--bg);
    padding: 56px 64px 72px; box-shadow: 0 2px 24px rgba(16, 40, 66, .10);
  }}
  h1 {{
    font-size: 30px; line-height: 1.35; margin: 0 0 10px; color: var(--brand);
    letter-spacing: .5px;
  }}
  h1 + p {{ color: var(--muted); font-size: 14px; margin: 4px 0 0; }}
  h1 + p + p {{ color: var(--muted); font-size: 14px; margin: 2px 0 0; }}
  h2 {{
    font-size: 20px; color: var(--brand); margin: 40px 0 14px;
    padding-left: 12px; border-left: 4px solid var(--accent);
    border-bottom: 1px solid var(--line); padding-bottom: 8px;
  }}
  h3 {{ font-size: 16.5px; color: var(--accent); margin: 26px 0 10px; }}
  p {{ margin: 12px 0; text-align: justify; }}
  strong {{ color: var(--brand); }}
  code {{
    background: var(--soft); border: 1px solid var(--line); border-radius: 4px;
    padding: 1px 5px; font-size: 13.5px;
    font-family: "SFMono-Regular", Menlo, Consolas, monospace;
  }}
  ul, ol {{ margin: 10px 0 10px 0; padding-left: 26px; }}
  li {{ margin: 6px 0; }}
  blockquote {{
    margin: 16px 0; padding: 12px 18px; background: var(--soft);
    border-left: 3px solid var(--accent); color: #2f4358; border-radius: 0 6px 6px 0;
  }}
  blockquote p {{ margin: 0; }}
  hr {{ border: none; border-top: 2px solid var(--brand); margin: 34px 0; }}
  ul.tasks {{ list-style: none; padding-left: 0; margin: 2px 0; }}
  ul.tasks li {{ position: relative; padding-left: 26px; margin: 5px 0; line-height: 1.75; }}
  ul.tasks li::before {{
    content: "☐"; position: absolute; left: 2px; top: 0;
    color: var(--brand); font-size: 15px;
  }}
  ul.tasks li.done {{ color: #6b7a8c; }}
  ul.tasks li.done::before {{ content: "☑"; color: #2e7d5b; }}

  .code-block {{
    background: var(--soft); border: 1px solid var(--line); border-radius: 8px;
    padding: 14px 18px; margin: 14px 0; overflow-x: auto;
    font-size: 13.5px; line-height: 1.75; color: #24405c;
  }}
  .code-block code {{
    background: none; border: none; padding: 0;
    font-family: "SFMono-Regular", Menlo, Consolas, monospace;
  }}
  table {{
    width: 100%; border-collapse: collapse; margin: 16px 0 20px; font-size: 14.5px;
  }}
  th {{
    background: var(--brand); color: #fff; text-align: left; font-weight: 600;
    padding: 9px 12px; border: 1px solid var(--brand); white-space: nowrap;
  }}
  td {{ padding: 9px 12px; border: 1px solid var(--line); vertical-align: top; }}
  tbody tr:nth-child(even) {{ background: var(--soft); }}
  td:first-child {{ font-weight: 600; color: var(--brand); }}
  th:last-child, td:last-child {{ min-width: 76px; }}
  @media print {{
    body {{ background: #fff; font-size: 11.5pt; }}
    .page {{ box-shadow: none; padding: 0; max-width: none; }}
    h2 {{ page-break-after: avoid; }}
    table, tr {{ page-break-inside: avoid; }}
  }}
  @media (max-width: 720px) {{
    .page {{ padding: 28px 20px 40px; }}
    h1 {{ font-size: 24px; }}
  }}
</style>
</head>
<body>
<div class="page">
{body}
</div>
</body>
</html>
"""


def inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    return text


def convert(md: str) -> str:
    lines = md.splitlines()
    out, i = [], 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped == "---":
            out.append("<hr>")
            i += 1
            continue

        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            out.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
            continue

        # 表格：表头行 + 分隔行
        if stripped.startswith("|") and i + 1 < n and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1].strip()):
            header = [c.strip() for c in stripped.strip("|").split("|")]
            rows = []
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<table><thead><tr>")
            out.extend(f"<th>{inline(c)}</th>" for c in header)
            out.append("</tr></thead><tbody>")
            for row in rows:
                out.append("<tr>")
                out.extend(f"<td>{inline(c)}</td>" for c in row)
                out.append("</tr>")
            out.append("</tbody></table>")
            continue

        if stripped.startswith("```"):
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            code = "\n".join(buf)
            out.append('<pre class="code-block"><code>' +
                       code.replace("&", "&amp;").replace("<", "&lt;") + "</code></pre>")
            continue

        if stripped.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote><p>" + inline("<br>".join(buf)) + "</p></blockquote>")
            continue

        m_task = re.match(r"^[-*]\s+\[([ xX])\]\s+(.*)$", stripped)
        if m_task:
            out.append('<ul class="tasks">')
            while i < n:
                m = re.match(r"^[-*]\s+\[([ xX])\]\s+(.*)$", lines[i].strip())
                if not m:
                    break
                done = m.group(1).lower() == "x"
                out.append('<li class="%s">%s</li>' % ("done" if done else "", inline(m.group(2))))
                i += 1
            out.append("</ul>")
            continue

        if re.match(r"^[-*]\s+", stripped):
            out.append("<ul>")
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                out.append("<li>" + inline(re.sub(r"^[-*]\s+", "", lines[i].strip())) + "</li>")
                i += 1
            out.append("</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            out.append("<ol>")
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                out.append("<li>" + inline(re.sub(r"^\d+\.\s+", "", lines[i].strip())) + "</li>")
                i += 1
            out.append("</ol>")
            continue

        # 段落：连续的普通行合并
        buf = []
        while i < n and lines[i].strip() and not re.match(
            r"^(#{1,6}\s|\||>|[-*]\s|\d+\.\s|---)", lines[i].strip()
        ):
            buf.append(lines[i].strip())
            i += 1
        # 行尾两个空格 = 换行
        html = "<br>".join(inline(x) for x in buf)
        out.append(f"<p>{html}</p>")

    return "\n".join(out)


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("用法：python3 tools/md_to_html.py 输入.md 输出.html [标题]")
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    title = sys.argv[3] if len(sys.argv) > 3 else src.stem
    body = convert(src.read_text(encoding="utf-8"))
    dst.write_text(TEMPLATE.format(title=title, body=body), encoding="utf-8")
    print(f"已生成：{dst}（{dst.stat().st_size / 1024:.1f} KB）")


if __name__ == "__main__":
    main()

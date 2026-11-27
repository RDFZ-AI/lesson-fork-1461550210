#!/usr/bin/env python3
"""把 web/data/*.json 重新内联成 web/assets/js/data.js。

用途：你手动改了 web/data/ 里的 JSON（比如营养模块的数据）之后，
用这个脚本同步一次，单文件版 dist 才会拿到新数据。

用法：
    python3 tools/sync_data_js.py
    python3 tools/build_single_file.py      # 再重新打包一次
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "web" / "data"
OUT = ROOT / "web" / "assets" / "js" / "data.js"

FILES = ["manifest", "overview", "floors", "nutrition", "recommend", "forecast", "extensions", "coldchain"]

HEADER = """/* 自动生成，请勿手改：由 tools/sync_data_js.py 从 data/*.json 内联而来。
   作用：让 index.html 直接用 file:// 双击打开时也能拿到数据（fetch 在 file:// 下会被浏览器拦截）。*/
"""


def main() -> None:
    payload: dict[str, object] = {}
    for name in FILES:
        path = DATA_DIR / f"{name}.json"
        if not path.exists():
            raise SystemExit(f"缺少数据文件：{path}")
        payload[name] = json.loads(path.read_text(encoding="utf-8"))

    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT.write_text(HEADER + "window.__PLATFORM_DATA__ = " + body + ";\n", encoding="utf-8")
    size = OUT.stat().st_size / 1024
    print(f"已同步 {len(payload)} 个 JSON → {OUT.relative_to(ROOT)}（{size:.1f} KB）")
    print("下一步：python3 tools/build_single_file.py")


if __name__ == "__main__":
    main()

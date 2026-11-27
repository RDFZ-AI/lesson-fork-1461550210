#!/usr/bin/env python3
"""
把营养模块用到的 JSON 打包成 web/nutrition/data.js（一个 window.__NUTRI__ 常量）

为什么内联而不是 fetch：演示要能双击打开 html，file:// 下 fetch 会被浏览器拦

用法：
    python3 tools/sync_nutrition_site.py
产物：
    web/nutrition/data.js
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "nutrition" / "data.js"

FILES = ["nutrition", "recommend"]


def read_json(name: str):
    return json.loads((WEB / "data" / f"{name}.json").read_text(encoding="utf-8"))


def read_dishes() -> list[dict]:
    """菜品营养库：只带页面要显示的列，砍掉一半体积"""
    p = ROOT / "data" / "dishes.csv"
    keep = {
        "dish": "d", "category": "c", "portion_g": "g",
        "kcal_portion": "k", "protein_g_portion": "p", "fat_g_portion": "f",
        "carb_g_portion": "ch", "fiber_g_portion": "fb",
        "appear_count": "n", "window_count": "w", "source": "s",
    }
    out = []
    with p.open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            item = {}
            for src, dst in keep.items():
                v = row.get(src, "")
                if src in ("dish", "category", "source"):
                    item[dst] = v
                else:
                    try:
                        item[dst] = round(float(v), 1)
                    except (TypeError, ValueError):
                        item[dst] = 0
            out.append(item)
    return out


def main() -> None:
    payload = {name: read_json(name) for name in FILES}
    payload["dishes"] = read_dishes()
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "/* 由 tools/sync_nutrition_site.py 生成，请勿手改 */\n"
        "window.__NUTRI__ = " + body + ";\n",
        encoding="utf-8",
    )
    kb = OUT.stat().st_size / 1024
    print(f"已生成 {OUT.relative_to(ROOT)}（{kb:.1f} KB："
          f"营养 {len(payload['nutrition']['students'])} 人 / "
          f"推荐 {len(payload['recommend']['students'])} 条 / "
          
          f"菜品 {len(payload['dishes'])} 道）")
    print("下一步：python3 tools/build_single_file.py")


if __name__ == "__main__":
    main()

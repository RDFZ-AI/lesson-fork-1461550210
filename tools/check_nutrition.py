#!/usr/bin/env python3
"""C12 · 营养模块数据自检（三项）

用法：
    python3 tools/check_nutrition.py          # 跑三项检查
    python3 tools/check_nutrition.py -v       # 额外打印每条通过项

三项检查：
    ① 结构自检：nutrition.json / recommend.json 的字段是否齐全、形状是否对
    ② 数值自检：从流水重新聚合 → 重算分数，与 nutrition.json 里的数字对比
    ③ 联动自检：推荐的目标窗口/菜品/等待时间，能否在窗口主数据、菜单、预测里对上

任何一项失败时返回码为 1，方便接 CI。
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import nutri_data as ND
import nutri_rules as NR

ROOT = Path(__file__).resolve().parent.parent
NUTRITION = ROOT / "web" / "data" / "nutrition.json"
RECOMMEND = ROOT / "web" / "data" / "recommend.json"
FORECAST = ROOT / "web" / "data" / "forecast.json"
MASTER = ROOT / "data" / "window_master.csv"
MENU = ROOT / "菜谱" / "extracted" / "menu_20261123-20261127.json"

DAYS = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]
WEEKDAY = {"2026-11-23": "星期一", "2026-11-24": "星期二", "2026-11-25": "星期三",
           "2026-11-26": "星期四", "2026-11-27": "星期五"}
ENERGY_TOL = 2.0      # 千卡，允许的舍入误差
SCORE_TOL = 0.6       # 分
WAIT_TOL = 0.15       # 分钟

verbose = "-v" in sys.argv
fails: list[str] = []
checks = 0


def ok(msg: str) -> None:
    global checks
    checks += 1
    if verbose:
        print("  ok   " + msg)


def bad(msg: str) -> None:
    global checks
    checks += 1
    fails.append(msg)
    print("  FAIL " + msg)


def load(path: Path):
    if not path.exists():
        bad(f"缺少文件：{path.relative_to(ROOT)}")
        return None
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
def check_structure(nut, rec) -> None:
    print("[1/3] 结构自检")
    students = (nut or {}).get("students") or []
    if not students:
        bad("nutrition.json 没有 students")
        return
    ok(f"nutrition.json 共 {len(students)} 名学生")

    if not (nut.get("meta") or {}).get("rules"):
        bad("nutrition.json 缺少 meta.rules（评分规则版本）")
    else:
        ok("meta.rules = " + nut["meta"]["rules"])

    for s in students:
        tag = f"{s.get('name')}({s.get('id')})"
        for key in ("label", "id", "name", "class_name", "week"):
            if not s.get(key):
                bad(f"{tag} 缺少字段 {key}")
        kpis = s.get("kpis") or []
        if len(kpis) != 4:
            bad(f"{tag} kpis 应为 4 个，实际 {len(kpis)}")
        for k in kpis:
            if not all(x in k for x in ("icon", "label", "value")):
                bad(f"{tag} kpis 元素缺 icon/label/value：{k}")
        radar = s.get("radar") or {}
        axes, actual = radar.get("axes") or [], radar.get("actual") or []
        if len(axes) != 6 or len(actual) != 6:
            bad(f"{tag} radar 应为 6 轴 6 值，实际 {len(axes)}/{len(actual)}")
        for v in actual:
            if not isinstance(v, (int, float)) or v < 0 or v > 120:
                bad(f"{tag} radar.actual 越界：{v}")
        if not (s.get("advice") or []):
            bad(f"{tag} 缺少 advice")
        tr = s.get("trend") or {}
        if len(tr.get("categories") or []) != len(tr.get("kcal") or []):
            bad(f"{tag} trend.categories 与 kcal 长度不一致")
        meals = s.get("meals") or []
        if meals:
            tot = sum(m.get("value", 0) for m in meals)
            if not (98 <= tot <= 102):
                bad(f"{tag} meals 占比合计 {tot:.1f}，应约等于 100")
        if not s.get("score") or s.get("grade_letter") not in ("A", "B", "C", "D"):
            bad(f"{tag} score/grade_letter 异常")
        ok(f"{tag} 结构完整")

    recs = (rec or {}).get("students") or []
    if not recs:
        bad("recommend.json 没有 students")
        return
    ok(f"recommend.json 共 {len(recs)} 条推荐")
    nut_ids = {s["id"] for s in students}
    for r in recs:
        who = (r.get("student") or {}).get("name", "?")
        if (r.get("student") or {}).get("id") not in nut_ids:
            bad(f"推荐里的学生 {who} 不在 nutrition.json 中")
        gap, tgt = r.get("gap") or {}, r.get("target") or {}
        for k in ("dim", "amount", "unit"):
            if k not in gap:
                bad(f"{who} gap 缺字段 {k}")
        for k in ("window_id", "window_name", "dish"):
            if not tgt.get(k):
                bad(f"{who} target 缺字段 {k}")
        if not isinstance(r.get("wait_min"), (int, float)):
            bad(f"{who} wait_min 不是数字")
        reason = r.get("reason") or []
        if len(reason) < 3:
            bad(f"{who} reason 只有 {len(reason)} 条，至少需要 3 条")
        for t in reason:
            if not str(t).strip():
                bad(f"{who} reason 里有空串")
        ok(f"{who} 推荐结构完整（reason {len(reason)} 条）")


# --------------------------------------------------------------------------
def check_numbers(nut) -> None:
    print("[2/3] 数值自检（从流水重算）")
    if not nut:
        return
    agg = ND.aggregate()
    daily, roster, missing = agg["daily"], agg["roster"], agg["missing"]
    if missing:
        bad("有菜品在 dishes.csv 里查不到：" + "、".join(list(missing)[:5]))
    else:
        ok("所有流水菜品都能在 dishes.csv 里查到")

    by_id = {s["id"]: s for s in nut["students"]}
    for stu in roster:
        sid = stu["student_id"]
        if sid not in by_id:
            bad(f"{stu['student_id']} 有流水但没有营养记录")
            continue
        s = by_id[sid]
        dri = NR.dri_for(stu["sex"], int(stu["age"]))
        per_day = []
        for d in DAYS:
            v = daily.get((sid, d))
            if not v or v["kcal"] <= 0:
                continue
            per_day.append(v)
        if not per_day:
            bad(f"{s['name']} 没有任何有效就餐日")
            continue
        n = len(per_day)
        avg = {k: sum(p[k] for p in per_day) / n
               for k in ("kcal", "protein", "fat", "carb", "fiber", "va", "vc", "ca", "fe", "zn")}
        got = s.get("intake_avg") or {}
        if abs(got.get("kcal", 0) - avg["kcal"]) > ENERGY_TOL:
            bad(f"{s['name']} 日均热量不一致：文件 {got.get('kcal')} / 重算 {avg['kcal']:.1f}")
        if abs(got.get("protein", 0) - avg["protein"]) > 0.2:
            bad(f"{s['name']} 日均蛋白不一致：文件 {got.get('protein')} / 重算 {avg['protein']:.1f}")
        if s.get("days_with_data") != n:
            bad(f"{s['name']} days_with_data={s.get('days_with_data')}，重算为 {n}")

        # 文件里的 score 是「每日得分取均值」，雷达是「日均摄入再评分」，两者口径不同但都必须可复现
        daily_scores = [NR.evaluate(v, dri)["total"] for v in per_day]
        avg_score = sum(daily_scores) / len(daily_scores)
        if abs(avg_score - s.get("score", 0)) > SCORE_TOL:
            bad(f"{s['name']} 综合分不一致：文件 {s.get('score')} / 重算 {avg_score:.2f}")
        e = NR.evaluate(avg, dri)
        ra = [round(e["scores"][k], 1) for k in ("energy", "protein", "fat", "carb", "fiber", "vm")]
        old = (s.get("radar") or {}).get("actual") or []
        for a, b in zip(ra, old):
            if abs(a - b) > SCORE_TOL:
                bad(f"{s['name']} 雷达值不一致：重算 {a} / 文件 {b}")
                break
        ok(f"{s['name']} 分数与雷达可复现（{n} 天，{e['total']:.1f} 分）")


# --------------------------------------------------------------------------
def check_linkage(rec) -> None:
    print("[3/3] 联动自检（窗口 / 菜单 / 预测）")
    if not rec:
        return
    master = {}
    with open(MASTER, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            master[row["window_id"]] = row
    fc = json.loads(FORECAST.read_text(encoding="utf-8"))
    fc_by_id = {w["id"]: w for w in fc["windows"]}
    menu = json.loads(MENU.read_text(encoding="utf-8"))
    day = rec["day"]
    wd = WEEKDAY[day]
    on_menu: dict[str, set] = {}
    for meal in menu["meals"]:
        for w in meal["windows"]:
            key = f"{meal['floor']}|{meal['meal']}|{w['window']}"
            on_menu.setdefault(key, set()).update((w.get("dishes_by_day") or {}).get(wd, []))

    for r in rec["students"]:
        who = r["student"]["name"]
        wid = r["target"]["window_id"]
        row = master.get(wid)
        if not row:
            bad(f"{who} 的目标窗口 {wid} 不在 window_master.csv")
            continue
        if row["status"] != "营业":
            bad(f"{who} 被推荐到停用窗口 {wid}")
        if row["window_name"] != r["target"]["window_name"]:
            bad(f"{who} 窗口名不一致：{row['window_name']} vs {r['target']['window_name']}")
        if row["floor"] != r["target"].get("floor"):
            bad(f"{who} 楼层不一致：{row['floor']} vs {r['target'].get('floor')}")
        dishes = on_menu.get(f"{row['floor']}|{row['meal']}|{row['window_name']}")
        if dishes is None:
            bad(f"{who} 在菜单里找不到窗口 {row['floor']}·{row['meal']}·{row['window_name']}")
        elif r["target"]["dish"] not in dishes:
            bad(f"{who} 推荐的「{r['target']['dish']}」当天不在该窗口上架")
        w = fc_by_id.get(wid)
        if not w:
            bad(f"{who} 的窗口 {wid} 没有预测数据")
            continue
        pt = min(w["points"], key=lambda p: abs(int(p["ts"][11:13]) * 60 + int(p["ts"][14:16])
                                                - (int(rec["now"][:2]) * 60 + int(rec["now"][3:5]))))
        if abs(pt["wait_min"] - r["wait_min"]) > WAIT_TOL:
            bad(f"{who} 等待时间不一致：推荐 {r['wait_min']} / 预测 {pt['wait_min']}")
        ok(f"{who} → {row['floor']} {row['window_name']} {r['target']['dish']}（{r['wait_min']} 分钟）")


# --------------------------------------------------------------------------
def main() -> int:
    print("=" * 62)
    print("03_营养 · 数据自检（C12）")
    print("=" * 62)
    nut = load(NUTRITION)
    rec = load(RECOMMEND)
    check_structure(nut, rec)
    check_numbers(nut)
    check_linkage(rec)
    print("-" * 62)
    if fails:
        print(f"结果：{len(fails)} 项未通过 / 共 {checks} 项检查")
        for f in fails[:20]:
            print("  · " + f)
        return 1
    print(f"结果：全部通过（{checks} 项）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

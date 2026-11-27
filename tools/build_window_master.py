# -*- coding: utf-8 -*-
"""C04 · 菜品 → 窗口映射 + 窗口主数据表(window_master.csv)

产出：
  data/window_master.csv  56 营业窗口 + 3 停用窗口，作为 window_id 的唯一真源
  data/dish_window.csv    (菜, 窗口) 组合 619 条，主键唯一

window_id 规范：{楼层}-{餐次码}-{序号:02d}
  例：1F-L-01 = 一层午餐第 1 个营业窗口（炸食一号）
      2F-L-05 = 二层午餐第 5 个营业窗口（印刷标签 档口6）
      1F-D-03 = 一层晚餐第 3 个营业窗口
楼层：1F/2F/3F　餐次码：B 早餐 / L 午餐 / D 晚餐
序号按菜谱列从左到右连续编号（停用窗口不占号）。
"""
import csv, json, os, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MENU = os.path.join(ROOT, "菜谱/extracted/menu_20261123-20261127.json")
OUT_MASTER = os.path.join(ROOT, "data/window_master.csv")
OUT_MAP = os.path.join(ROOT, "data/dish_window.csv")

FLOOR_CODE = {"一层": "1F", "二层": "2F", "三层": "3F"}
MEAL_CODE = {"早餐": "B", "午餐": "L", "晚餐": "D"}
DAYS = ["星期一", "星期二", "星期三", "星期四", "星期五"]

menu = json.load(open(MENU, encoding="utf-8"))

master, pairs = [], []
for m in menu["meals"]:
    floor, meal = m["floor"], m["meal"]
    prefix = f"{FLOOR_CODE[floor]}-{MEAL_CODE[meal]}"
    for i, w in enumerate(m["windows"], start=1):
        wid = f"{prefix}-{i:02d}"
        dish_set = []
        for d in DAYS:
            for dish in w["dishes_by_day"].get(d, []):
                if dish not in dish_set:
                    dish_set.append(dish)
                pairs.append(dict(dish=dish, window_id=wid, meal=meal, floor=floor, day=d))
        master.append(dict(
            window_id=wid, window_no=i, floor=floor, meal=meal,
            window_name=w["window"], printed_label=w["printed_label"],
            status=w["status"], dish_count=len(dish_set),
            dish_records=sum(len(v) for v in w["dishes_by_day"].values()),
            legacy_id=w["window_id"], note="",
        ))
    for w in m.get("inactive_windows", []):
        master.append(dict(
            window_id="", window_no="", floor=floor, meal=meal,
            window_name=w["window"], printed_label=w["window"],
            status="停用", dish_count=0, dish_records=0,
            legacy_id=w["window_id"], note=w.get("note", ""),
        ))

# ---- (菜,窗口) 聚合（口味：出现天数、是否主窗口）
agg = collections.defaultdict(lambda: {"days": set(), "records": 0})
for p in pairs:
    k = (p["dish"], p["window_id"], p["meal"], p["floor"])
    agg[k]["days"].add(p["day"])
    agg[k]["records"] += 1
cnt = collections.Counter(p["window_id"] for p in pairs)

rows = []
for (dish, wid, meal, floor), v in agg.items():
    rows.append(dict(dish=dish, window_id=wid, meal=meal, floor=floor,
                     days_on_menu="|".join(d for d in DAYS if d in v["days"]),
                     day_count=len(v["days"]), is_primary=0))
primary = collections.defaultdict(list)
for r in rows:
    primary[r["dish"]].append(r)
for dish, lst in primary.items():
    lst.sort(key=lambda r: (-r["day_count"], r["window_id"]))
    lst[0]["is_primary"] = 1
rows.sort(key=lambda r: (r["window_id"], r["dish"]))

with open(OUT_MASTER, "w", encoding="utf-8-sig", newline="") as f:
    wr = csv.DictWriter(f, fieldnames=list(master[0].keys()))
    wr.writeheader(); wr.writerows(master)
with open(OUT_MAP, "w", encoding="utf-8-sig", newline="") as f:
    wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    wr.writeheader(); wr.writerows(rows)

live = [m for m in master if m["status"] == "营业"]
print(f"窗口主数据：{len(master)} 行（营业 {len(live)} / 停用 {len(master)-len(live)}）")
print(f"(菜,窗口) 映射：{len(rows)} 条，涉及菜名 {len(primary)}")
print("停用窗口：", [(m["floor"] + m["meal"], m["window_name"]) for m in master if m["status"] == "停用"])
# 校验
dup = len(rows) - len({(r['dish'], r['window_id']) for r in rows})
multi = [d for d, l in primary.items() if len(l) > 1]
print(f"主键重复：{dup}（应为 0）｜跨窗口菜名：{len(multi)}")
print("每窗口菜品数（营业）：")
for m in live:
    print(f"  {m['window_id']:<8}{m['window_name']:<8}去重 {m['dish_count']:>3} 条  记录 {m['dish_records']:>3}")

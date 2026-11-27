"""把现场公示屏（2026-11-27）的每 100g 碳/脂/蛋 合并进 data/dishes.csv。

- 输入：data/actual/nutrition_actual_raw.csv（116 条窗口×菜品记录）
- 只改 4 个宏量字段 + 折算能量 + source；维矿/纤维保持原有推算值（屏幕不提供）
- 按 dish 去重：用户修正 > 屏幕原值 > 合理值补填
- *_portion 列按 portion_g 重算
- 注意：tools/build_nutrition.py 会重写整张表，跑完它之后必须再跑本脚本
用法：python3 tools/merge_actual.py [--dry]
"""
import csv, sys, shutil
from pathlib import Path

RAW = Path("data/actual/nutrition_actual_raw.csv")
DIS = Path("data/dishes.csv")
DRY = "--dry" in sys.argv

ALIAS = {"番茄通心粉大": "番茄通心粉", "番茄通心粉小": "番茄通心粉",
         "奥尔良烤鸡饭": "奥尔良烤鸡", "东坡方肉饭": "东坡方肉",
         "肉末海带": "肉片炖海带", "咖喱炒饭": "咖哩炒饭"}
SKIP = {"宫保鸡丁2", "粉丝"}          # 菜谱里没有对应菜名，留待人工裁定
PRIO = {"用户修正": 0, "屏幕原值": 1, "合理值补填": 2}
SRC = {"用户修正": "现场公示屏2026-11-27·用户修正",
       "屏幕原值": "现场公示屏2026-11-27",
       "合理值补填": "现场公示屏2026-11-27·推定补填"}

pick = {}
for r in csv.DictReader(RAW.open(encoding="utf-8")):
    name = r["dish"]
    if name in SKIP:
        continue
    key = ALIAS.get(name, name)
    flag = r["flag"] or "屏幕原值"
    if key not in pick or PRIO[flag] < PRIO[pick[key]["flag"]]:
        pick[key] = {"flag": flag, "c": float(r["carb_g_100g"]),
                     "f": float(r["fat_g_100g"]), "p": float(r["protein_g_100g"])}

rows = list(csv.DictReader(DIS.open(encoding="utf-8-sig")))
fields = list(rows[0].keys())
done, missing = [], []
for row in rows:
    hit = pick.get(row["dish"])
    if not hit:
        continue
    c, f, p = hit["c"], hit["f"], hit["p"]
    kcal = round(4 * c + 9 * f + 4 * p, 1)
    portion = float(row["portion_g"])
    row["kcal_100g"] = kcal
    row["carb_g_100g"] = c
    row["fat_g_100g"] = f
    row["protein_g_100g"] = p
    row["kcal_portion"] = round(kcal * portion / 100, 1)
    row["carb_g_portion"] = round(c * portion / 100, 1)
    row["fat_g_portion"] = round(f * portion / 100, 1)
    row["protein_g_portion"] = round(p * portion / 100, 1)
    row["source"] = SRC[hit["flag"]]
    done.append(row["dish"])
missing = [k for k in pick if k not in {r["dish"] for r in rows}]

print(f"命中并更新 {len(done)} 道；屏幕有但菜谱无此菜名 {len(missing)} 道：{missing}")
print(f"跳过（菜谱无对应）{sorted(SKIP)}")
if not DRY:
    shutil.copy(DIS, "/tmp/dishes_before_merge.csv")
    with DIS.open("w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader(); w.writerows(rows)
    print("已写入", DIS)
else:
    print("(dry run，未写盘)")

# -*- coding: utf-8 -*-
"""C05 · 生成 web/data/nutrition.json（严格契约：students[].kpis / radar / advice 等）

输入：web/data/traffic_demo.csv（C06 前置）、data/dishes.csv（C02）、
      data/student_roster.csv、data/advice.json（C11，缺失则用内置兜底话术）
规则：tools/nutri_rules.py（= docs/营养评分规则.md 的唯一实现）

规模：--students 只影响模拟流水；本脚本按 roster 里的实际人数生成，
      900 人时约 900×10 条日记录，JSON 约 6 MB —— 网页端按需分页渲染。
"""
import csv, json, os, sys, collections
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nutri_rules as NR
import nutri_data as ND

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = lambda *p: os.path.join(ROOT, *p)

ADVICE_LIB = J("data/advice.json")
OUT = J("web/data/nutrition.json")

WEEK = "2026-W48"
DAY_LABEL = ["11/23", "11/24", "11/25", "11/26", "11/27"]
DAYS = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]
MICRO = [("va", "va_ug_100g"), ("vc", "vc_mg_100g"), ("ca", "calcium_mg_100g"),
         ("fe", "iron_mg_100g"), ("zn", "zinc_mg_100g")]

FALLBACK_TIP = {
    "蛋白质": "每餐加一个肉/蛋/豆制品窗口，蛋白缺口最快补上",
    "膳食纤维": "每天一份深色蔬菜 + 一份水果，别只吃精米白面",
    "维生素A": "选胡萝卜、菠菜、南瓜这类深色菜，一周三次",
    "维生素C": "加点青椒、菜花，或饭后一个水果",
    "钙": "每天一杯奶或一块豆制品，钙是最容易漏的一项",
    "铁": "红肉一周三次，配点维生素C 帮助吸收",
    "锌": "海产品、瘦肉、坚果轮着来",
    "能量": "三餐别跳过早餐，能量不足会拖垮下午的注意力",
    "脂肪": "少吃油炸和肥肉，把脂肪供能比压回 30% 以下",
    "碳水化合物": "主食控制在一拳大小，多用杂粮替换白米",
}


def load_dishes():
    out = {}
    with open(DISHES, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            pg = float(r["portion_g"])
            o = dict(kcal=float(r["kcal_portion"]), protein=float(r["protein_g_portion"]),
                     fat=float(r["fat_g_portion"]), carb=float(r["carb_g_portion"]),
                     fiber=float(r["fiber_g_portion"]))
            for k, col in MICRO:
                o[k] = float(r[col]) * pg / 100.0
            o["category"] = r["category"]
            out[r["dish"]] = o
    return out


def load_advice_lib():
    if not os.path.exists(ADVICE_LIB):
        return {}
    d = json.load(open(ADVICE_LIB, encoding="utf-8"))
    lib = {}
    for key, items in d.get("dimensions", {}).items():
        lib[key] = items
    return lib


def main():
    agg = ND.aggregate()
    dishes, roster = agg["dishes"], agg["roster"]
    daily, meal_energy = agg["daily"], agg["meal_energy"]
    txns, spend, missing = agg["txns"], agg["spend"], agg["missing"]
    adv_lib = load_advice_lib()

    students = []
    day_totals = []
    for stu in roster:
        sid = stu["student_id"]
        dri = NR.dri_for(stu["sex"], int(stu["age"]))
        per_day = []
        for d in DAYS:
            v = daily.get((sid, d))
            if not v or v["kcal"] <= 0:
                continue
            e = NR.evaluate(v, dri)
            per_day.append(dict(day=d, intake=dict(v), eval=e,
                                meals=meal_energy[(sid, d)]))
        if not per_day:
            continue
        n = len(per_day)
        avg = dict((k, sum(p["intake"][k] for p in per_day) / n)
                   for k in ("kcal", "protein", "fat", "carb", "fiber", "va", "vc", "ca", "fe", "zn"))
        week_eval = NR.evaluate(avg, dri)
        avg_score = sum(p["eval"]["total"] for p in per_day) / n
        letter, cn = NR._grade(avg_score)
        day_totals.append((sid, avg_score))

        # 缺口（按周日均算，和单日口径一致）
        gaps = NR.top_gaps(avg, dri, n=6)

        # 雷达：顺序见 nutri_rules.AXES
        scores = week_eval["scores"]
        radar_actual = [round(scores[k], 1) for k in ("energy", "protein", "fat", "carb", "fiber", "vm")]

        # 建议：取前两个「相对缺口」最大且有话术的维度
        advice = []
        for g in gaps:
            if len(advice) >= 2:
                break
            pool = adv_lib.get(g["key"], [])
            tip = None
            if pool:
                pick = pool[int(g["relative"] * 100) % len(pool)]
                tip = pick.get("tip") or pick.get("text")
            if not tip:
                tip = FALLBACK_TIP.get(g["dim"], "下一餐补一点这类食物")
            advice.append(dict(name=g["dim"], score=round(100 - g["relative"] * 100, 1), tip=tip))

        # trend：只保留有数据的日期
        cats, kcals, prot = [], [], []
        for p in per_day:
            cats.append("%d/%d" % (int(p["day"][5:7]), int(p["day"][8:10])))
            kcals.append(round(p["intake"]["kcal"]))
            prot.append(round(p["intake"]["protein"], 1))

        # meals：三餐能量占比
        total_meal = collections.Counter()
        for p in per_day:
            for m, e in p["meals"].items():
                total_meal[m] += e
        allme = sum(total_meal.values()) or 1
        meals = [dict(name=m, value=round(total_meal.get(m, 0) / allme * 100, 1),
                      tone=("accent" if m == "午餐" else "ok"))
                 for m in ("早餐", "午餐", "晚餐")]

        kpis = [
            dict(icon="nutrition", label="日均热量", value=str(round(avg["kcal"])), unit="kcal",
                 tone=_tone_energy(avg["kcal"] / dri["energy"]),
                 delta="推荐 %d kcal" % dri["energy"], source="点餐记录"),
            dict(icon="shield", label="蛋白质达标率",
                 value="%d%%" % round(min(avg["protein"] / dri["protein"], 1.5) * 100), unit="",
                 tone=("ok" if avg["protein"] >= dri["protein"] * 0.9 else "warn"),
                 delta="目标 %d g/日" % dri["protein"], source="点餐记录"),
            dict(icon="wallet", label="本周餐费", value="¥%.0f" % spend[sid], unit="",
                 tone="ok", delta="共 %d 笔" % len(txns[sid]), source="一卡通"),
            dict(icon="target", label="综合营养得分", value=str(round(avg_score)), unit="分",
                 tone=("ok" if avg_score >= 70 else "warn" if avg_score >= 60 else "bad"),
                 delta="%s·%s" % (letter, cn), source="六维加权"),
        ]

        students.append(dict(
            label=stu["class_name"] + " · " + stu["name"], id=stu["student_id"], name=stu["name"],
            class_name=stu["class_name"], card_no=stu["card_no"], week=WEEK,
            grade=stu["grade"], sex=stu["sex"],
            score=round(avg_score, 1), grade_letter=letter,
            kpis=kpis,
            radar=dict(axes=NR.AXES, actual=radar_actual, standard=[100] * 6),
            advice=advice,
            trend=dict(categories=cats, kcal=kcals, protein=prot),
            meals=meals,
            records=sorted(txns[sid], key=lambda x: x["time"])[-10:],
            pushes=_pushes(sid, avg_score, gaps),
            days_with_data=n,
            intake_avg=dict((k, round(v, 1)) for k, v in avg.items()),
            gaps=[dict(dim=g["dim"], amount=g["amount"], unit=g["unit"], relative=g["relative"])
                  for g in gaps[:3]],
        ))

    students.sort(key=lambda s: -s["score"])
    for i, s in enumerate(students, 1):
        s["rank"] = i

    out = dict(
        hero=None,
        meta=dict(week=WEEK, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
                  students=len(students), rules="docs/营养评分规则.md v1.0",
                  meal_ratio=NR.MEAL_RATIO, source="traffic_demo.csv + dishes.csv",
                  missing_dishes=dict(missing)),
        students=students,
    )
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    sc = [s["score"] for s in students]
    dist = collections.Counter(s["grade_letter"] for s in students)
    print("生成 %d 名学生 → %s" % (len(students), OUT))
    print("分数：最高 %.1f（%s）最低 %.1f（%s）均值 %.1f"
          % (max(sc), students[0]["name"], min(sc), students[-1]["name"], sum(sc) / len(sc)))
    print("等级分布：", dict(dist))
    if missing:
        print("⚠ 缺营养值的菜：", dict(missing))
    print("体积：%.1f KB" % (os.path.getsize(OUT) / 1024.0))
    for s in students[:3] + students[-2:]:
        print("  %-4s %5.1f %s 缺口 %s" % (s["name"], s["score"], s["grade_letter"],
                                          ", ".join("%s%+.1f%s" % (g["dim"], g["amount"], g["unit"])
                                                    for g in s["gaps"])))


def _tone_energy(r):
    if 0.9 <= r <= 1.1:
        return "ok"
    return "warn" if 0.75 <= r <= 1.3 else "bad"


def _pushes(sid, score, gaps):
    if score >= 70 and not gaps:
        return []
    top = gaps[0]["dim"] if gaps else "营养"
    return [dict(day="11/27", channel="家长微信·周报", status="待推送"),
            dict(day="11/27", channel="企业微信·学生端", status="已读")][:2 if score < 60 else 1]


if __name__ == "__main__":
    main()

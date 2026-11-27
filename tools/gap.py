# -*- coding: utf-8 -*-
"""C06 · 营养缺口检测（gap.py）

口径见 docs/营养评分规则.md 第 5 节：
- 补足型维度：gap = 目标 − 实际，只取正值（不足），负数表示超标
- 能量：双向，正为不足、负为过量
- 脂肪/碳水：按供能比偏离区间中值算
排序：按 relative（缺口的相对量）降序 —— 这样「钙差 400mg」和「蛋白差 22g」
能放在同一把尺子上比，不会永远由克数大的维度霸榜。

用法：
  python tools/gap.py                  # 全班缺口概览
  python tools/gap.py --student 孙浩然  # 单个学生逐日 + 逐维明细
  python tools/gap.py --write          # 写 web/data/gap_demo.json（供 C08 用）
"""
import argparse, json, os, sys, collections
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nutri_rules as NR
import nutri_data as ND

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "web/data/gap_demo.json")
WEEK = "2026-W48"

# 缺口 → 可执行的「食物方向」（C07 推荐规则会用到）
FOOD_HINT = {
    "protein": "肉/蛋/豆制品",
    "fiber": "深色蔬菜/杂粮/水果",
    "va": "胡萝卜/菠菜/南瓜/动物肝脏",
    "vc": "青椒/菜花/柑橘/番茄",
    "ca": "奶类/豆制品/芝麻/深绿蔬菜",
    "fe": "红肉/动物血/木耳",
    "zn": "海产/瘦肉/坚果",
    "energy": "主食/加餐",
    "fat": "减少油炸/肥肉",
    "carb": "调整主食比例",
}


def daily_evals(agg, sid, dri):
    """该生每一天的摄入、评分与缺口（缺勤日自动跳过）"""
    out = []
    for d in ND.DAYS:
        v = agg["daily"].get((sid, d))
        if not v or v["kcal"] <= 0:
            continue
        e = NR.evaluate(v, dri)
        out.append(dict(day=ND.DAYNAME[d], date=d, intake=dict(v),
                        score=round(e["total"], 1), grade=e["grade"][0],
                        share=dict((k, round(x, 1)) for k, x in e["share"].items()),
                        gaps=NR.gaps(v, dri)))
    return out


def build(agg):
    roster = agg["roster"]
    students = []
    for stu in roster:
        sid = stu["student_id"]
        dri = NR.dri_for(stu["sex"], int(stu["age"]))
        days = daily_evals(agg, sid, dri)
        if not days:
            continue
        n = len(days)
        avg = dict((k, sum(d["intake"][k] for d in days) / n) for k in ND.NUT_KEYS)
        gaps = NR.gaps(avg, dri)
        top = [g for g in gaps if not g["over"]][:3]
        students.append(dict(
            student=dict(id=sid, name=stu["name"], class_name=stu["class_name"],
                         card_no=stu["card_no"], sex=stu["sex"], age=int(stu["age"]),
                         archetype=stu["archetype"], dri_basis="14-17%s" % stu["sex"]),
            week=dict(days_with_data=n, score=round(sum(d["score"] for d in days) / n, 1),
                      grade=NR._grade(sum(d["score"] for d in days) / n),
                      avg_intake=dict((k, round(v, 1)) for k, v in avg.items())),
            gaps=[dict(dim=g["dim"], key=g["key"], amount=g["amount"], unit=g["unit"],
                       relative=g["relative"], over=g["over"],
                       hint=FOOD_HINT.get(g["key"], "")) for g in gaps],
            top_gaps=[dict(dim=g["dim"], key=g["key"], amount=g["amount"], unit=g["unit"],
                           relative=g["relative"]) for g in top],
            focus=dict(dim=top[0]["dim"], key=top[0]["key"], amount=top[0]["amount"],
                       unit=top[0]["unit"], relative=top[0]["relative"],
                       hint=FOOD_HINT.get(top[0]["key"], "")) if top else None,
            daily=[dict(day=d["day"], date=d["date"], score=d["score"], grade=d["grade"],
                        kcal=round(d["intake"]["kcal"]),
                        protein=round(d["intake"]["protein"], 1),
                        fiber=round(d["intake"]["fiber"], 1),
                        share=d["share"],
                        gaps=[dict(dim=g["dim"], amount=g["amount"]) for g in d["gaps"][:3]])
                   for d in days],
        ))
    students.sort(key=lambda s: s["week"]["score"])
    return students


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--student", default=None, help="姓名或 student_id")
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    agg = ND.aggregate()
    students = build(agg)

    if args.write:
        json.dump(dict(meta=dict(week=WEEK, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
                                 rules="docs/营养评分规则.md v1.0",
                                 students=len(students), source="traffic_demo.csv"),
                       students=students),
                  open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("已写 %s（%d 人，%.1f KB）" % (OUT, len(students), os.path.getsize(OUT) / 1024.0))

    if args.student:
        hit = [s for s in students
               if args.student in (s["student"]["name"], s["student"]["id"], s["student"]["card_no"])]
        if not hit:
            print("没找到 %s（可选：%s）" % (args.student, "、".join(s["student"]["name"] for s in students)))
            return
        s = hit[0]
        stu, wk = s["student"], s["week"]
        print("=" * 74)
        print("%s｜%s｜%s｜DRI %s  周均 %.1f 分（%s%s）"
              % (stu["name"], stu["class_name"], stu["sex"], stu["dri_basis"],
                 wk["score"], wk["grade"][0], wk["grade"][1]))
        print("出勤 %d/5 天" % wk["days_with_data"])
        print("-" * 74)
        print("%-10s%-12s%-12s%-14s" % ("维度", "日均摄入", "日目标", "缺口"))
        dri = NR.DRI[stu["dri_basis"]]
        a = wk["avg_intake"]
        for g in s["gaps"]:
            key, kcal = g["key"], a["kcal"]
            if key == "energy":
                act, tgt, unit = "%.0f" % a["kcal"], "%d" % dri["energy"], "kcal"
            elif key == "fat":
                act = "%.1f" % (a["fat"] * 9 / kcal * 100)
                tgt, unit = "%d–%d" % dri["fat"], "%供能"
            elif key == "carb":
                act = "%.1f" % (a["carb"] * 4 / kcal * 100)
                tgt, unit = "%d–%d" % dri["carb"], "%供能"
            else:
                act, tgt, unit = "%.1f" % a[key], "%.1f" % dri[key], g["unit"]
            flag = "  ⚠超标" if g["over"] else ""
            print("%-10s%-12s%-12s%+.1f %s%s"
                  % (g["dim"], act, tgt, g["amount"], unit, flag))
        print("-" * 74)
        print("逐日：")
        for d in s["daily"]:
            print("  %s %s  %5.1f 分 %s  %4d kcal 蛋白 %4.1f g 纤维 %4.1f g  缺 %s"
                  % (d["day"], d["date"][5:], d["score"], d["grade"], d["kcal"],
                     d["protein"], d["fiber"],
                     "、".join("%s%+.0f" % (g["dim"], g["amount"]) for g in d["gaps"])))
        if s["focus"]:
            f = s["focus"]
            print("-" * 74)
            print("→ 首要缺口：%s 还缺 %s %s（相对缺口 %.0f%%），方向：%s"
                  % (f["dim"], f["amount"], f["unit"], f["relative"] * 100, f["hint"]))
        return

    print("%-5s%-8s%-10s%-6s%-7s%-7s %s" % ("姓名", "班级", "首要缺口", "相对", "日均热量", "周均分", "等级"))
    for s in students:
        f, wk = s["focus"], s["week"]
        print("%-5s%-8s%-10s%-6s%-7s%-7s %s"
              % (s["student"]["name"], s["student"]["class_name"],
                 f["dim"] if f else "-", "%.0f%%" % (f["relative"] * 100) if f else "-",
                 round(wk["avg_intake"]["kcal"]), wk["score"],
                 "%s·%s" % wk["grade"]))
    cnt = collections.Counter(s["focus"]["dim"] for s in students if s["focus"])
    print("-" * 74)
    print("首要缺口分布：", dict(cnt))
    print("提示：python tools/gap.py --student 孙浩然 --write")


if __name__ == "__main__":
    main()

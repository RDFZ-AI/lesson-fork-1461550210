# -*- coding: utf-8 -*-
"""C06 起所需的一卡通消费流水模拟（仓库里没有真实流水）。

产出：
  data/student_roster.csv   学生名册（sex/age/grade 决定 DRI 档）
  data/dish_price.csv       菜品价格（菜单 PDF 无价目表，按类别模拟）
  web/data/traffic_demo.csv 消费流水，字段对齐 D14 契约

设计要点：
- 完全确定性（固定 SEED），重跑结果一致，自检脚本才有可比性。
- 学生带「饮食人格」，人格决定就餐率 + 类别偏好，于是缺口自然分化：
  挑食少食→能量不足，素食控→蛋白/铁锌不足，碳水党→纤维/维生素不足，
  重口油炸→脂肪超标，健身增肌→能量过量+纤维不足，均衡型→基本达标。
- 规模参数化：--students 900 直接可跑，用于验证「能改到 900 人」。
"""
import argparse, csv, hashlib, json, os, random, zlib
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys_join = os.path.join

MENU = sys_join(ROOT, "菜谱/extracted/menu_20261123-20261127.json")
DISHES = sys_join(ROOT, "data/dishes.csv")
WINDOWS = sys_join(ROOT, "data/window_master.csv")
OUT_ROSTER = sys_join(ROOT, "data/student_roster.csv")
OUT_PRICE = sys_join(ROOT, "data/dish_price.csv")
OUT_TRAFFIC = sys_join(ROOT, "web/data/traffic_demo.csv")

SEED = 20261123
SALT = "smart-canteen-demo-2026"
WEEK = "2026-W48"
DAYS = [("2026-11-23", "星期一"), ("2026-11-24", "星期二"), ("2026-11-25", "星期三"),
        ("2026-11-26", "星期四"), ("2026-11-27", "星期五")]

# 就餐时间窗（分钟制）
MEAL_TIME = {"早餐": (7 * 60, 7 * 60 + 55), "午餐": (11 * 60 + 40, 12 * 60 + 40),
             "晚餐": (17 * 60 + 10, 18 * 60 + 20)}
FLOOR_MIX = {"早餐": {"一层": 1.0},
             "午餐": {"一层": 0.45, "二层": 0.35, "三层": 0.20},
             "晚餐": {"一层": 1.0}}

BASE_PRICE = {"主食": 4.0, "面点": 2.5, "炸烤": 6.0, "荤菜": 9.0, "素菜": 4.0,
              "蛋类": 2.0, "汤粥带馅": 5.0, "水果": 2.5, "饮品": 2.0}
PRICE_OV = {"米饭小": 1.0, "米饭大": 1.5, "小笼包": 6.0, "水饺": 8.0, "馄饨": 7.0}

# 饮食人格：就餐率 + 类别偏好 + 每餐取几个窗口
ARCH = {
    "均衡型": dict(rate={"早餐": .80, "午餐": .98, "晚餐": .82}, nwin={"早餐": (1, 2), "午餐": (2, 3), "晚餐": (2, 2)},
                cat={"主食": 1.0, "面点": 1.0, "炸烤": 0.8, "荤菜": 1.1, "素菜": 1.4,
                     "蛋类": 1.2, "汤粥带馅": 1.0, "水果": 1.5, "饮品": 1.2}),
    "健身增肌": dict(rate={"早餐": .88, "午餐": 1.0, "晚餐": .88}, nwin={"早餐": (1, 2), "午餐": (3, 3), "晚餐": (2, 3)},
                 cat={"主食": 1.2, "面点": 1.0, "炸烤": 1.2, "荤菜": 2.2, "素菜": 0.8,
                      "蛋类": 1.8, "汤粥带馅": 0.8, "水果": 0.6, "饮品": 1.6}),
    "素食控": dict(rate={"早餐": .75, "午餐": .97, "晚餐": .72}, nwin={"早餐": (1, 2), "午餐": (3, 3), "晚餐": (2, 3)},
                cat={"主食": 1.0, "面点": 1.2, "炸烤": 0.3, "荤菜": 0.15, "素菜": 2.2,
                     "蛋类": 1.0, "汤粥带馅": 1.2, "水果": 1.2, "饮品": 1.0}),
    "碳水党": dict(rate={"早餐": .70, "午餐": .97, "晚餐": .78}, nwin={"早餐": (1, 2), "午餐": (2, 3), "晚餐": (2, 3)},
                cat={"主食": 2.4, "面点": 1.6, "炸烤": 1.4, "荤菜": 0.7, "素菜": 0.7,
                     "蛋类": 0.8, "汤粥带馅": 0.8, "水果": 0.5, "饮品": 1.0}),
    "挑食少食": dict(rate={"早餐": .45, "午餐": .90, "晚餐": .50}, nwin={"早餐": (1, 1), "午餐": (1, 2), "晚餐": (1, 2)},
                 cat={"主食": 1.4, "面点": 1.4, "炸烤": 1.2, "荤菜": 0.6, "素菜": 0.6,
                      "蛋类": 0.6, "汤粥带馅": 0.6, "水果": 0.4, "饮品": 0.8}),
    "重口油炸": dict(rate={"早餐": .78, "午餐": .98, "晚餐": .80}, nwin={"早餐": (1, 2), "午餐": (2, 3), "晚餐": (2, 2)},
                 cat={"主食": 1.4, "面点": 0.8, "炸烤": 2.6, "荤菜": 1.6, "素菜": 0.5,
                      "蛋类": 0.8, "汤粥带馅": 0.5, "水果": 0.4, "饮品": 1.4}),
}
ARCH_ORDER = ["均衡型", "健身增肌", "素食控", "碳水党", "挑食少食", "重口油炸"]

NAMED = [
    ("王小明", "男", "高二(3)班", "S2023001"), ("李佳怡", "女", "高二(3)班", "S2023002"),
    ("陈子豪", "男", "高二(3)班", "S2023003"), ("赵雨欣", "女", "高一(1)班", "S2023004"),
    ("孙浩然", "男", "高一(1)班", "S2023005"), ("周思远", "男", "高一(2)班", "S2023006"),
    ("吴偲玥", "女", "高一(2)班", "S2023007"), ("郑一诺", "女", "高三(1)班", "S2023008"),
    ("冯启航", "男", "高三(1)班", "S2023009"), ("许安琪", "女", "高三(2)班", "S2023010"),
    ("林嘉树", "男", "高三(2)班", "S2023011"), ("何若溪", "女", "高二(1)班", "S2023012"),
]
CLASSES = ["高一(1)班", "高一(2)班", "高二(1)班", "高二(3)班", "高三(1)班", "高三(2)班"]


def card_hash(card_no):
    return hashlib.sha256((SALT + card_no).encode("utf-8")).hexdigest()[:16]


def price_of(dish, cat):
    if dish in PRICE_OV:
        return PRICE_OV[dish]
    base = BASE_PRICE.get(cat, 4.0)
    h = zlib.crc32(dish.encode("utf-8"))
    return round(base * (0.82 + (h % 7) * 0.06), 1)


def balanced_order(n):
    """把 n 个人尽量平均摊到 6 种人格。"""
    out = []
    for i in range(n):
        out.append(ARCH_ORDER[i % len(ARCH_ORDER)])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--students", type=int, default=12)
    ap.add_argument("--seed", type=int, default=SEED)
    args = ap.parse_args()
    rng = random.Random(args.seed)

    # ---------- 名册
    roster = []
    for i in range(args.students):
        if i < len(NAMED):
            name, sex, cls, card = NAMED[i]
        else:
            name, card = "学生%03d" % (i + 1), "S2023%03d" % (i + 1)
            sex = "男" if i % 2 == 0 else "女"
            cls = CLASSES[i % len(CLASSES)]
        arch = balanced_order(args.students)[i]
        roster.append(dict(student_id="S%03d" % (i + 1), name=name, sex=sex,
                           age=16 if "高" in cls else 16, grade=cls[:2],
                           class_name=cls, card_no=card, card_hash=card_hash(card),
                           archetype=arch))
    # 年龄：高一 15 / 高二 16 / 高三 17
    age_by_grade = {"高一": 15, "高二": 16, "高三": 17}
    for r in roster:
        r["age"] = age_by_grade.get(r["grade"], 16)

    with open(OUT_ROSTER, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(roster[0].keys()))
        wr.writeheader(); wr.writerows(roster)

    # ---------- 菜品营养 + 价格
    dishes = {}
    with open(DISHES, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            dishes[row["dish"]] = row
    prices = {d: price_of(d, r["category"]) for d, r in dishes.items()}
    with open(OUT_PRICE, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["dish", "category", "price"])
        for d, r in sorted(dishes.items()):
            wr.writerow([d, r["category"], prices[d]])

    # ---------- 窗口 → 每天的菜
    menu = json.load(open(MENU, encoding="utf-8"))
    win_by_floor = {}   # (meal, floor) -> [ {window_id, name, by_day:{day:[dish]}} ]
    for m in menu["meals"]:
        for w in m["windows"]:
            win_by_floor.setdefault((m["meal"], m["floor"]), []).append(
                dict(window_id=w["window_id"], name=w["window"], by_day=w["dishes_by_day"],
                     floor=m["floor"], meal=m["meal"]))

    def cat_of(dish):
        return dishes[dish]["category"] if dish in dishes else "其他"

    STAPLE_BOOST = 2.6   # 主食类别的全局加权：不加权的话碳水供能比只有 43%

    def aff(dish, catpref):
        cat = cat_of(dish)
        w = catpref.get(cat, 1.0)
        if cat == "主食":
            w *= STAPLE_BOOST
        return w

    # ---------- 生成流水
    rows = []
    for stu in roster:
        A = ARCH[stu["archetype"]]
        catpref = A["cat"]
        for date, dayname in DAYS:
            for meal in ("早餐", "午餐", "晚餐"):
                if rng.random() > A["rate"][meal]:
                    continue
                floors = FLOOR_MIX[meal]
                fkeys, fw = list(floors.keys()), list(floors.values())
                floor = rng.choices(fkeys, weights=fw, k=1)[0]
                pool = [w for w in win_by_floor.get((meal, floor), [])
                        if w["by_day"].get(dayname)]
                if not pool:
                    continue
                lo, hi = A["nwin"][meal]
                nwin = rng.randint(lo, hi)
                nwin = min(nwin, len(pool))
                # 窗口权重：该窗口当天菜品偏好均值
                ww = []
                for w in pool:
                    ds = w["by_day"][dayname]
                    ww.append(sum(aff(d, catpref) for d in ds) / max(len(ds), 1))
                picked = []
                idx_left = list(range(len(pool)))
                for _ in range(nwin):
                    tot = [ww[i] for i in idx_left]
                    k = rng.choices(idx_left, weights=tot, k=1)[0]
                    idx_left.remove(k)
                    picked.append(pool[k])

                order = []
                for w in picked:
                    ds = w["by_day"][dayname]
                    nd = 1 if rng.random() < 0.72 else 2
                    nd = min(nd, len(ds))
                    dd = list(ds)
                    dw = [aff(d, catpref) for d in dd]
                    for _ in range(nd):
                        k = rng.choices(range(len(dd)), weights=dw, k=1)[0]
                        order.append((w["window_id"], dd.pop(k)))
                        dw.pop(k)
                # 主食兜底：午餐 80% 概率配饭
                if meal in ("午餐", "晚餐") and rng.random() < 0.95:
                    if not any(cat_of(d) == "主食" for _, d in order):
                        rice = "米饭大" if rng.random() < 0.55 else "米饭小"
                        target = None
                        for w in win_by_floor.get((meal, floor), []):
                            if any(rice in d for d in w["by_day"].get(dayname, [])):
                                target = w["window_id"]
                                break
                        if target:
                            order.append((target, rice))

                # 同一窗口合并成一笔交易
                by_win = {}
                for wid, d in order:
                    by_win.setdefault(wid, []).append(d)
                lo_t, hi_t = MEAL_TIME[meal]
                stamps = sorted(rng.randint(lo_t, hi_t) for _ in by_win)
                for (wid, items), mm in zip(by_win.items(), stamps):
                    qty = {d: items.count(d) for d in items}
                    amount = round(sum(prices.get(d, 4.0) * q for d, q in qty.items()), 1)
                    ts = datetime.strptime(date, "%Y-%m-%d") + timedelta(minutes=mm)
                    rows.append(dict(
                        ts=ts.strftime("%Y-%m-%d %H:%M:%S"), card_hash=stu["card_hash"],
                        student_id=stu["student_id"], meal=meal, window_id=wid,
                        amount=amount,
                        items=";".join("%s|%d" % (d, q) for d, q in qty.items())))

    rows.sort(key=lambda r: (r["card_hash"], r["ts"]))
    with open(OUT_TRAFFIC, "w", encoding="utf-8-sig", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["ts", "card_hash", "student_id", "meal",
                                           "window_id", "amount", "items"])
        wr.writeheader(); wr.writerows(rows)

    tot = sum(r["amount"] for r in rows)
    print("学生 %d 人｜流水 %d 笔｜总额 ¥%.1f｜人均 %.1f 笔 / ¥%.1f"
          % (len(roster), len(rows), tot, len(rows) / float(len(roster)), tot / len(roster)))
    by_meal = {}
    for r in rows:
        by_meal[r["meal"]] = by_meal.get(r["meal"], 0) + 1
    print("按餐次：", by_meal)
    for d, _ in DAYS:
        n = len([r for r in rows if r["ts"].startswith(d)])
        print("  %s  %d 笔  ¥%.1f" % (d, n, sum(r["amount"] for r in rows if r["ts"].startswith(d))))
    print("人格分布：", {a: sum(1 for s in roster if s["archetype"] == a) for a in ARCH_ORDER})


if __name__ == "__main__":
    main()

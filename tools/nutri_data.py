# -*- coding: utf-8 -*-
"""营养模块公共数据层：名册 / 菜品营养 / 流水聚合。

C05(build_nutrition_json)、C06(gap)、C08(recommend)、C12(check) 共用，
谁都不许自己再写一遍 items 解析。
"""
import csv, os, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = lambda *p: os.path.join(ROOT, *p)

DISHES = J("data/dishes.csv")
ROSTER = J("data/student_roster.csv")
TRAFFIC = J("web/data/traffic_demo.csv")
MENU = J("菜谱/extracted/menu_20261123-20261127.json")

MICRO = [("va", "va_ug_100g"), ("vc", "vc_mg_100g"), ("ca", "calcium_mg_100g"),
         ("fe", "iron_mg_100g"), ("zn", "zinc_mg_100g")]
NUT_KEYS = ("kcal", "protein", "fat", "carb", "fiber", "va", "vc", "ca", "fe", "zn")

DAYS = ["2026-11-23", "2026-11-24", "2026-11-25", "2026-11-26", "2026-11-27"]
DAYNAME = dict(zip(DAYS, ["星期一", "星期二", "星期三", "星期四", "星期五"]))


def load_dishes():
    """dish -> 每份营养（微量为 per100 × portion_g/100 折算后的每份值）+ 类别"""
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
            o["portion_g"] = pg
            out[r["dish"]] = o
    return out


def load_roster():
    return list(csv.DictReader(open(ROSTER, encoding="utf-8-sig")))


def load_menu():
    import json
    return json.load(open(MENU, encoding="utf-8"))


def aggregate(dishes=None, roster=None):
    """返回 dict：
    daily[(sid, day)][nut] = 数值
    meal_energy[(sid, day)][meal] = kcal
    txns[sid] = [{time, meal, window_id, dish, kcal, amount, items}]
    spend[sid] = 元
    missing = Counter(缺营养值的菜)
    """
    dishes = dishes or load_dishes()
    roster = roster or load_roster()
    by_card = {r["card_hash"]: r for r in roster}

    daily = collections.defaultdict(lambda: collections.defaultdict(float))
    meal_energy = collections.defaultdict(lambda: collections.defaultdict(float))
    txns = collections.defaultdict(list)
    spend = collections.defaultdict(float)
    missing = collections.Counter()

    with open(TRAFFIC, encoding="utf-8-sig") as f:
        for t in csv.DictReader(f):
            stu = by_card.get(t["card_hash"])
            if not stu:
                missing["[未匹配卡号]"] += 1
                continue
            sid, day = stu["student_id"], t["ts"][:10]
            kcal_txn, names = 0.0, []
            for it in t["items"].split(";"):
                name, qty = it.rsplit("|", 1)
                q = int(qty)
                if name not in dishes:
                    missing[name] += q
                    continue
                n = dishes[name]
                for k in NUT_KEYS:
                    daily[(sid, day)][k] += n[k] * q
                meal_energy[(sid, day)][t["meal"]] += n["kcal"] * q
                kcal_txn += n["kcal"] * q
                names.append(name)
            spend[sid] += float(t["amount"])
            txns[sid].append(dict(
                time=t["ts"][5:10] + " " + t["ts"][11:16], meal=t["meal"],
                window_id=t["window_id"], dish="、".join(names),
                kcal=str(int(round(kcal_txn))), amount="¥%.1f" % float(t["amount"])))
    for sid in txns:
        txns[sid].sort(key=lambda x: x["time"])
    return dict(daily=daily, meal_energy=meal_energy, txns=txns,
                spend=spend, missing=missing, roster=roster, dishes=dishes)


def window_names():
    """window_id -> (显示名, 楼层, 餐次)"""
    out = {}
    with open(J("data/window_master.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["window_id"]:
                out[r["window_id"]] = (r["window_name"], r["floor"], r["meal"])
    return out

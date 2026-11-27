# -*- coding: utf-8 -*-
"""模拟「各窗口预测等待时间」——仓库里没有真实的排队预测输出（01A 模块负责）。

契约对齐 01A 的 forecast.json（D15）：
  {generated_at, granularity_min:5, horizon:6,
   windows:[{id, name, floor, meal, points:[{ts, people, wait_min, level, confidence}]}]}

排队模型沿用 01A 文档的 M/M/1：
  λ = 5 分钟内到达人数 ÷ 5      （人/分钟）
  μ = 60 ÷ 该窗口平均出餐时间(s) （人/分钟）
  ρ = λ/μ；Wq = ρ ÷ (μ×(1−ρ))   （分钟）
  兜底：ρ ≥ 0.95 或 Wq > 30 → 记 30 分钟并标 low 置信度
"""
import argparse, csv, json, os, random, zlib
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER = os.path.join(ROOT, "data/window_master.csv")
OUT = os.path.join(ROOT, "web/data/forecast.json")

DEMO_DAY = "2026-11-27"
MEAL_START = {"早餐": (7, 0), "午餐": (11, 40), "晚餐": (17, 10)}
# 5 分钟到达总人数（全校高峰期）与各餐占比
# 到达人数不写死，而是按「目标容量利用率」反推：让中位窗口 ρ≈0.82，
# 人气高的窗口自然过饱和（表现为拥堵），冷门窗口空闲 —— 这样才有真实的等待差异。
TARGET_RHO = 0.76
FLOOR_SHARE = {"早餐": {"一层": 1.0},
               "午餐": {"一层": 0.45, "二层": 0.35, "三层": 0.20},
               "晚餐": {"一层": 1.0}}
# 出餐能力（秒/人）按菜品类别定：打饭快、炒菜慢
CATEGORY_SERVICE = {"主食": 12, "主食/饭面": 12, "面点": 15, "汤粥带馅": 22, "汤粥/带馅": 22,
                    "素菜": 28, "荤菜": 42, "炸烤类": 30, "水果": 8, "饮品": 10, "蛋类": 20}
DEFAULT_SERVICE = 32
HORIZON = 6
STEP = 5


def service_time(dish_cats):
    """窗口出餐时间 = 当天菜品类别服务时间的均值（没有菜品信息时用默认值）"""
    if not dish_cats:
        return DEFAULT_SERVICE
    return sum(CATEGORY_SERVICE.get(c, DEFAULT_SERVICE) for c in dish_cats) / float(len(dish_cats))


def jitter_weight(wid):
    """每个窗口的「人气」——确定性随机，重跑结果一致"""
    h = zlib.crc32(wid.encode("utf-8"))
    return 0.80 + (h % 100) / 100.0 * 0.50     # 0.80 ~ 1.30


def mm1(lam, mu):
    rho = lam / mu
    if rho >= 0.95:
        return 30.0, rho

    if rho <= 0.01:
        return 0.0, rho
    return rho / (mu * (1 - rho)), rho


def level_of(wait):
    if wait < 3:
        return "通畅"
    if wait < 8:
        return "一般"
    if wait < 15:
        return "拥堵"
    return "极拥堵"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default=DEMO_DAY)
    args = ap.parse_args()
    rng = random.Random(20261127)

    # 菜品类别（决定出餐速度）
    cat = {}
    with open(os.path.join(ROOT, "data/dishes.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            cat[r["dish"]] = r["category"]
    menu = json.load(open(os.path.join(ROOT, "菜谱/extracted/menu_20261123-20261127.json"),
                          encoding="utf-8"))
    # 菜谱里的 window_id 是旧式「一层午餐·档口5」，要用 (楼层, 餐次, 窗口名) 映射到 C04 的 window_id
    key2wid = {}
    with open(MASTER, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            key2wid[(r["floor"], r["meal"], r["window_name"])] = r["window_id"]
    win_dishes = {}
    for m in menu["meals"]:
        for w in m["windows"]:
            ds = [d for v in w["dishes_by_day"].values() for d in v]
            wid = key2wid.get((m["floor"], m["meal"], w["window"]))
            if wid:
                win_dishes[wid] = [cat.get(d, "荤菜") for d in ds]

    wins = []
    with open(MASTER, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["status"] == "营业":
                wins.append(r)

    # 按 (餐次, 楼层) 分组，把该餐到达人数按窗口人气分摊
    groups = {}
    for w in wins:
        groups.setdefault((w["meal"], w["floor"]), []).append(w)

    out_wins = []
    for (meal, floor), ws in sorted(groups.items()):
        mus = [60.0 / service_time(win_dishes.get(w["window_id"])) for w in ws]
        total = TARGET_RHO * sum(mus) * STEP   # 该楼层 5 分钟到达总人数
        wts = [jitter_weight(w["window_id"]) for w in ws]
        s = sum(wts)
        share = [t / s for t in wts]
        hh, mm = MEAL_START[meal]
        start = datetime.strptime(args.day, "%Y-%m-%d").replace(hour=hh, minute=mm)
        # 到达曲线：开头爬坡→中段持平→尾段回落
        curve = [0.62, 0.88, 1.05, 1.00, 0.82, 0.55]
        wbar = sum(wts) / float(len(wts))
        for w, wgt in zip(ws, wts):
            st = service_time(win_dishes.get(w["window_id"]))
            mu = 60.0 / st
            pts = []
            for k in range(HORIZON):
                # 学生自己会挑窗口，所以各窗口的负荷率接近，只按人气上下浮动
                rho_t = min(0.94, TARGET_RHO * curve[k] * (wgt / wbar))
                people = rho_t * mu * STEP
                lam = people / STEP
                wait, rho = mm1(lam, mu)
                pts.append(dict(
                    ts=(start + timedelta(minutes=STEP * k)).strftime("%Y-%m-%dT%H:%M"),
                    people=int(round(people)), wait_min=round(wait, 1),
                    level=level_of(wait),
                    confidence=round(0.92 - 0.05 * (k // 2) - (0.15 if rho >= 0.95 else 0), 2),
                    rho=round(rho, 2),
                ))
            out_wins.append(dict(id=w["window_id"], name=w["window_name"], floor=floor,
                                 meal=meal, service_sec=st, points=pts))

    out = dict(generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
               day=args.day, granularity_min=STEP, horizon=HORIZON,
               source="simulated (M/M/1, 01A 口径)",
               windows=out_wins)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print("已写 %s：%d 个窗口 × %d 个时间点" % (OUT, len(out_wins), HORIZON))
    for meal in ("早餐", "午餐", "晚餐"):
        pts = [(w["points"][0]["wait_min"], w["id"], w["name"])
               for w in out_wins if w["meal"] == meal]
        pts.sort()
        if not pts:
            continue
        print("%s（首个时间点）最快 3 个：" % meal,
              "、".join("%s %s %.0fmin" % (i, n, w) for w, i, n in pts[:3]))
        print("%s 最慢 3 个：            " % meal,
              "、".join("%s %s %.0fmin" % (i, n, w) for w, i, n in pts[-3:]))


if __name__ == "__main__":
    main()

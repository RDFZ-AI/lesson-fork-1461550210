# -*- coding: utf-8 -*-
"""C08 联动推荐：营养缺口 × 窗口等待时间 → 一句人话推荐。

输入：
  web/data/nutrition.json     每人六维缺口（C05/C06）
  web/data/forecast.json      各窗口预测等待（01A 口径，本项目模拟）
  菜谱/extracted/menu_*.json   当天各窗口在售菜品
  data/dishes.csv             每份营养
  web/data/traffic_demo.csv   历史消费（用于「近三天是否吃过」）
输出：
  web/data/recommend.json     {generated_at, day, meal, now, students:[{
                                student{id,name,class_name,card_no},
                                gap{dim,amount,unit}, target{window_id,window_name,floor,dish},
                                wait_min, reason:[...], score}]}

打分（权重见 docs/推荐规则.md）：
  score = 0.50×缺口覆盖 + 0.30×等待成本 + 0.12×新鲜度 + 0.08×拥挤度
"""
import argparse, csv, json, os, zlib
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P_NUTRI = os.path.join(ROOT, "web/data/nutrition.json")
P_FC = os.path.join(ROOT, "web/data/forecast.json")
P_MENU = os.path.join(ROOT, "菜谱/extracted/menu_20261123-20261127.json")
P_DISH = os.path.join(ROOT, "data/dishes.csv")
P_TRF = os.path.join(ROOT, "web/data/traffic_demo.csv")
P_OUT = os.path.join(ROOT, "web/data/recommend.json")

DEMO_DAY = "2026-11-27"
WEEKDAY = "星期五"
NOW = "11:50"
MEAL = "午餐"
MEAL_RATIO = {"早餐": 0.25, "午餐": 0.35, "晚餐": 0.35, "其他": 0.05}

# 缺口维度 → (每份营养取自哪个字段, 展示单位)
DIM_FIELD = {
    "能量": ("kcal_portion", "kcal"),
    "蛋白质": ("protein_g_portion", "g"),
    "碳水化合物": ("carb_g_portion", "g"),
    "膳食纤维": ("fiber_g_portion", "g"),
    "维生素A": ("va_portion", "μgRAE"),
    "维生素C": ("vc_portion", "mg"),
    "钙": ("ca_portion", "mg"),
    "铁": ("fe_portion", "mg"),
    "锌": ("zn_portion", "mg"),
    "维生素矿物质": ("vm_portion", "分"),
}
# 补缺口的「同类优先」窗口关键词（有方向感，避免推荐肉菜补维C）
DIM_HINT = {
    "维生素A": ("胡萝卜", "菠菜", "西兰花", "南瓜", "猪肝", "鸡蛋", "番茄", "油菜", "青椒"),
    "维生素C": ("青椒", "番茄", "西兰花", "油菜", "菠菜", "圆白菜", "菜花", "芹菜", "水果", "苹果", "香蕉", "橙"),
    "膳食纤维": ("粗粮", "芹菜", "韭菜", "西兰花", "茄", "菇", "木耳", "玉米", "豆芽", "油菜"),
    "钙": ("豆腐", "豆干", "奶", "油菜", "海带", "虾", "骨头"),
    "蛋白质": ("鸡", "牛", "肉", "鱼", "虾", "蛋", "豆腐", "排骨"),
    "铁": ("猪肝", "牛肉", "羊肉", "菠菜", "木耳", "鸭血", "红肉"),
    "锌": ("牛肉", "牡蛎", "虾", "坚果", "猪肉", "鸡蛋"),
}


def load_dishes():
    out = {}
    with open(P_DISH, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            d = {}
            for k, v in r.items():
                try:
                    d[k] = float(v) if k not in ("dish", "category", "source") else v
                except ValueError:
                    d[k] = 0.0
            pg = d.get("portion_g", 100) or 100
            # 每份的维矿＝每 100g × 份量
            for k, src in (("va_portion", "va_ug_100g"), ("vc_portion", "vc_mg_100g"),
                           ("ca_portion", "calcium_mg_100g"), ("fe_portion", "iron_mg_100g"),
                           ("zn_portion", "zinc_mg_100g")):
                d[k] = d.get(src, 0.0) * pg / 100.0
            out[r["dish"]] = d
    return out


W_TOTAL = 1.16   # 权重之和，用于把原始分归一到 0–1
FLOOR_OF = {}
CARD2TID = {}   # 一卡通卡号 → 流水里的 student_id（两套编号并存，必须映射）


def load_master():
    """(楼层, 餐次, 窗口名) → window_id；同时填 FLOOR_OF 供楼层亲和使用"""
    m = {}
    with open(os.path.join(ROOT, "data/window_master.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            m[(r["floor"], r["meal"], r["window_name"])] = r["window_id"]
            FLOOR_OF[r["window_id"]] = r["floor"]
    return m


def today_windows(menu, day_name, meal):
    """当天、该餐次、营业中窗口的菜品清单"""
    res = []
    master = load_master()
    for m in menu["meals"]:
        if m["meal"] != meal:
            continue
        for w in m["windows"]:
            if w.get("status") != "营业":
                continue
            ds = w["dishes_by_day"].get(day_name) or []
            ds = [d for d in ds if d]
            if ds:
                wid = master.get((m["floor"], m["meal"], w["window"]), w["window_id"])
            res.append(dict(window_id=wid, window_name=w["window"],
                                floor=m["floor"], dishes=ds))
    return res


def wait_at(fc, wid, meal, now):
    """取最接近 now 的预测点"""
    best = None
    for w in fc["windows"]:
        if w["id"] != wid or w["meal"] != meal:
            continue
        for p in w["points"]:
            ts = p["ts"][-5:]
            gap = abs(int(ts[:2]) * 60 + int(ts[3:]) - (int(now[:2]) * 60 + int(now[3:])))
            if best is None or gap < best[0]:
                best = (gap, p)
    return best[1] if best else dict(wait_min=0, people=0, level="通畅")


def load_card_map():
    with open(os.path.join(ROOT, "data/student_roster.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            CARD2TID[r["card_no"]] = r["student_id"]
            CARD2TID[r["student_id"]] = r["student_id"]


def recent(trf, sid, days=3):
    """近三天吃过的菜 + 常去的楼层（用于新鲜度与楼层亲和）"""
    seen = set()
    floors = {}
    tid = CARD2TID.get(sid, sid)
    with open(trf, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if r["student_id"] != tid:
                continue
            if r["ts"][:10] < "2026-11-24":
                continue
            for it in (r["items"] or "").split(";"):
                if "|" in it:
                    seen.add(it.split("|")[0])
            wid = r["window_id"]
            if r["meal"] == MEAL:      # 只按同一餐次统计「常去楼层」
                fl = wid[:2] if wid[:2] in ("一层", "二层", "三层") else FLOOR_OF.get(wid)
                if fl:
                    floors[fl] = floors.get(fl, 0) + 1
    return seen, (max(floors, key=floors.get) if floors else None)


def build():
    menu = json.load(open(P_MENU, encoding="utf-8"))
    fc = json.load(open(P_FC, encoding="utf-8"))
    nut = json.load(open(P_NUTRI, encoding="utf-8"))
    dishes = load_dishes()
    load_card_map()
    wins = today_windows(menu, WEEKDAY, MEAL)

    # 每个窗口的等待
    for w in wins:
        p = wait_at(fc, w["window_id"], MEAL, NOW)
        w["wait_min"] = p["wait_min"]
        w["people"] = p.get("people", 0)
        w["level"] = p.get("level", "通畅")

    slowest = max(wins, key=lambda w: w["wait_min"])
    out = []
    for s in nut["students"]:
        gaps = s.get("gaps") or []
        if not gaps:
            continue
        gap = gaps[0]
        dim, amount, unit = gap["dim"], gap["amount"], gap["unit"]
        field, dun = DIM_FIELD.get(dim, ("kcal_portion", "kcal"))
        hint = DIM_HINT.get(dim, ())
        old, myfloor = recent(P_TRF, s["id"])

        cands = []
        for w in wins:
            for d in w["dishes"]:
                info = dishes.get(d)
                if not info:
                    continue
                v = info.get(field, 0.0)
                if v <= 0:
                    continue
                cands.append(dict(dish=d, window=w, value=v, info=info,
                                  hinted=any(h in d for h in hint)))
        if not cands:
            continue
        vmax = max(c["value"] for c in cands)
        # 楼层优先：本人常去楼层里如果有能补到七成效果的选择，就不跨楼层折腾
        if myfloor:
            same = [c for c in cands if c["window"]["floor"] == myfloor]
            if same and max(c["value"] for c in same) >= 0.7 * vmax:
                cands = same
        for c in cands:
            cover = c["value"] / vmax
            wait_s = 1 - min(c["window"]["wait_min"], 20) / 20.0
            fresh = 0.0 if c["dish"] in old else 1.0
            crowd = 1 - min(c["window"]["people"], 30) / 30.0
            score = 0.50 * cover + 0.30 * wait_s + 0.12 * fresh + 0.08 * crowd
            if c["hinted"]:
                score += 0.06          # 同类食材加成
            # 个人口味微扰（±0.05，按卡号确定性生成）：避免 12 人全推同一个窗口
            score += ((zlib.crc32((s["id"] + c["dish"]).encode("utf-8")) % 100) / 100.0 - 0.5) * 0.10
            if myfloor and c["window"]["floor"] == myfloor:
                score += 0.10          # 楼层亲和：优先本人常去的楼层
            if c["window"]["wait_min"] >= 20:
                score -= 0.20          # 排队太长，等同排除
            c["score"] = score

        # 每个窗口只留最强的一道菜，避免同窗口重复推荐
        best_per_win = {}
        for c in cands:
            k = c["window"]["window_id"]
            if k not in best_per_win or c["score"] > best_per_win[k]["score"]:
                best_per_win[k] = c
        best = sorted(best_per_win.values(), key=lambda c: -c["score"])[0]

        cover_pct = best["value"] / amount * 100 if amount else 0
        w = best["window"]
        others = sorted([x for x in wins if x["window_id"] != w["window_id"]],
                        key=lambda x: -x["wait_min"])
        slow = others[0] if others else None
        reason = [
            "%s本周的%s只达到目标的 %.0f%%（缺 %s%s），是最该补的一项" % (
                s["name"], dim, (1 - gap.get("relative", 0)) * 100, round(amount, 1), unit),
            "推荐 %s %s 的%s：每份含 %s%s，%s" % (
                w["floor"], w["window_name"], best["dish"],
                ("%.0f" % best["value"]) if best["value"] >= 10 else ("%.1f" % best["value"]),
                dun,
                ("这一顿就能把缺口补足" if cover_pct >= 100 else "能补上缺口的 %.0f%%" % cover_pct)),
            "现在 %s，这里排队约 %d 人，预计 %s 分钟（%s）" % (
                NOW, w["people"], ("%.0f" % w["wait_min"]), w["level"]),
        ]
        if slow and slow["wait_min"] > w["wait_min"] + 1:
            reason.append("对比最慢的 %s %s（%.0f 分钟），这一趟少等 %.0f 分钟" % (
                slow["floor"], slow["window_name"], slow["wait_min"],
                slow["wait_min"] - w["wait_min"]))
        if best["dish"] not in old:
            reason.append("这道菜你近三天没吃过，换个口味正好")
        out.append(dict(
            student=dict(id=s["id"], name=s["name"], class_name=s["class_name"],
                         card_no=s["card_no"]),
            gap=dict(dim=dim, amount=round(amount, 1), unit=unit),
            target=dict(window_id=w["window_id"], window_name=w["window_name"],
                        floor=w["floor"], dish=best["dish"]),
            wait_min=round(w["wait_min"], 1),
            reason=reason,
            score=round(min(1.0, best["score"] / W_TOTAL), 3),
        ))
    return out


def trf_path():
    return P_TRF


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=P_OUT)
    args = ap.parse_args()
    rows = build()
    doc = dict(generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
               day=DEMO_DAY, meal=MEAL, now=NOW,
               contract="student/gap{维度,差额}/target{窗口,菜品}/wait_min/reason[]",
               students=rows)
    json.dump(doc, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("已写 %s：%d 名学生" % (args.out, len(rows)))
    for r in rows[:6]:
        print("\n—— %s（%s）" % (r["student"]["name"], r["target"]["window_id"]))
        for line in r["reason"]:
            print("   ·", line)


if __name__ == "__main__":
    main()

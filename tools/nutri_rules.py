# -*- coding: utf-8 -*-
"""C03 规则的唯一实现（单一真源）。

任何地方要算「营养分」「缺口」，必须 import 本模块，不许各自复刻公式。
对应文档：docs/营养评分规则.md
"""
from __future__ import print_function

# ---------------------------------------------------------------- 目标值 DRI
# 中国居民膳食营养素参考摄入量 DRIs(2023)
DRI = {
    "11-13男": dict(energy=2050, protein=60, fat=(20, 30), carb=(50, 65), fiber=25,
                   va=670, vc=100, ca=1200, fe=15, zn=10.0),
    "11-13女": dict(energy=1800, protein=55, fat=(20, 30), carb=(50, 65), fiber=25,
                   va=630, vc=100, ca=1200, fe=18, zn=9.0),
    "14-17男": dict(energy=2500, protein=75, fat=(20, 30), carb=(50, 65), fiber=30,
                   va=820, vc=100, ca=1000, fe=16, zn=11.5),
    "14-17女": dict(energy=2000, protein=60, fat=(20, 30), carb=(50, 65), fiber=25,
                   va=700, vc=100, ca=1000, fe=18, zn=10.5),
}

# 餐次折算：早 25% / 午 35% / 晚 35% / 其他 5%
MEAL_RATIO = {"早餐": 0.25, "午餐": 0.35, "晚餐": 0.35, "其他": 0.05}

# 六维权重（合计 1.00）
WEIGHTS = {"energy": 0.25, "protein": 0.25, "fat": 0.15,
           "carb": 0.10, "fiber": 0.10, "vm": 0.15}

# 维矿复合权重
VM_WEIGHTS = {"va": 0.20, "vc": 0.20, "ca": 0.25, "fe": 0.20, "zn": 0.15}

AXES = ["能量", "蛋白质", "脂肪", "碳水化合物", "膳食纤维", "维生素矿物质"]

GRADE = [(85, "A", "优秀"), (70, "B", "良好"), (60, "C", "待改善"), (0, "D", "需干预")]


def dri_for(sex, age):
    """sex: '男'/'女'；age 取 11-13 / 14-17（高中统一按 14-17 处理）。"""
    band = "11-13" if age <= 13 else "14-17"
    return DRI["%s%s" % (band, sex)]


# ---------------------------------------------------------------- 评分函数
def score_energy(r):
    """区间型 [0.9,1.1]，带外每 1% 偏离扣 2 分。"""
    if r < 0.9:
        s = 100 - 200 * (0.9 - r)
    elif r > 1.1:
        s = 100 - 200 * (r - 1.1)
    else:
        s = 100.0
    return max(0.0, min(100.0, s))


def score_fill(r):
    """补足型：r>=0.9 满分，否则线性衰减。"""
    if r >= 0.9:
        return 100.0
    return max(0.0, min(100.0, 100.0 * r / 0.9))


def score_band(v, lo, hi):
    """比例型（供能比）：区间满分，偏离 1 个百分点扣 4 分。"""
    if v < lo:
        s = 100 - 4 * (lo - v)
    elif v > hi:
        s = 100 - 4 * (v - hi)
    else:
        s = 100.0
    return max(0.0, min(100.0, s))


def vm_ratio(v):
    """维矿复合达标率（0~n），v 为含 va/vc/ca/fe/zn 实测值的 dict。"""
    d = v["_dri"]
    r = (VM_WEIGHTS["va"] * _r(v["va"], d["va"]) +
         VM_WEIGHTS["vc"] * _r(v["vc"], d["vc"]) +
         VM_WEIGHTS["ca"] * _r(v["ca"], d["ca"]) +
         VM_WEIGHTS["fe"] * _r(v["fe"], d["fe"]) +
         VM_WEIGHTS["zn"] * _r(v["zn"], d["zn"]))
    return r


def _r(x, t):
    if t <= 0:
        return 0.0
    return x / float(t)


def evaluate(intake, dri):
    """intake: kcal/protein/fat/carb/fiber/va/vc/ca/fe/zn 实测值。

    返回 dict(scores=六维分, total=总分, grade=(字母, 中文), ratios={...}, energieshare={...})
    """
    v = dict(intake)
    v["_dri"] = dri

    e_r = _r(intake["kcal"], dri["energy"])
    p_r = _r(intake["protein"], dri["protein"])
    f_r = _r(intake["fiber"], dri["fiber"])
    vm_r = vm_ratio(v)

    kcal = intake["kcal"]
    if kcal > 0:
        share_fat = intake["fat"] * 9.0 / kcal * 100.0
        share_carb = intake["carb"] * 4.0 / kcal * 100.0
        share_pro = intake["protein"] * 4.0 / kcal * 100.0
    else:
        share_fat = share_carb = share_pro = 0.0

    scores = {
        "energy": score_energy(e_r),
        "protein": score_fill(p_r),
        "fat": score_band(share_fat, *dri["fat"]),
        "carb": score_band(share_carb, *dri["carb"]),
        "fiber": score_fill(f_r),
        "vm": score_fill(vm_r),
    }
    total = sum(scores[k] * WEIGHTS[k] for k in WEIGHTS)
    return dict(
        scores=scores,
        total=total,
        grade=_grade(total),
        ratios=dict(energy=e_r, protein=p_r, fiber=f_r, vm=vm_r),
        share=dict(fat=share_fat, carb=share_carb, protein=share_pro),
    )


def _grade(total):
    for cut, letter, cn in GRADE:
        if total >= cut:
            return (letter, cn)
    return ("D", "需干预")


def radar_actual(scores):
    return [round(scores[k], 1) for k in ("protein", "carb", "fiber", "vm", "fat", "energy")]


def radar_axes():
    """与前端 radar 轴顺序一致。"""
    return ["蛋白质", "碳水化合物", "膳食纤维", "维生素", "钙铁锌", "脂肪控制"]


# ---------------------------------------------------------------- 缺口
FILL_DIMS = [("protein", "蛋白质", "g", "protein"),
             ("fiber", "膳食纤维", "g", "fiber"),
             ("va", "维生素A", "μgRAE", "va"),
             ("vc", "维生素C", "mg", "vc"),
             ("ca", "钙", "mg", "ca"),
             ("fe", "铁", "mg", "fe"),
             ("zn", "锌", "mg", "zn")]


def gaps(intake, dri):
    """返回缺口列表，按相对量降序。amount 正数表示「还缺」，负数表示「超出」。"""
    out = []
    for key, name, unit, dkey in FILL_DIMS:
        t = dri[dkey]
        x = intake[key]
        amt = t - x
        rel = amt / float(t) if t else 0.0
        out.append(dict(dim=name, key=key, amount=round(amt, 1), unit=unit,
                        relative=round(max(rel, 0.0), 4), over=amt < 0))

    # 能量：双向
    t, x = dri["energy"], intake["kcal"]
    amt = t - x
    out.append(dict(dim="能量", key="energy", amount=round(amt, 0), unit="kcal",
                    relative=round(max(amt / t, 0.0), 4), over=amt < 0))

    # 脂肪 / 碳水：供能比偏离区间
    kcal = intake["kcal"]
    if kcal > 0:
        f = intake["fat"] * 9.0 / kcal * 100.0
        c = intake["carb"] * 4.0 / kcal * 100.0
        for name, key, val in (("脂肪", "fat", f), ("碳水化合物", "carb", c)):
            lo, hi = dri[key]
            if val > hi:                       # 超出上限 = 超标
                amt, over = hi - val, True
            elif val < lo:                     # 低于下限 = 缺口
                amt, over = lo - val, False
            else:                              # 落在区间内 = 无缺口
                amt, over = 0.0, False
            out.append(dict(dim=name, key=key, amount=round(amt, 1), unit="%供能",
                            relative=round(abs(amt) / max((lo + hi) / 2.0, 1e-6), 4), over=over))

    out.sort(key=lambda g: -g["relative"])
    return out


def top_gaps(intake, dri, n=2):
    """只要「真缺口」（未超标），按相对量排序取前 n。"""
    gs = [g for g in gaps(intake, dri) if not g["over"]]
    return gs[:n]

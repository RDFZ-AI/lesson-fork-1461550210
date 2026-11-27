#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
3_calc_wait.py — 把“5 分钟到达人数”换算成“预计排队等待分钟数”

模型口径（M/M/1 单窗口排队）：
    λ（到达率，人/分钟） = 5 分钟内到达人数 / 5
    μ（服务率，人/分钟） = 60 / 平均每人服务秒数
    ρ（利用率）         = λ / μ
    Wq（排队等待，分钟） = ρ / (μ * (1 - ρ))

兜底规则（任务书要求）：
    - ρ >= 0.95，或 Wq > 30 分钟：等待时间直接返回 30，level="congested"。
    - 人数为 0：等待 0 分钟，level="normal"。

拥挤级别（本脚本约定，方便前端着色）：
    normal    : Wq < 10 分钟
    busy      : 10 <= Wq < 20 分钟
    congested : Wq >= 20 分钟，或触发上面的封顶

窗口级用法（本次新增）：
    4_generate_forecast.py 会按 `traffic/config/windows.json` 给每个窗口传不同的
    `avg_service_seconds`（demo：40~110 秒），再调用本函数。
    同一 `people` 下，服务越慢 Wq 越大；ρ>=0.95 或 Wq>30 仍然封顶 30。

容量提醒：
    一个窗口 5 分钟的理论容量 = 300 / avg_service_seconds 人（ρ=1）。
    demo：5 号 40 秒 -> 7.5 人；2 号 110 秒 -> 2.73 人；3 人时 2/6 号会直接封顶。
    如果业务上希望 15 人只等 5.2 分钟，需要把服务时间降到约 18.86 秒/人；
    90 秒口径下 15 人必然封顶。

用法：
    python 3_calc_wait.py --people 3
    python 3_calc_wait.py --people 15 --service-sec 90
    python 3_calc_wait.py --sweep 0 1 2 3 4 5 6
    python 3_calc_wait.py --self-test
"""

from __future__ import annotations

import argparse
import math
from typing import NamedTuple

# ---------------------------------------------------------------------------
# 常量：集中放在这里，4_generate_forecast.py 也会复用同一套口径
# ---------------------------------------------------------------------------
DEFAULT_SERVICE_SECONDS = 90.0   # 平均每位学生服务 90 秒
BUCKET_MINUTES = 5.0             # 预测/统计桶宽度：5 分钟
MAX_WAIT_MIN = 30.0              # 等待时间上限：30 分钟
RHO_CAP = 0.95                   # 利用率兜底线：达到 95% 就认为必然拥堵
NORMAL_MAX_MIN = 10.0            # normal 的上界（不含）
BUSY_MAX_MIN = 20.0              # busy 的上界（不含），达到即 congested


def capacity_per_5min(avg_service_seconds: float) -> float:
    """
    一个窗口在 ρ=1 时 5 分钟能服务的人数（理论容量，不含 0.95 兜底）。

    90 秒 -> 3.33 人/5min；40 秒 -> 7.5；110 秒 -> 2.73。
    只用于 debug/容量解释，不参与等待公式。
    """
    if not math.isfinite(avg_service_seconds) or avg_service_seconds <= 0:
        raise ValueError("avg_service_seconds 必须是大于 0 的有限数值")
    return BUCKET_MINUTES * 60.0 / float(avg_service_seconds)


class WaitResult(NamedTuple):
    """calculate_wait 的返回值，既方便取值，也方便直接转成 dict。"""

    wait_min: float   # 预计排队等待分钟数（已按规则封顶）
    rho: float        # 利用率 λ/μ
    level: str        # normal / busy / congested
    capped: bool      # 是否触发了 30 分钟封顶


def _classify(wait_min: float, capped: bool) -> str:
    """根据等待时间给出拥挤级别；封顶一律视为 congested。"""
    if capped or wait_min >= BUSY_MAX_MIN:
        return "congested"
    if wait_min >= NORMAL_MAX_MIN:
        return "busy"
    return "normal"


def calculate_wait(
    people_count: float,
    avg_service_seconds: float = DEFAULT_SERVICE_SECONDS,
) -> WaitResult:
    """
    用 M/M/1 公式计算单个窗口的预计排队等待时间。

    参数
    ----
    people_count : float
        该窗口未来 5 分钟的到达人数（可以是模型给出的期望值，也可以是整数）。
    avg_service_seconds : float
        平均每位学生的服务时长（秒），默认 90 秒。

    返回
    ----
    WaitResult(wait_min, rho, level, capped)

    异常
    ----
    ValueError : 服务时间 <= 0，或人数不是有限数值。
    TypeError  : 人数无法转成 float。
    """
    # 服务时间必须为正，否则 μ 无意义
    if not math.isfinite(avg_service_seconds) or avg_service_seconds <= 0:
        raise ValueError("avg_service_seconds 必须是大于 0 的有限数值")

    try:
        people = float(people_count)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"people_count 必须是数值，收到 {people_count!r}") from exc

    if not math.isfinite(people):
        raise ValueError("people_count 必须是有限数值")
    if people < 0:
        # 预测值偶尔可能因模型外推出现负数；排队人数按 0 处理更符合业务
        people = 0.0

    # 没有到达 -> 不需要等待，避免除零
    if people == 0:
        return WaitResult(wait_min=0.0, rho=0.0, level="normal", capped=False)

    lam = people / BUCKET_MINUTES          # 到达率：人/分钟
    mu = 60.0 / avg_service_seconds        # 服务率：人/分钟
    rho = lam / mu                         # 利用率

    # 兜底 1：利用率达到 95%，队列已接近不稳定，直接封顶
    if rho >= RHO_CAP:
        return WaitResult(
            wait_min=MAX_WAIT_MIN,
            rho=round(rho, 4),
            level="congested",
            capped=True,
        )

    # M/M/1 的平均排队等待时间（不含服务时间）
    wq = rho / (mu * (1.0 - rho))

    # 兜底 2：公式算出来超过 30 分钟，同样封顶
    if wq > MAX_WAIT_MIN:
        return WaitResult(
            wait_min=MAX_WAIT_MIN,
            rho=round(rho, 4),
            level="congested",
            capped=True,
        )

    return WaitResult(
        wait_min=round(wq, 4),
        rho=round(rho, 4),
        level=_classify(wq, capped=False),
        capped=False,
    )


# ---------------------------------------------------------------------------
# 命令行：单点计算、批量扫描、自检
# ---------------------------------------------------------------------------
def _print_one(people: float, service_sec: float, result: WaitResult) -> None:
    """把公式的每一步打印出来，方便向老师/评委解释。"""
    lam = people / BUCKET_MINUTES
    mu = 60.0 / service_sec

    print("=" * 64)
    print("M/M/1 单窗口排队等待换算")
    print("=" * 64)
    print(f"  5 分钟到达人数 people_count = {people:g} 人")
    print(f"  到达率 λ = {people:g} / 5 = {lam:.4f} 人/分钟")
    print(f"  服务率 μ = 60 / {service_sec:g} = {mu:.4f} 人/分钟")
    print(f"  利用率 ρ = λ / μ = {result.rho:.4f}")
    if result.capped:
        print("  ⚠ 触发兜底：ρ ≥ 0.95 或 Wq > 30 分钟")
        print(f"  等待时间 Wq = {result.wait_min:.1f} 分钟（封顶）")
    else:
        print(
            "  等待时间 Wq = ρ / (μ × (1-ρ)) = "
            f"{result.wait_min:.2f} 分钟"
        )
    print(f"  拥挤级别 level = {result.level}")
    print(f"  是否封顶 capped = {result.capped}")
    print("=" * 64)


def _print_sweep(values: list[float], service_sec: float) -> None:
    """批量扫描不同到达人数，输出一张对照表。"""
    print("=" * 76)
    print(f"M/M/1 扫描表（平均服务 {service_sec:g} 秒/人）")
    print("=" * 76)
    print(f"{'人数/5min':>10} {'λ':>8} {'ρ':>8} {'Wq(分钟)':>10} {'level':>11} {'封顶':>6}")
    print("-" * 76)
    for people in values:
        result = calculate_wait(people, service_sec)
        lam = people / BUCKET_MINUTES
        print(
            f"{people:>10g} {lam:>8.3f} {result.rho:>8.3f} "
            f"{result.wait_min:>10.2f} {result.level:>11} "
            f"{'是' if result.capped else '否':>6}"
        )
    print("-" * 76)
    print("提示：ρ 接近 1 时队列长度会急剧上升，所以业务上要留出冗余窗口。")
    print("=" * 76)


def _run_self_test() -> int:
    """用几个可手算的样例验证公式/封顶/分级，避免改代码时回归。"""
    cases = [
        # people, service_sec, 期望等待, 期望 level, 期望 capped
        (0.0, 90.0, 0.0, "normal", False),
        (1.0, 90.0, 0.642857, "normal", False),
        (2.0, 90.0, 2.25, "normal", False),
        (3.0, 90.0, 13.5, "busy", False),
        (4.0, 90.0, 30.0, "congested", True),
        (15.0, 90.0, 30.0, "congested", True),
        # 窗口级服务时长 demo：40 秒快窗口 / 110 秒慢窗口
        (3.0, 40.0, 0.444444, "normal", False),
        (1.0, 110.0, 1.060606, "normal", False),
        (3.0, 110.0, 30.0, "congested", True),
        (2.0, 150.0, 30.0, "congested", True),
    ]

    print("=" * 64)
    print("calculate_wait 自检")
    print("=" * 64)
    failed = 0
    for people, service_sec, expected_wait, expected_level, expected_capped in cases:
        result = calculate_wait(people, service_sec)
        wait_ok = (
            abs(result.wait_min - expected_wait) < 1e-3
            if not expected_capped
            else result.wait_min == MAX_WAIT_MIN
        )
        ok = (
            wait_ok
            and result.level == expected_level
            and result.capped == expected_capped
        )
        status = "PASS" if ok else "FAIL"
        print(
            f"  [{status}] people={people:g}, service={service_sec:g}s -> "
            f"Wq={result.wait_min:.3f}, ρ={result.rho:.3f}, "
            f"level={result.level}, capped={result.capped}"
        )
        if not ok:
            failed += 1
            print(
                f"         期望 Wq={expected_wait}, level={expected_level}, "
                f"capped={expected_capped}"
            )

    # 额外验证：服务时间越短，同样人数的等待时间不应更长
    fast = calculate_wait(15, 18.86)
    slow = calculate_wait(15, 90)
    monotonic = fast.wait_min <= slow.wait_min
    print(
        f"  [{'PASS' if monotonic else 'FAIL'}] 15 人：18.86 秒服务 "
        f"Wq={fast.wait_min:.2f} ≤ 90 秒服务 Wq={slow.wait_min:.2f}"
    )
    if not monotonic:
        failed += 1

    # 窗口级服务时长：同一 people 下，慢窗口 wait 必须 >= 快窗口
    service_grid = [40.0, 50.0, 80.0, 100.0, 110.0, 150.0]
    for people in (1.0, 2.0, 3.0):
        waits = [calculate_wait(people, sec).wait_min for sec in service_grid]
        ok = waits == sorted(waits)
        print(
            f"  [{'PASS' if ok else 'FAIL'}] {people:g} 人："
            f"40→150 秒的 Wq={[round(w, 3) for w in waits]} 单调不减"
        )
        if not ok:
            failed += 1

    # 理论容量：ρ=1 时 5 分钟可服务人数
    cap_cases = [(90.0, 3.3333), (40.0, 7.5), (110.0, 2.7273)]
    for sec, expected_cap in cap_cases:
        cap = capacity_per_5min(sec)
        ok = abs(cap - expected_cap) < 1e-3
        print(
            f"  [{'PASS' if ok else 'FAIL'}] 服务 {sec:g}s -> "
            f"capacity={cap:.3f} 人/5min（期望 {expected_cap}）"
        )
        if not ok:
            failed += 1

    print("-" * 64)
    if failed:
        print(f"自检失败 {failed} 项")
        return 1
    print("自检全部通过 ✅")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="M/M/1 排队等待时间换算（默认 90 秒/人、5 分钟桶）"
    )
    parser.add_argument(
        "--people",
        type=float,
        default=3.0,
        help="5 分钟内到达人数，默认 3（用于演示 13.5 分钟的拥堵临界点）",
    )
    parser.add_argument(
        "--service-sec",
        type=float,
        default=DEFAULT_SERVICE_SECONDS,
        help="平均每人服务秒数，默认 90",
    )
    parser.add_argument(
        "--sweep",
        nargs="*",
        type=float,
        default=None,
        help="批量扫描人数，例如 --sweep 0 1 2 3 4 5；不带数字时默认 0~8",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="运行内置公式自检后退出",
    )
    args = parser.parse_args()

    if args.self_test:
        return _run_self_test()

    if args.service_sec <= 0:
        parser.error("--service-sec 必须大于 0")

    if args.sweep is not None:
        values = args.sweep if args.sweep else [float(i) for i in range(9)]
        _print_sweep(values, args.service_sec)
        return 0

    if args.people < 0:
        parser.error("--people 不能为负数")

    result = calculate_wait(args.people, args.service_sec)
    _print_one(args.people, args.service_sec, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

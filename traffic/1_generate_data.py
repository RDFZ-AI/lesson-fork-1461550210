#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
1_generate_data.py —— 模拟校园一卡通刷卡流水 + 清洗 + 5 分钟聚合
================================================================

本脚本做三件事：
1. 模拟 6 个窗口、60 天、每天早/中/晚三个高峰的刷卡流水，写入 traffic_raw.csv；
2. 清洗：去掉重复刷卡、退费/负数金额、非法窗口号；
3. 聚合：按「窗口 × 5 分钟」统计就餐人数，补齐没有记录的 0 桶，写入 traffic_5min.csv。

本次增量改造（2026-11）
------------------------
* 午餐从「单个 12:00 高斯峰」改成「三个年级组脉冲的混合」：
  11:40 初一/初二、12:05 初三/高三、12:30 高一/高二；
  每组有 weight、delay_mean/delay_sigma、窗口亲和度，全部来自
  `traffic/config/grades.json` 和 `traffic/config/windows.json`；
* 早餐/晚餐形状不变；重复刷卡/退费注入逻辑不变；
* 周末按配置不供餐（当前为早/中/晚全关）；
* 服务时长只影响等待换算，不进入本脚本的人数生成。

设计口径（与项目任务表 B01/B02 对齐）
------------------------------------
* 窗口：1~6 号窗口
* 餐次：早餐 07:00-08:30 / 午餐 11:20-13:10（已延长）/ 晚餐 17:00-18:30
* 午餐客流最强，早餐最弱；周末按配置停供
* 原始字段严格为：ts, card_hash, window_id, amount
* card_hash = SHA-256(固定盐 + 学号) 前 16 位，不保存学号明文
* 数据里故意混入少量重复刷卡和退费，用来验证清洗逻辑

为什么人数看起来只有个位数？
--------------------------
任务书给的排队模型是 M/M/1，μ = 60 / 平均服务秒数。
当前 demo 的服务时长按窗口取 40~110 秒，一个窗口 5 分钟最多稳定服务
2.7~7.5 人。午高峰单窗口约 2~4 人/5 分钟，既能出现拥堵，也能让冷门窗口保持通畅。
如果以后实测出餐更快/更慢，改 `traffic/config/windows.json` 的
`avg_service_seconds`，不要改这里的需求人数。

用法
----
    python 1_generate_data.py
    python 1_generate_data.py --days 60 --seed 20261127
    python 1_generate_data.py --out-dir output

依赖：pandas、numpy（项目 .venv 已自带）
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from config_loader import (
    ConfigError,
    delay_bucket_prob,
    is_meal_served,
    load_configs,
    meal_of_minute,
)

# ---------------------------------------------------------------------------
# 0. 全局配置
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = BASE_DIR / "output"

WINDOW_IDS = list(range(1, 7))
WINDOW_NAMES = {wid: f"{wid}号窗口" for wid in WINDOW_IDS}

# 早餐/晚餐沿用原来的单峰形状；午餐不再用这里的高斯参数，
# 而是由 config/grades.json 的三个 release_groups 生成。
MEAL_PROFILES = {
    "早餐": {
        "start": 7 * 60 + 0,
        "end": 8 * 60 + 30,
        "peak": 7 * 60 + 35,
        "sigma": 22.0,
        "base": 8.0,
        # 早餐：2 号窗口（面点/包子）最受欢迎
        "shares": {1: 0.12, 2: 0.26, 3: 0.14, 4: 0.18, 5: 0.10, 6: 0.20},
    },
    "晚餐": {
        "start": 17 * 60 + 0,
        "end": 18 * 60 + 30,
        "peak": 17 * 60 + 40,
        "sigma": 24.0,
        "base": 11.0,
        # 晚餐：1 号窗口（家常菜）最受欢迎
        "shares": {1: 0.20, 2: 0.14, 3: 0.16, 4: 0.18, 5: 0.13, 6: 0.19},
    },
}

# 一周内的客流系数。周末当前按配置停供，5/6 的系数只在以后恢复周末供餐时才会用到。
WEEKDAY_FACTOR = {0: 1.00, 1: 1.02, 2: 1.00, 3: 0.98, 4: 0.90, 5: 0.35, 6: 0.30}

# 日客流的“隔日相关性”：天气、考试安排、菜单口碑不会每天独立重置，
# 今天人多往往意味着明天也不会少。用 AR(1) 对数因子模拟这种惯性，
# 让“昨天同一时段”成为今天可用的有效信号（真实数据里这一点更明显）。
DAY_AR_PERSISTENCE = 0.55
DAY_AR_SIGMA = 0.22

# 每个窗口的价目表（模拟常见套餐价格，单位：元）
WINDOW_PRICES = {
    1: ([10.0, 12.0, 14.0, 15.0], [0.10, 0.40, 0.35, 0.15]),
    2: ([4.0, 6.0, 8.0, 10.0], [0.20, 0.40, 0.30, 0.10]),
    3: ([12.0, 15.0, 18.0, 20.0], [0.15, 0.40, 0.30, 0.15]),
    4: ([8.0, 10.0, 12.0, 14.0], [0.10, 0.35, 0.40, 0.15]),
    5: ([3.0, 5.0, 7.0, 9.0], [0.20, 0.40, 0.30, 0.10]),
    6: ([9.0, 11.0, 13.0, 16.0], [0.10, 0.35, 0.35, 0.20]),
}

MAX_PER_BUCKET = 9          # 单个窗口单个 5 分钟桶的硬上限，避免极端离群值
STUDENT_COUNT = 1200         # 模拟学生规模
HASH_SALT = "smart-canteen-demo-2026"  # 固定盐；不是密钥，仅用于演示脱敏
DUPLICATE_RATE = 0.004       # 故意注入的重复刷卡比例
REFUND_RATE = 0.0025         # 故意注入的退费比例

REQUIRED_RAW_COLUMNS = ["ts", "card_hash", "window_id", "amount"]


# ---------------------------------------------------------------------------
# 1. 工具函数
# ---------------------------------------------------------------------------


def build_card_hashes(n_students: int) -> list[str]:
    """为模拟学生生成固定、不可逆的卡号哈希（不保存学号明文）。"""
    hashes = []
    for sid in range(1, n_students + 1):
        raw = f"{HASH_SALT}:S{sid:05d}".encode("utf-8")
        hashes.append(hashlib.sha256(raw).hexdigest()[:16])
    return hashes


def meal_of_timestamp(ts: pd.Timestamp, meals: dict[str, tuple[int, int]]) -> str:
    """根据时刻判断属于哪个餐次；不在营业时间返回“其他”。"""
    minutes = ts.hour * 60 + ts.minute
    return meal_of_minute(minutes, meals)


def print_section(title: str) -> None:
    print(f"\n{'=' * 68}\n{title}\n{'=' * 68}")


# ---------------------------------------------------------------------------
# 2. 造数
# ---------------------------------------------------------------------------


def _append_bucket_records(
    records: list[tuple[pd.Timestamp, str, int, float]],
    rng: np.random.Generator,
    bucket_start: pd.Timestamp,
    wid: int,
    n: int,
    hashes: np.ndarray,
    student_weights: np.ndarray,
) -> None:
    """把一个窗口、一个 5 分钟桶的 n 条刷卡记录追加到 records。"""
    n = min(int(n), MAX_PER_BUCKET)
    if n <= 0:
        return

    seconds = np.sort(rng.integers(0, 300, size=n))
    students = rng.choice(STUDENT_COUNT, size=n, p=student_weights)
    prices, probs = WINDOW_PRICES[wid]
    amounts = rng.choice(prices, size=n, p=probs)

    for sec, stu_idx, amount in zip(seconds, students, amounts):
        ts = bucket_start + pd.Timedelta(seconds=int(sec))
        records.append((ts, hashes[stu_idx], wid, round(float(amount), 1)))


def _generate_gaussian_meal(
    records: list[tuple[pd.Timestamp, str, int, float]],
    rng: np.random.Generator,
    day: pd.Timestamp,
    meal_name: str,
    profile: dict,
    day_factor: float,
    hashes: np.ndarray,
    student_weights: np.ndarray,
) -> None:
    """早餐/晚餐：沿用原来的单峰高斯形状 + 窗口份额。"""
    n_buckets = (profile["end"] - profile["start"]) // 5
    for b in range(n_buckets):
        start_min = profile["start"] + b * 5
        bucket_start = day + pd.Timedelta(minutes=start_min)
        mid_min = start_min + 2.5
        # 高斯型高峰曲线，峰值处为 1
        density = math.exp(
            -0.5 * ((mid_min - profile["peak"]) / profile["sigma"]) ** 2
        )
        if density < 0.05:
            continue
        expected_total = profile["base"] * density * day_factor

        for wid in WINDOW_IDS:
            # 窗口自身人气 + 每天的小幅波动（例如某个窗口临时换菜）
            jitter = float(rng.lognormal(0.0, 0.10))
            jitter = min(max(jitter, 0.75), 1.30)
            lam = expected_total * profile["shares"][wid] * jitter
            if lam <= 0:
                continue
            n = int(rng.poisson(lam))
            _append_bucket_records(
                records, rng, bucket_start, wid, n, hashes, student_weights
            )


def _generate_lunch(
    records: list[tuple[pd.Timestamp, str, int, float]],
    rng: np.random.Generator,
    day: pd.Timestamp,
    cfg: dict,
    day_factor: float,
    hashes: np.ndarray,
    student_weights: np.ndarray,
) -> None:
    """
    午餐：三个年级组的延迟分布叠加。

    每个窗口、每个 5 分钟桶的期望人数 =
        午餐总需求 × Σ_g(组权重 × 该组对该窗口的亲和度 × 该桶延迟概率) × 日因子 × 窗口抖动
    再按 Poisson 抽样。三个组的泊松过程相互独立，叠加后仍服从
    Poisson(Σλ)，所以这里先求和再抽样，数值上等价且更省随机数。
    """
    lunch = cfg["lunch"]
    groups = cfg["groups"]
    total_demand = float(lunch["total_demand_per_day"])
    n_buckets = (lunch["end_min"] - lunch["start_min"]) // 5

    for b in range(n_buckets):
        start_min = lunch["start_min"] + b * 5
        bucket_start = day + pd.Timedelta(minutes=start_min)

        for wid in WINDOW_IDS:
            jitter = float(rng.lognormal(0.0, 0.10))
            jitter = min(max(jitter, 0.75), 1.30)

            lam = 0.0
            for group in groups:
                bucket_offset = start_min - group["release_min"]
                p_delay = delay_bucket_prob(
                    group["delay_mean_min"],
                    group["delay_sigma_min"],
                    bucket_offset,
                    5.0,
                )
                if p_delay <= 0:
                    continue
                affinity = cfg["affinity_by_group"][group["id"]][wid]
                lam += (
                    total_demand
                    * float(group["weight_effective"])
                    * float(affinity)
                    * p_delay
                )
            lam *= day_factor * jitter
            if lam <= 0:
                continue
            n = int(rng.poisson(lam))
            _append_bucket_records(
                records, rng, bucket_start, wid, n, hashes, student_weights
            )


def generate_raw(
    days: int,
    end_date: pd.Timestamp,
    seed: int,
    cfg: dict,
) -> pd.DataFrame:
    """
    生成原始刷卡流水。

    工作日：早餐/晚餐单峰 + 午餐三组脉冲；
    周末：按 cfg["weekend"] 跳过对应餐次（当前 demo 全部停供）。
    """
    rng = np.random.default_rng(seed)
    start_date = end_date - pd.Timedelta(days=days - 1)

    hashes = np.array(build_card_hashes(STUDENT_COUNT))
    # 学生到食堂的频率不同：少数“常客”贡献更多刷卡
    student_weights = rng.lognormal(mean=0.0, sigma=0.55, size=STUDENT_COUNT)
    student_weights = student_weights / student_weights.sum()

    records: list[tuple[pd.Timestamp, str, int, float]] = []

    day_log_factor = 0.0  # AR(1) 的对数日因子，跨天延续
    for day_idx in range(days):
        day = start_date + pd.Timedelta(days=day_idx)
        weekday = day.weekday()
        # 日客流因子：星期效应 × 带惯性的随机扰动（天气/考试/菜单）
        day_log_factor = (
            DAY_AR_PERSISTENCE * day_log_factor
            + math.sqrt(1.0 - DAY_AR_PERSISTENCE**2)
            * float(rng.normal(0.0, DAY_AR_SIGMA))
        )
        day_factor = WEEKDAY_FACTOR[weekday] * math.exp(day_log_factor)
        day_factor = min(max(day_factor, 0.45), 1.90)

        for meal_name in ("早餐", "午餐", "晚餐"):
            if not is_meal_served(weekday, meal_name, cfg["weekend"]):
                continue
            if meal_name == "午餐":
                _generate_lunch(
                    records, rng, day, cfg, day_factor, hashes, student_weights
                )
            else:
                _generate_gaussian_meal(
                    records,
                    rng,
                    day,
                    meal_name,
                    MEAL_PROFILES[meal_name],
                    day_factor,
                    hashes,
                    student_weights,
                )

    df = pd.DataFrame(records, columns=REQUIRED_RAW_COLUMNS)
    df = df.sort_values(["ts", "window_id"]).reset_index(drop=True)

    # ---- 故意注入脏数据：重复刷卡 + 退费 ----
    n = len(df)
    if n:
        n_dups = max(1, int(n * DUPLICATE_RATE))
        dup_idx = rng.choice(n, size=n_dups, replace=False)
        dups = df.iloc[dup_idx].copy()

        n_refunds = max(1, int(n * REFUND_RATE))
        refund_idx = rng.choice(n, size=n_refunds, replace=False)
        refunds = df.iloc[refund_idx].copy()
        refunds["amount"] = -refunds["amount"].abs()

        df = pd.concat([df, dups, refunds], ignore_index=True)

    df = df.sort_values(["ts", "window_id"]).reset_index(drop=True)
    return df


# ---------------------------------------------------------------------------
# 3. 清洗 + 聚合
# ---------------------------------------------------------------------------


def clean_and_aggregate(raw: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, dict]:
    """清洗原始流水，并生成“窗口 × 5分钟”的完整网格。"""
    stats: dict = {
        "raw_rows": int(len(raw)),
        "config_status": cfg["statuses"],
        "model_config_hash": cfg["model_config_hash"],
        "service_config_hash": cfg["service_config_hash"],
        "config_warnings": list(cfg["warnings"]),
        "lunch_profile": {
            "window": [cfg["lunch"]["start"], cfg["lunch"]["end"]],
            "total_demand_per_day": cfg["lunch"]["total_demand_per_day"],
            "release_groups": [
                {
                    "id": g["id"],
                    "release_time": g["release_time"],
                    "weight": round(float(g["weight_effective"]), 4),
                    "delay_mean_min": g["delay_mean_min"],
                    "delay_sigma_min": g["delay_sigma_min"],
                }
                for g in cfg["groups"]
            ],
            "weekend": cfg["weekend"],
        },
    }

    df = raw.copy()
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce")
    df["window_id"] = pd.to_numeric(df["window_id"], errors="coerce")
    df["amount"] = pd.to_numeric(df["amount"], errors="coerce")

    # 1) 无效时间
    bad_ts = df["ts"].isna()
    stats["bad_ts_removed"] = int(bad_ts.sum())
    df = df.loc[~bad_ts].copy()

    # 2) 重复刷卡：同一个人、同一秒、同一窗口、同一金额，只保留一条
    dup_mask = df.duplicated(subset=REQUIRED_RAW_COLUMNS, keep="first")
    stats["duplicates_removed"] = int(dup_mask.sum())
    df = df.loc[~dup_mask].copy()

    # 3) 退费 / 零金额：金额 <= 0 的流水不计入就餐人数
    refund_mask = df["amount"] <= 0
    stats["refunds_removed"] = int(refund_mask.sum())
    df = df.loc[~refund_mask].copy()

    # 4) 非法窗口号
    bad_window = ~df["window_id"].isin(WINDOW_IDS)
    stats["bad_window_removed"] = int(bad_window.sum())
    df = df.loc[~bad_window].copy()

    # 5) 非法卡号
    bad_card = df["card_hash"].isna() | (df["card_hash"].astype(str).str.len() == 0)
    stats["bad_card_removed"] = int(bad_card.sum())
    df = df.loc[~bad_card].copy()

    df["window_id"] = df["window_id"].astype(int)
    stats["clean_rows"] = int(len(df))
    if df.empty:
        raise SystemExit("清洗后没有任何有效流水，请检查原始数据。")

    # ---- 按 5 分钟聚合 ----
    df["bucket"] = df["ts"].dt.floor("5min")
    agg = (
        df.groupby(["window_id", "bucket"], as_index=False)
        .agg(
            people=("card_hash", "size"),
            unique_cards=("card_hash", "nunique"),
            amount_sum=("amount", "sum"),
        )
        .rename(columns={"bucket": "ts"})
    )

    # ---- 补齐完整网格：60 天 × 288 桶/天 × 6 窗口 ----
    start_day = df["ts"].min().normalize()
    end_day = df["ts"].max().normalize()
    all_buckets = pd.date_range(
        start_day,
        end_day + pd.Timedelta(days=1),
        freq="5min",
        inclusive="left",
    )
    grid = pd.MultiIndex.from_product(
        [WINDOW_IDS, all_buckets], names=["window_id", "ts"]
    ).to_frame(index=False)

    out = grid.merge(agg, on=["window_id", "ts"], how="left")
    out["people"] = out["people"].fillna(0).astype(int)
    out["unique_cards"] = out["unique_cards"].fillna(0).astype(int)
    out["amount_sum"] = out["amount_sum"].fillna(0.0).round(1)
    out = out.sort_values(["ts", "window_id"]).reset_index(drop=True)

    # ---- 校验：桶内人数之和必须等于清洗后的流水条数 ----
    people_sum = int(out["people"].sum())
    if people_sum != stats["clean_rows"]:
        raise AssertionError(
            f"聚合校验失败：桶内人数之和={people_sum}，有效流水={stats['clean_rows']}"
        )

    stats["days"] = int((end_day - start_day).days + 1)
    stats["buckets"] = int(len(all_buckets))
    stats["rows_5min"] = int(len(out))
    stats["people_sum"] = people_sum
    stats["sum_check"] = "OK"
    stats["date_range"] = [
        start_day.strftime("%Y-%m-%d"),
        end_day.strftime("%Y-%m-%d"),
    ]

    # ---- 描述性统计，方便肉眼检查 ----
    df["meal"] = df["ts"].map(lambda ts: meal_of_timestamp(ts, cfg["meals"]))
    meal_counts = df.groupby("meal", sort=False).size().to_dict()
    stats["meal_records"] = {k: int(v) for k, v in meal_counts.items()}

    by_ts = out.groupby("ts")["people"].sum()
    peak_ts = by_ts.idxmax()
    stats["peak_bucket"] = {
        "ts": peak_ts.strftime("%Y-%m-%d %H:%M"),
        "people": int(by_ts.max()),
    }
    stats["window_totals"] = {
        str(wid): int(out.loc[out["window_id"] == wid, "people"].sum())
        for wid in WINDOW_IDS
    }

    # 午餐时段（11:20-13:10）每窗口平均每 5 分钟人数；周末停供，单列工作日口径
    minute_of_day = out["ts"].dt.hour * 60 + out["ts"].dt.minute
    lunch_mask = (minute_of_day >= cfg["lunch"]["start_min"]) & (
        minute_of_day < cfg["lunch"]["end_min"]
    )
    lunch = out.loc[lunch_mask]
    lunch_weekday = lunch.loc[lunch["ts"].dt.day_of_week < 5]
    stats["lunch_peak_window_mean"] = {
        str(wid): round(
            float(lunch.loc[lunch["window_id"] == wid, "people"].mean()), 2
        )
        for wid in WINDOW_IDS
    }
    stats["lunch_peak_window_mean_weekday"] = {
        str(wid): round(
            float(lunch_weekday.loc[lunch_weekday["window_id"] == wid, "people"].mean()),
            2,
        )
        for wid in WINDOW_IDS
    }

    # 午餐日总量（用于检查“午餐仍明显高于早/晚”）
    lunch_daily = lunch.groupby(lunch["ts"].dt.normalize())["people"].sum()
    lunch_daily_weekday = lunch_weekday.groupby(
        lunch_weekday["ts"].dt.normalize()
    )["people"].sum()
    stats["lunch_daily_total_mean"] = (
        round(float(lunch_daily.mean()), 2) if len(lunch_daily) else 0.0
    )
    stats["lunch_daily_total_mean_weekday"] = (
        round(float(lunch_daily_weekday.mean()), 2)
        if len(lunch_daily_weekday)
        else 0.0
    )

    # 工作日午餐 5 分钟曲线 + 局部峰（验收“三个峰”用）
    # 先按「日期 × 时段」把 6 个窗口求和，再对工作日取平均：
    if lunch_weekday.empty:
        stats["lunch_curve_weekday"] = {}
        stats["lunch_local_peaks"] = []
        return out, stats
    bucket_totals = (
        lunch_weekday.assign(
            tod=lunch_weekday["ts"].dt.strftime("%H:%M"),
            date=lunch_weekday["ts"].dt.normalize(),
        )
        .groupby(["date", "tod"])["people"]
        .sum()
    )
    curve = bucket_totals.groupby("tod").mean().sort_index()
    stats["lunch_curve_weekday"] = {
        str(ts): round(float(value), 3) for ts, value in curve.items()
    }
    stats["lunch_curve_weekday_note"] = (
        "6 个窗口合计、仅工作日、按日期平均；单位：人/5min；"
        "键为桶开始时刻，与 traffic_5min.csv 的 ts 口径一致。"
    )
    local_peaks = []
    values = curve.to_numpy()
    labels = list(curve.index)
    for i in range(1, len(values) - 1):
        if values[i] > 0 and values[i] >= values[i - 1] and values[i] >= values[i + 1]:
            local_peaks.append(
                {"ts": labels[i], "people": round(float(values[i]), 3)}
            )
    stats["lunch_local_peaks"] = local_peaks

    # 峰值那一个桶的窗口分布
    peak_rows = out.loc[out["ts"] == peak_ts]
    stats["peak_window_people"] = {
        str(int(r.window_id)): int(r.people) for r in peak_rows.itertuples()
    }

    return out, stats


# ---------------------------------------------------------------------------
# 4. 主流程
# ---------------------------------------------------------------------------


def main() -> None:
    parser = argparse.ArgumentParser(description="生成并清洗食堂刷卡流水")
    parser.add_argument("--days", type=int, default=60, help="生成天数，默认 60")
    parser.add_argument(
        "--end-date",
        type=str,
        default="2026-11-27",
        help="最后一天日期（含），默认 2026-11-27",
    )
    parser.add_argument("--seed", type=int, default=20261127, help="随机种子")
    parser.add_argument(
        "--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="输出目录"
    )
    parser.add_argument("--windows-config", type=Path, default=None)
    parser.add_argument("--grades-config", type=Path, default=None)
    args = parser.parse_args()

    if args.days < 1:
        raise SystemExit("--days 必须 >= 1")

    try:
        cfg = load_configs(
            args.windows_config, args.grades_config, require_ready=False
        )
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc
    if cfg["lunch"]["overflow_policy"] == "unset":
        raise SystemExit(
            "lunch.overflow_policy=unset：先确认 12:30 组是延长还是截断，再生成数据。"
        )

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    end_date = pd.Timestamp(args.end_date).normalize()

    print_section("① 生成模拟刷卡流水")
    print(f"  配置：{cfg['paths']['windows']}")
    print(f"        {cfg['paths']['grades']}")
    print(
        f"  午餐：{cfg['lunch']['start']}–{cfg['lunch']['end']}，"
        f"三组 release={[g['release_time'] for g in cfg['groups']]}"
    )
    print(
        f"  周末供餐：{cfg['weekend']}（当前 demo 全关）"
    )
    for warning in cfg["warnings"]:
        print(f"  ⚠ {warning}")
    raw = generate_raw(args.days, end_date, args.seed, cfg)
    raw_path = out_dir / "traffic_raw.csv"
    raw_to_save = raw.copy()
    raw_to_save["ts"] = raw_to_save["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    raw_to_save.to_csv(raw_path, index=False, encoding="utf-8-sig")
    print(f"  写入 {raw_path}")
    print(f"  记录数：{len(raw):,} 条")
    print(f"  时间范围：{raw['ts'].min()} ~ {raw['ts'].max()}")
    print(f"  字段：{', '.join(raw.columns)}")

    print_section("② 清洗原始流水")
    df5, stats = clean_and_aggregate(raw, cfg)
    print(f"  原始记录          ：{stats['raw_rows']:,}")
    print(f"  重复刷卡（剔除）  ：{stats['duplicates_removed']:,}")
    print(f"  退费/负金额（剔除）：{stats['refunds_removed']:,}")
    print(f"  非法窗口（剔除）  ：{stats['bad_window_removed']:,}")
    print(f"  有效记录          ：{stats['clean_rows']:,}")

    print_section("③ 聚合成 5 分钟粒度")
    csv_path = out_dir / "traffic_5min.csv"
    df5_to_save = df5.copy()
    df5_to_save["ts"] = df5_to_save["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    df5_to_save.to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(f"  写入 {csv_path}")
    print(f"  行数：{len(df5):,}（{stats['days']} 天 × 288 桶 × 6 窗口）")
    print(f"  人数合计：{stats['people_sum']:,}  ✅ = 有效记录数")
    print(
        f"  最忙 5 分钟：{stats['peak_bucket']['ts']}，"
        f"6 窗口合计 {stats['peak_bucket']['people']} 人"
    )

    print("\n  各餐次有效刷卡：")
    for meal in ["早餐", "午餐", "晚餐", "其他"]:
        if meal in stats["meal_records"]:
            print(f"    {meal}：{stats['meal_records'][meal]:,} 条")

    print("\n  午高峰各窗口平均人数（每 5 分钟，周末停供）：")
    for wid in WINDOW_IDS:
        print(
            f"    {cfg['windows'][wid]['name']}："
            f"{stats['lunch_peak_window_mean'][str(wid)]:.2f} 人"
        )

    print(
        f"\n  午餐日总量：全期 {stats['lunch_daily_total_mean']:.1f} 人/天，"
        f"工作日 {stats['lunch_daily_total_mean_weekday']:.1f} 人/天"
    )
    if stats["lunch_local_peaks"]:
        peaks = "；".join(
            f"{p['ts']} {p['people']:.2f} 人"
            for p in stats["lunch_local_peaks"]
        )
        print(f"  工作日午餐局部峰：{peaks}")
    else:
        print("  工作日午餐局部峰：未检测到（请检查配置/曲线）")

    quality_path = out_dir / "data_quality.json"
    with quality_path.open("w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(f"\n  质量报告：{quality_path}")

    print_section("完成")
    print("  下一步：python 2_train_model.py")


if __name__ == "__main__":
    main()

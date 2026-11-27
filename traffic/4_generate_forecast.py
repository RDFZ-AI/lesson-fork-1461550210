#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
4_generate_forecast.py — 生成未来 30 分钟的窗口级客流/等待时间预测

流程：
    1. 读取 traffic_5min.csv（窗口 × 5 分钟人数网格）和 config/windows.json / grades.json；
    2. 读取 2_train_model.py 产出的 model.pkl（Hurdle-Ridge），校验 model_config_hash；
    3. 以“当前时刻向上取整到 5 分钟”为预测起点 origin，
       只用 ts < origin 的历史，递归预测未来 6 个 5 分钟桶；
    4. 按窗口从 config/windows.json 取 avg_service_seconds，
       调用 3_calc_wait.py 的 calculate_wait() 换算等待分钟；
    5. 输出严格 schema 的 forecast.json、调试 forecast_debug.csv，
       以及单独的 summary.json（按到达人数加权的全校平均等待）。

时间口径（很重要）：
    - 预测桶 start 为 origin, origin+5, ..., origin+25；
    - JSON 里的 ts 用“桶结束时刻” start+5，
      所以 12:00 生成时，ts 是 12:05、12:10、...、12:30（与需求示例一致）；
    - people 表示该 5 分钟桶内的到达人数。
      12:05 这个点代表 12:00–12:05；12:05 放学的第二批会体现在 12:10。

用法：
    python 4_generate_forecast.py
    python 4_generate_forecast.py --at "2026-11-27 12:00"
    python 4_generate_forecast.py --at "2026-11-27 12:00" --out output/forecast.json
    python 4_generate_forecast.py --service-sec 90   # 临时覆盖所有窗口，仅用于对照
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import pickle
from datetime import timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from config_loader import (
    ConfigError,
    load_configs,
    meal_of_minute,
    meal_progress,
    release_phase_for,
)

# ---------------------------------------------------------------------------
# 0. 路径与常量（与 1/2/3 脚本保持一致）
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA = BASE_DIR / "output" / "traffic_5min.csv"
DEFAULT_MODEL = BASE_DIR / "output" / "model.pkl"
DEFAULT_OUT = BASE_DIR / "output" / "forecast.json"

GRANULARITY_MIN = 5
HORIZON = 6

WINDOW_IDS = list(range(1, 7))

# 允许的 JSON 键，用于最后自检，防止不小心把调试字段写进正式接口
TOP_KEYS = {"generated_at", "granularity_min", "horizon", "windows"}
WINDOW_KEYS = {"id", "name", "points"}
POINT_KEYS = {"ts", "people", "wait_min", "level", "confidence"}
SUMMARY_TOP_KEYS = {
    "generated_at",
    "granularity_min",
    "horizon",
    "method",
    "points",
    "overall",
}
SUMMARY_POINT_KEYS = {
    "ts",
    "people_total",
    "weighted_wait_min",
    "max_wait_min",
    "congested_windows",
}
SUMMARY_OVERALL_KEYS = {"people_total", "weighted_wait_min", "max_wait_min"}


# ---------------------------------------------------------------------------
# 1. 加载依赖脚本/数据/模型
# ---------------------------------------------------------------------------
def load_wait_module():
    """
    3_calc_wait.py 以数字开头，不能直接 import；
    用 importlib 按文件路径加载，保证两个脚本用的是同一份公式。
    """
    path = BASE_DIR / "3_calc_wait.py"
    if not path.exists():
        raise SystemExit(f"找不到 {path}，请先写好 3_calc_wait.py")
    spec = importlib.util.spec_from_file_location("calc_wait", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"无法加载 {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not hasattr(module, "calculate_wait"):
        raise SystemExit(f"{path} 里没有 calculate_wait 函数")
    return module


def load_raw(path: Path) -> pd.DataFrame:
    """读取 5 分钟聚合表，只保留预测需要的列并做基础校验。"""
    if not path.exists():
        raise SystemExit(
            f"找不到 {path}\n请先运行：python 1_generate_data.py"
        )
    df = pd.read_csv(path, parse_dates=["ts"])
    required = {"window_id", "ts", "people"}
    missing = required - set(df.columns)
    if missing:
        raise SystemExit(f"{path} 缺少字段：{sorted(missing)}")

    df["window_id"] = df["window_id"].astype(int)
    df["people"] = pd.to_numeric(df["people"], errors="coerce").fillna(0.0)
    df["ts"] = pd.to_datetime(df["ts"])
    df = df[df["window_id"].isin(WINDOW_IDS)].copy()
    df = df.sort_values(["window_id", "ts"]).reset_index(drop=True)
    if df.empty:
        raise SystemExit(f"{path} 没有 1~6 号窗口的数据")
    return df


def load_model(path: Path) -> dict[str, Any]:
    """读取 model.pkl，并检查关键字段，避免拿到旧版/损坏模型。"""
    if not path.exists():
        raise SystemExit(
            f"找不到 {path}\n请先运行：python 2_train_model.py"
        )
    with path.open("rb") as f:
        model = pickle.load(f)
    required = {
        "feature_names",
        "numeric_features",
        "categorical_specs",
        "stage1",
        "stage2",
        "config",
    }
    missing = required - set(model)
    if missing:
        raise SystemExit(
            f"{path} 缺少字段：{sorted(missing)}；"
            "这是旧版模型，请重新运行 2_train_model.py"
        )
    if model.get("model_type") != "hurdle_ridge_numpy":
        raise SystemExit(
            f"{path} 的 model_type={model.get('model_type')!r}，"
            "本脚本需要 Hurdle-Ridge 模型，请重新运行 2_train_model.py"
        )
    return model


# ---------------------------------------------------------------------------
# 2. 确定预测起点
# ---------------------------------------------------------------------------
def resolve_origin(raw: pd.DataFrame, at: str | None) -> pd.Timestamp:
    """
    origin = 预测起点的桶开始时刻（对齐到 5 分钟）。

    - 显式 --at：按给定时间向上取整到 5 分钟；
    - 不传 --at：用当前时间向上取整；
    - 如果 now 已经超过数据末尾，回退到“最后一个桶之后”，并给出警告；
    - 显式 --at 超出数据范围则直接报错，避免悄悄改掉用户指定的时间。
    """
    min_ts = pd.Timestamp(raw["ts"].min())
    max_ts = pd.Timestamp(raw["ts"].max())

    if at:
        try:
            origin = pd.Timestamp(at)
        except Exception as exc:  # noqa: BLE001 - 把解析错误转成友好提示
            raise SystemExit(
                f"--at 解析失败：{at!r}，请用 'YYYY-MM-DD HH:MM' 格式"
            ) from exc
        if origin.tzinfo is not None:
            origin = origin.tz_localize(None)
        origin = origin.ceil(f"{GRANULARITY_MIN}min")
        if origin > max_ts + pd.Timedelta(minutes=GRANULARITY_MIN):
            raise SystemExit(
                f"--at={origin:%Y-%m-%d %H:%M} 超出历史数据范围"
                f"（数据最后时刻 {max_ts:%Y-%m-%d %H:%M}）。\n"
                "请把 --at 调到数据范围内，或重新运行 1_generate_data.py。"
            )
    else:
        origin = pd.Timestamp.now()
        if origin.tzinfo is not None:
            origin = origin.tz_localize(None)
        origin = origin.ceil(f"{GRANULARITY_MIN}min")
        if origin > max_ts + pd.Timedelta(minutes=GRANULARITY_MIN):
            # 数据是历史快照时，允许“接着最后一天往后预测”，但要明确告知
            origin = max_ts + pd.Timedelta(minutes=GRANULARITY_MIN)
            print(
                f"⚠ 当前时间已超过数据末尾（{max_ts:%Y-%m-%d %H:%M}），"
                f"origin 自动回退到 {origin:%Y-%m-%d %H:%M}"
            )

    if origin <= min_ts:
        raise SystemExit(
            f"预测起点 {origin:%Y-%m-%d %H:%M} 必须晚于数据起点 "
            f"{min_ts:%Y-%m-%d %H:%M}"
        )
    if origin - pd.Timedelta(minutes=GRANULARITY_MIN) < min_ts:
        raise SystemExit("历史数据不足 1 个 5 分钟桶，无法构造滞后特征")
    return origin


# ---------------------------------------------------------------------------
# 3. 构造历史序列与“同窗口同星期同时段”查找表
# ---------------------------------------------------------------------------
def prepare_history(
    raw: pd.DataFrame,
    origin: pd.Timestamp,
) -> tuple[dict[int, pd.Series], dict[tuple[int, int, int], list[float]]]:
    """
    只保留 ts < origin 的历史，构造：
      - series_by_window：每个窗口从数据起点到 origin-5min 的连续 5 分钟序列，
        再向后拼接 6 个未来桶（先填 NaN，预测一个填一个）；
      - baseline_lookup：(窗口, 星期, 时段) -> 按日期排序的历史人数列表，
        用于取“过去 4 周均值”。

    注意：未来桶的 NaN 绝不会进入 lag/rolling 计算，因为每次只切到
    “当前桶开始时刻 - 5 分钟”为止。
    """
    hist = raw[raw["ts"] < origin].copy()
    if hist.empty:
        raise SystemExit("origin 之前没有历史数据，无法预测")

    dup = hist.duplicated(["window_id", "ts"]).sum()
    if dup:
        raise SystemExit(f"历史数据里有 {dup} 条重复的 (窗口, 时间) 记录")

    series_by_window: dict[int, pd.Series] = {}
    future_index = pd.date_range(
        start=origin,
        periods=HORIZON,
        freq=f"{GRANULARITY_MIN}min",
    )

    for wid in WINDOW_IDS:
        sub = hist[hist["window_id"] == wid]
        if sub.empty:
            raise SystemExit(f"窗口 {wid} 在 origin 之前没有历史数据")

        start = pd.Timestamp(sub["ts"].min())
        end = origin - pd.Timedelta(minutes=GRANULARITY_MIN)
        full_index = pd.date_range(
            start=start, end=end, freq=f"{GRANULARITY_MIN}min"
        )
        series = (
            sub.set_index("ts")["people"]
            .astype(float)
            .reindex(full_index)
        )
        missing = int(series.isna().sum())
        if missing:
            print(
                f"⚠ 窗口 {wid} 的历史网格缺 {missing} 个桶，已按 0 人补齐"
            )
            series = series.fillna(0.0)
        series.name = "people"

        # 未来 6 个桶先占位为 NaN；预测完一个写一个
        future = pd.Series(
            np.nan, index=future_index, name="people", dtype=float
        )
        series_by_window[wid] = pd.concat([series, future])

    # 基线查找表：只基于历史，避免把未来值混进来
    base = hist[["window_id", "ts", "people"]].copy()
    base["weekday"] = base["ts"].dt.day_of_week.astype(int)
    base["slot"] = (
        base["ts"].dt.hour.astype(int) * 12
        + base["ts"].dt.minute.astype(int) // GRANULARITY_MIN
    )
    baseline_lookup: dict[tuple[int, int, int], list[float]] = {}
    for (wid, weekday, slot), sub in base.groupby(
        ["window_id", "weekday", "slot"], sort=False
    ):
        baseline_lookup[(int(wid), int(weekday), int(slot))] = (
            sub.sort_values("ts")["people"].astype(float).tolist()
        )
    return series_by_window, baseline_lookup


# ---------------------------------------------------------------------------
# 4. 构造单条未来样本的特征（必须与 2_train_model.py 完全一致）
# ---------------------------------------------------------------------------
def baseline_4w(
    lookup: dict[tuple[int, int, int], list[float]],
    wid: int,
    weekday: int,
    slot: int,
) -> float:
    """同窗口、同星期、同时段，最近 4 周的平均人数；不足 4 周用已有周数。"""
    values = lookup.get((wid, weekday, slot))
    if not values:
        return 0.0
    recent = values[-4:]
    return float(sum(recent) / len(recent))


def build_feature_row(
    wid: int,
    bucket_start: pd.Timestamp,
    series: pd.Series,
    lookup: dict[tuple[int, int, int], list[float]],
    cfg: dict,
) -> tuple[dict[str, Any], float]:
    """
    为一个“未来 5 分钟桶”构造特征行。

    关键点：
      - lag_1/2/3/6 和 rolling 用“当前桶之前”的历史 + 已预测值；
      - lag_288 / lag_2016 必须按时间戳精确取“昨天/上周同一时刻”，
        不能简单用 past.iloc[-288]，否则会差一个桶（11:55 vs 12:00）；
      - baseline_4w 只查历史查找表，不包含预测值；
      - release_phase/minutes_since_release/window_category 只进 debug，
        不进模型（最终模型消融后仍用 base 378 维）。
    """
    ts = pd.Timestamp(bucket_start)
    weekday = int(ts.day_of_week)
    hour = int(ts.hour)
    minute_idx = int(ts.minute // GRANULARITY_MIN)
    slot = hour * 12 + minute_idx

    minutes = hour * 60 + int(ts.minute)
    meal = meal_of_minute(minutes, cfg["meals"])
    progress = meal_progress(minutes, cfg["meals"])
    release_phase, minutes_since_release = release_phase_for(
        minutes,
        cfg["lunch"],
        cfg["groups"],
        weekday=weekday,
        weekend=cfg["weekend"],
    )

    is_weekend = int(weekday >= 5)
    window_meal = f"{wid}|{meal}"
    window_category = cfg["windows"][wid]["category"]

    base_value = baseline_4w(lookup, wid, weekday, slot)

    # 只切到“当前桶开始 - 5 分钟”，未来占位 NaN 不会进来
    past = series.loc[: ts - pd.Timedelta(minutes=GRANULARITY_MIN)]

    def prev_lag(n: int) -> float:
        """过去第 n 个桶；历史不足时用 baseline 兜底（与训练脚本一致）。"""
        if len(past) >= n:
            return float(past.iloc[-n])
        return base_value

    def value_at(when: pd.Timestamp) -> float:
        """按时间戳精确取值；缺失时用 baseline 兜底。"""
        if when not in series.index:
            return base_value
        value = series.loc[when]
        if pd.isna(value):
            return base_value
        return float(value)

    def roll_mean(n: int) -> float:
        """过去 n 个桶的均值；历史不足时用已有桶（训练时 min_periods=1）。"""
        if len(past) == 0:
            return base_value
        return float(past.iloc[-n:].mean())

    row: dict[str, Any] = {
        "window_id": wid,
        "hour": hour,
        "minute_idx": minute_idx,
        "slot": slot,
        "weekday": weekday,
        "meal": meal,
        "is_weekend": is_weekend,
        "window_meal": window_meal,
        "lag_1": prev_lag(1),
        "lag_2": prev_lag(2),
        "lag_3": prev_lag(3),
        "lag_6": prev_lag(6),
        # 精确按时间戳取，避免 288 个“已知桶”与“24 小时”错位
        "lag_288": value_at(ts - pd.Timedelta(days=1)),
        "lag_2016": value_at(ts - pd.Timedelta(days=7)),
        "roll_mean_3": roll_mean(3),
        "roll_mean_6": roll_mean(6),
        "roll_mean_12": roll_mean(12),
        "baseline_4w": base_value,
        "meal_progress": progress,
        "release_phase": release_phase,
        "minutes_since_release": minutes_since_release,
        "window_category": window_category,
    }
    return row, base_value


# ---------------------------------------------------------------------------
# 5. 模型推理
# ---------------------------------------------------------------------------
def build_design_vector(model: dict[str, Any], row: dict[str, Any]) -> np.ndarray:
    """
    按 model.pkl 里保存的 categorical_specs / numeric_features 顺序拼 one-hot。
    同时校验特征名与训练时完全一致，防止脚本与模型口径漂移。
    """
    values: list[float] = []
    names: list[str] = []

    for col, categories in model["categorical_specs"]:
        current = row[col]
        for cat in categories:
            values.append(1.0 if current == cat else 0.0)
            names.append(f"{col}={cat}")

    for col in model["numeric_features"]:
        values.append(float(row[col]))
        names.append(col)

    if names != list(model["feature_names"]):
        raise SystemExit(
            "特征顺序与 model.pkl 不一致，请检查 2_train_model.py 与 "
            "4_generate_forecast.py 的特征定义"
        )
    return np.asarray(values, dtype=float).reshape(1, -1)


def predict_hurdle(
    model: dict[str, Any],
    x: np.ndarray,
) -> tuple[float, float, float]:
    """
    返回 (期望人数, P(人数>0), 正样本条件均值)。
    Hurdle：E[y] = P(y>0) * E[y | y>0]。
    """
    stage1 = model["stage1"]
    stage2 = model["stage2"]

    mean1 = np.asarray(stage1["feature_mean"], dtype=float)
    std1 = np.asarray(stage1["feature_std"], dtype=float)
    x1 = (x - mean1) / std1
    coef1 = np.asarray(stage1["coef"], dtype=float)
    z = float((coef1[0] + x1 @ coef1[1:]).item())
    z = float(np.clip(z, -30.0, 30.0))
    p_positive = 1.0 / (1.0 + np.exp(-z))

    mean2 = np.asarray(stage2["feature_mean"], dtype=float)
    std2 = np.asarray(stage2["feature_std"], dtype=float)
    x2 = (x - mean2) / std2
    coef2 = np.asarray(stage2["coef"], dtype=float)
    positive_count = float((x2 @ coef2).item() + float(stage2["intercept"]))
    positive_count = max(0.0, positive_count)

    expected = float(p_positive * positive_count)
    return expected, float(p_positive), positive_count


# ---------------------------------------------------------------------------
# 6. 生成预测
# ---------------------------------------------------------------------------
def generate_forecast(
    model: dict[str, Any],
    wait_module: Any,
    series_by_window: dict[int, pd.Series],
    lookup: dict[tuple[int, int, int], list[float]],
    origin: pd.Timestamp,
    cfg: dict,
    service_by_window: dict[int, float],
) -> tuple[dict[str, Any], pd.DataFrame]:
    """逐窗口、逐桶递归预测，返回严格 schema 的 dict 和调试表。"""
    windows: list[dict[str, Any]] = []
    debug_rows: list[dict[str, Any]] = []

    for wid in WINDOW_IDS:
        series = series_by_window[wid]
        service_seconds = float(service_by_window[wid])
        points: list[dict[str, Any]] = []

        for step in range(HORIZON):
            bucket_start = origin + pd.Timedelta(
                minutes=GRANULARITY_MIN * step
            )
            row, base_value = build_feature_row(
                wid, bucket_start, series, lookup, cfg
            )
            x = build_design_vector(model, row)
            expected, p_positive, positive_count = predict_hurdle(model, x)

            # JSON 的 people 用整数；先四舍五入，再保证非负
            people = max(0, int(round(expected)))
            wait_result = wait_module.calculate_wait(people, service_seconds)

            # 置信度是启发式：随预测步长递减；基线缺失时再降一点
            confidence = 0.90 - 0.02 * step
            if base_value <= 0:
                confidence -= 0.03
            confidence = round(max(0.50, min(0.95, confidence)), 2)

            ts_label = (
                bucket_start + pd.Timedelta(minutes=GRANULARITY_MIN)
            ).strftime("%H:%M")

            points.append(
                {
                    "ts": ts_label,
                    "people": people,
                    "wait_min": round(wait_result.wait_min, 1),
                    "level": wait_result.level,
                    "confidence": confidence,
                }
            )

            debug_rows.append(
                {
                    "window_id": wid,
                    "bucket_start": bucket_start.strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "ts_label": ts_label,
                    "people": people,
                    "expected_people": round(expected, 3),
                    "p_positive": round(p_positive, 4),
                    "positive_count": round(positive_count, 3),
                    "service_sec": round(service_seconds, 1),
                    "capacity_per_5min": round(
                        float(wait_module.capacity_per_5min(service_seconds)), 3
                    ),
                    "rho": round(wait_result.rho, 4),
                    "wait_min": round(wait_result.wait_min, 1),
                    "level": wait_result.level,
                    "capped": int(wait_result.capped),
                    "release_phase": row["release_phase"],
                    "minutes_since_release": row["minutes_since_release"],
                    "window_category": row["window_category"],
                    "baseline_4w": round(base_value, 3),
                    "lag_1": round(float(row["lag_1"]), 3),
                    "lag_288": round(float(row["lag_288"]), 3),
                    "lag_2016": round(float(row["lag_2016"]), 3),
                    "confidence": confidence,
                }
            )

            # 把本轮预测写回序列，供下一轮的 lag/rolling 使用
            series.loc[bucket_start] = float(people)

        windows.append(
            {
                "id": str(wid),
                "name": cfg["windows"][wid]["name"],
                "points": points,
            }
        )

    payload = {
        "generated_at": origin.strftime("%Y-%m-%d %H:%M:%S"),
        "granularity_min": GRANULARITY_MIN,
        "horizon": HORIZON,
        "windows": windows,
    }
    return payload, pd.DataFrame(debug_rows)


# ---------------------------------------------------------------------------
# 7. 严格自检
# ---------------------------------------------------------------------------
def validate_forecast(
    payload: dict[str, Any],
    wait_module: Any,
    origin: pd.Timestamp,
    cfg: dict,
    service_by_window: dict[int, float],
) -> None:
    """
    对照任务书 B15 逐项自检：
      - 顶层/窗口/点位的键严格符合 schema；
      - 6 个窗口 × 6 个桶；
      - ts 必须是 origin+5, ..., origin+30 的桶结束时刻；
      - people 非负整数；wait_min 用「该窗口的 service_sec」复算一致；
      - level 合法且与等待时间匹配；
      - 同窗口内人数↑等待不↓；同人数下慢窗口等待≥快窗口。
    """
    errors: list[str] = []

    if set(payload) != TOP_KEYS:
        errors.append(f"顶层键不对：{sorted(payload)}")
    if payload.get("granularity_min") != GRANULARITY_MIN:
        errors.append("granularity_min 必须是 5")
    if payload.get("horizon") != HORIZON:
        errors.append("horizon 必须是 6")
    if payload.get("generated_at") != origin.strftime("%Y-%m-%d %H:%M:%S"):
        errors.append("generated_at 与 origin 不一致")

    windows = payload.get("windows", [])
    if len(windows) != len(WINDOW_IDS):
        errors.append(f"窗口数应为 6，实际 {len(windows)}")

    expected_labels = [
        (origin + pd.Timedelta(minutes=GRANULARITY_MIN * (i + 1))).strftime(
            "%H:%M"
        )
        for i in range(HORIZON)
    ]

    for idx, window in enumerate(windows):
        wid = WINDOW_IDS[idx]
        if set(window) != WINDOW_KEYS:
            errors.append(f"窗口 {wid} 的键不对：{sorted(window)}")
            continue
        if window.get("id") != str(wid):
            errors.append(f"第 {idx + 1} 个窗口 id 应为 {wid}")
        if window.get("name") != cfg["windows"][wid]["name"]:
            errors.append(f"窗口 {wid} 的 name 不对")
        points = window.get("points", [])
        if len(points) != HORIZON:
            errors.append(f"窗口 {wid} 点位数应为 6，实际 {len(points)}")
            continue
        if [p.get("ts") for p in points] != expected_labels:
            errors.append(
                f"窗口 {wid} 的 ts 序列不对："
                f"{[p.get('ts') for p in points]} != {expected_labels}"
            )

        for point in points:
            if set(point) != POINT_KEYS:
                errors.append(
                    f"窗口 {wid} 点位键不对：{sorted(point)}"
                )
                continue
            people = point.get("people")
            if not isinstance(people, int) or people < 0:
                errors.append(
                    f"窗口 {wid} {point.get('ts')} people 必须是非负整数"
                )
                continue
            if not (0.0 <= float(point.get("confidence", -1)) <= 1.0):
                errors.append(
                    f"窗口 {wid} {point.get('ts')} confidence 越界"
                )
            expected = wait_module.calculate_wait(
                people, float(service_by_window[wid])
            )
            if abs(float(point["wait_min"]) - expected.wait_min) > 0.051:
                errors.append(
                    f"窗口 {wid} {point['ts']} wait_min="
                    f"{point['wait_min']} 与公式复算 {expected.wait_min} 不一致"
                )
            if point.get("level") != expected.level:
                errors.append(
                    f"窗口 {wid} {point['ts']} level="
                    f"{point.get('level')} 应为 {expected.level}"
                )

    # B15 改造：各窗口 service_sec 不同后，不能再跨窗口按 people 排序比较。
    # 1) 同窗口内：people 越多，wait 不应越短
    for idx, window in enumerate(windows):
        wid = WINDOW_IDS[idx]
        pairs = sorted(
            (p["people"], p["wait_min"]) for p in window["points"]
        )
        waits = [wait for _, wait in pairs]
        if waits != sorted(waits):
            errors.append(
                f"窗口 {wid} 的等待时间与人数不单调：{pairs}"
            )

    # 2) 同一时刻、相同 people：service 越慢，wait 不应更短
    for i in range(HORIZON):
        for a in range(len(windows)):
            for b in range(a + 1, len(windows)):
                wid_a = WINDOW_IDS[a]
                wid_b = WINDOW_IDS[b]
                pa = windows[a]["points"][i]
                pb = windows[b]["points"][i]
                if pa["people"] != pb["people"]:
                    continue
                sa = float(service_by_window[wid_a])
                sb = float(service_by_window[wid_b])
                if sa >= sb and pa["wait_min"] < pb["wait_min"] - 0.051:
                    errors.append(
                        f"{pa['ts']} 同为 {pa['people']} 人：慢窗口 {wid_a}"
                        f"({sa:g}s) wait={pa['wait_min']} < 快窗口 {wid_b}"
                        f"({sb:g}s) wait={pb['wait_min']}"
                    )
                if sb >= sa and pb["wait_min"] < pa["wait_min"] - 0.051:
                    errors.append(
                        f"{pb['ts']} 同为 {pb['people']} 人：慢窗口 {wid_b}"
                        f"({sb:g}s) wait={pb['wait_min']} < 快窗口 {wid_a}"
                        f"({sa:g}s) wait={pa['wait_min']}"
                    )

    if errors:
        print("❌ forecast.json 自检失败：")
        for err in errors:
            print(f"  - {err}")
        raise SystemExit(1)
    print(
        "✅ 自检通过：6 窗口 × 6 桶，时间递增，人数非负，"
        "等待时间按窗口 service_sec 复算一致，慢窗口≥快窗口"
    )


# ---------------------------------------------------------------------------
# 8. 汇总指标（单独文件，不改 forecast.json 严格 schema）
# ---------------------------------------------------------------------------
def build_summary(
    payload: dict[str, Any],
    origin: pd.Timestamp,
) -> dict[str, Any]:
    """
    按到达人数加权的全校平均等待：

        weighted_wait_min(t) = Σ_w people_w(t) × wait_w(t) / Σ_w people_w(t)

    只改汇总口径，不改每个窗口的 wait；单独写 summary.json，
    forecast.json 仍保持严格 5 字段。
    """
    points: list[dict[str, Any]] = []
    all_people = 0
    all_wait_num = 0.0
    all_max_wait = 0.0

    for i in range(HORIZON):
        rows = [window["points"][i] for window in payload["windows"]]
        total_people = int(sum(int(p["people"]) for p in rows))
        wait_numerator = sum(
            int(p["people"]) * float(p["wait_min"]) for p in rows
        )
        weighted_wait = (
            wait_numerator / total_people if total_people > 0 else 0.0
        )
        max_wait = max(float(p["wait_min"]) for p in rows)
        congested = sum(1 for p in rows if p["level"] == "congested")

        points.append(
            {
                "ts": rows[0]["ts"],
                "people_total": total_people,
                "weighted_wait_min": round(weighted_wait, 1),
                "max_wait_min": round(max_wait, 1),
                "congested_windows": int(congested),
            }
        )
        all_people += total_people
        all_wait_num += wait_numerator
        all_max_wait = max(all_max_wait, max_wait)

    overall_wait = all_wait_num / all_people if all_people > 0 else 0.0
    return {
        "generated_at": origin.strftime("%Y-%m-%d %H:%M:%S"),
        "granularity_min": GRANULARITY_MIN,
        "horizon": HORIZON,
        "method": "people_weighted_mean_wait",
        "points": points,
        "overall": {
            "people_total": int(all_people),
            "weighted_wait_min": round(overall_wait, 1),
            "max_wait_min": round(all_max_wait, 1),
        },
    }


def validate_summary(
    summary: dict[str, Any],
    payload: dict[str, Any],
) -> None:
    """校验 summary.json 的键、时间、人数合计和加权等待复算。"""
    errors: list[str] = []

    if set(summary) != SUMMARY_TOP_KEYS:
        errors.append(f"summary 顶层键不对：{sorted(summary)}")
    if summary.get("method") != "people_weighted_mean_wait":
        errors.append("summary.method 必须是 people_weighted_mean_wait")
    if summary.get("generated_at") != payload.get("generated_at"):
        errors.append("summary.generated_at 与 forecast 不一致")

    points = summary.get("points", [])
    if len(points) != HORIZON:
        errors.append(f"summary 点位数应为 6，实际 {len(points)}")

    expected_labels = [
        p["ts"] for p in payload["windows"][0]["points"]
    ]
    if [p.get("ts") for p in points] != expected_labels:
        errors.append(
            f"summary.ts 序列不对：{[p.get('ts') for p in points]} != {expected_labels}"
        )

    total_people = 0
    total_wait_num = 0.0
    max_wait = 0.0
    for i, point in enumerate(points):
        if set(point) != SUMMARY_POINT_KEYS:
            errors.append(
                f"summary 第 {i + 1} 个点位键不对：{sorted(point)}"
            )
            continue
        rows = [window["points"][i] for window in payload["windows"]]
        expected_people = sum(int(p["people"]) for p in rows)
        expected_wait = (
            sum(int(p["people"]) * float(p["wait_min"]) for p in rows)
            / expected_people
            if expected_people > 0
            else 0.0
        )
        expected_max = max(float(p["wait_min"]) for p in rows)
        expected_congested = sum(
            1 for p in rows if p["level"] == "congested"
        )
        if point.get("people_total") != expected_people:
            errors.append(
                f"summary {point.get('ts')} people_total 不对："
                f"{point.get('people_total')} != {expected_people}"
            )
        if abs(float(point.get("weighted_wait_min", -1)) - expected_wait) > 0.051:
            errors.append(
                f"summary {point.get('ts')} weighted_wait_min 复算不一致"
            )
        if abs(float(point.get("max_wait_min", -1)) - expected_max) > 0.051:
            errors.append(
                f"summary {point.get('ts')} max_wait_min 复算不一致"
            )
        if point.get("congested_windows") != expected_congested:
            errors.append(
                f"summary {point.get('ts')} congested_windows 不对"
            )
        total_people += expected_people
        total_wait_num += sum(
            int(p["people"]) * float(p["wait_min"]) for p in rows
        )
        max_wait = max(max_wait, expected_max)

    overall = summary.get("overall", {})
    if set(overall) != SUMMARY_OVERALL_KEYS:
        errors.append(f"summary.overall 键不对：{sorted(overall)}")
    else:
        expected_overall = total_wait_num / total_people if total_people else 0.0
        if overall.get("people_total") != total_people:
            errors.append("summary.overall people_total 不对")
        if abs(float(overall.get("weighted_wait_min", -1)) - expected_overall) > 0.051:
            errors.append("summary.overall weighted_wait_min 复算不一致")
        if abs(float(overall.get("max_wait_min", -1)) - max_wait) > 0.051:
            errors.append("summary.overall max_wait_min 复算不一致")

    if errors:
        print("❌ summary.json 自检失败：")
        for err in errors:
            print(f"  - {err}")
        raise SystemExit(1)
    print("✅ summary.json 自检通过：6 个桶，人数合计/加权等待可复算")


# ---------------------------------------------------------------------------
# 9. 打印摘要 + 主入口
# ---------------------------------------------------------------------------
def print_summary(
    payload: dict[str, Any],
    out_path: Path,
    debug_path: Path,
    summary: dict[str, Any],
    summary_path: Path,
    service_by_window: dict[int, float],
) -> None:
    """在终端打印一张紧凑表，方便一眼看出哪个窗口会堵。"""
    print("=" * 78)
    print(
        f"未来 30 分钟客流预测（{payload['generated_at']} 起，"
        f"{payload['horizon']} 个 5 分钟桶）"
    )
    print("=" * 78)

    services = "  ".join(
        f"{wid}号:{service_by_window[wid]:g}s" for wid in WINDOW_IDS
    )
    print(f"窗口服务时长：{services}")
    print("=" * 78)

    labels = [p["ts"] for p in payload["windows"][0]["points"]]
    print("人数矩阵（人/5分钟）：")
    print(f"{'窗口':<6}" + "".join(f"{label:>8}" for label in labels))
    for window in payload["windows"]:
        cells = "".join(f"{p['people']:>8d}" for p in window["points"])
        print(f"{window['name']:<6}{cells}")

    print("\n等待时间矩阵（分钟，30=封顶）：")
    print(f"{'窗口':<6}" + "".join(f"{label:>8}" for label in labels))
    for window in payload["windows"]:
        cells = "".join(f"{p['wait_min']:>8.1f}" for p in window["points"])
        print(f"{window['name']:<6}{cells}")

    print("\n按到达人数加权的全校平均等待（summary.json）：")
    print(f"{'时段':<8}" + "".join(f"{p['ts']:>8}" for p in summary["points"]))
    print(
        f"{'加权等待':<8}"
        + "".join(f"{p['weighted_wait_min']:>8.1f}" for p in summary["points"])
    )
    print(
        f"{'总人数':<8}"
        + "".join(f"{p['people_total']:>8d}" for p in summary["points"])
    )

    levels = [
        p["level"] for window in payload["windows"] for p in window["points"]
    ]
    print(
        f"\n拥挤级别统计：normal {levels.count('normal')} 个，"
        f"busy {levels.count('busy')} 个，"
        f"congested {levels.count('congested')} 个"
    )
    print(f"正式 JSON：{out_path}")
    print(f"调试明细：{debug_path}")
    print(f"加权汇总：{summary_path}")
    print("=" * 78)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="生成未来 30 分钟 6 个窗口的客流与排队等待预测"
    )
    parser.add_argument(
        "--at",
        type=str,
        default=None,
        help="预测起点，格式 'YYYY-MM-DD HH:MM'；不传则用当前时间向上取整",
    )
    parser.add_argument(
        "--data",
        type=Path,
        default=DEFAULT_DATA,
        help=f"5 分钟聚合表路径，默认 {DEFAULT_DATA}",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL,
        help=f"模型路径，默认 {DEFAULT_MODEL}",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"输出 JSON 路径，默认 {DEFAULT_OUT}",
    )
    parser.add_argument(
        "--service-sec",
        type=float,
        default=None,
        help="覆盖所有窗口的平均服务秒数；默认按 windows.json 的窗口值",
    )
    parser.add_argument("--windows-config", type=Path, default=None)
    parser.add_argument("--grades-config", type=Path, default=None)
    args = parser.parse_args()

    if args.service_sec is not None and args.service_sec <= 0:
        parser.error("--service-sec 必须大于 0")

    try:
        cfg = load_configs(
            args.windows_config, args.grades_config, require_ready=False
        )
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc
    if cfg["lunch"]["overflow_policy"] == "unset":
        raise SystemExit(
            "lunch.overflow_policy=unset：先确认 12:30 组是延长还是截断，再预测。"
        )

    raw = load_raw(args.data)
    origin = resolve_origin(raw, args.at)
    model = load_model(args.model)
    wait_module = load_wait_module()

    model_hash = model.get("config", {}).get("model_config_hash")
    if not model_hash:
        raise SystemExit("model.pkl 缺少 config.model_config_hash，请重新训练")
    if model_hash != cfg["model_config_hash"]:
        raise SystemExit(
            "配置的 model_config_hash 与 model.pkl 不一致：\n"
            f"  config={cfg['model_config_hash']}\n"
            f"  model ={model_hash}\n"
            "年级权重/放饭时间/窗口类别/周末/损失加权改过，必须重新运行 "
            "2_train_model.py，不能拿旧模型直接预测。"
        )

    if args.service_sec is not None:
        service_by_window = {
            wid: float(args.service_sec) for wid in WINDOW_IDS
        }
        print(f"⚠ 使用 --service-sec={args.service_sec:g}s 覆盖所有窗口")
    else:
        service_by_window = {
            wid: float(cfg["windows"][wid]["avg_service_seconds"])
            for wid in WINDOW_IDS
        }

    multi = [
        wid for wid in WINDOW_IDS if cfg["windows"][wid]["servers"] != 1
    ]
    if multi:
        raise SystemExit(
            f"窗口 {multi} 配置了多个服务员；当前 calculate_wait 是 M/M/1，"
            "需要先实现 M/M/c 再预测。"
        )

    print(f"预测起点 origin = {origin:%Y-%m-%d %H:%M}")
    print(
        f"使用历史：{origin - pd.Timedelta(minutes=GRANULARITY_MIN):%Y-%m-%d %H:%M}"
        " 及更早（严格 ts < origin）"
    )
    print(
        f"配置：status={cfg['statuses']}  "
        f"model_hash={cfg['model_config_hash']}  "
        f"service_hash={cfg['service_config_hash']}"
    )
    print(
        "窗口服务时长："
        + "  ".join(
            f"{wid}号={service_by_window[wid]:g}s"
            for wid in WINDOW_IDS
        )
    )
    model_service_hash = model.get("config", {}).get("service_config_hash")
    if model_service_hash and model_service_hash != cfg["service_config_hash"]:
        print(
            "ℹ 服务时长配置与训练时不同：只改「人数→等待」换算，"
            "模型预测的 people 不受影响。"
        )

    series_by_window, lookup = prepare_history(raw, origin)
    payload, debug_df = generate_forecast(
        model,
        wait_module,
        series_by_window,
        lookup,
        origin,
        cfg,
        service_by_window,
    )

    validate_forecast(
        payload, wait_module, origin, cfg, service_by_window
    )

    summary = build_summary(payload, origin)
    validate_summary(summary, payload)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")

    debug_path = args.out.with_name("forecast_debug.csv")
    debug_df.to_csv(debug_path, index=False, encoding="utf-8-sig")

    summary_path = args.out.with_name("summary.json")
    with summary_path.open("w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print_summary(
        payload,
        args.out,
        debug_path,
        summary,
        summary_path,
        service_by_window,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

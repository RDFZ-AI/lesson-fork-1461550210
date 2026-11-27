#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
2_train_model.py —— 特征工程 + 基线 + Hurdle-Ridge 训练与评估
==============================================================

输入：traffic_5min.csv（由 1_generate_data.py 生成）+ config/windows.json / grades.json
输出：
    model.pkl              最终加权 Hurdle-Ridge（纯 numpy，无 sklearn 依赖）
    model_unweighted.pkl   无权 Hurdle 对照
    metrics.json           基线 / 纯 Ridge / 加权与无权 Hurdle / 分窗口/餐次/phase / 消融
    feature_importance.csv 最终模型标准化系数（可解释性材料）
    val_predictions.csv    验证集逐点预测，方便画图/复盘

任务要求对应
------------
* 特征：小时、分钟、星期几、是否午高峰、过去 1/2/3 个 5 分钟人数……
* 基线：同窗口、同星期、同时段的 4 周均值
* 进阶：Ridge 回归（任务表 B06 允许 Ridge 或 LightGBM）
* 划分：前 50 天训练，后 10 天验证
* 指标：MAE，要求优于基线

为什么是 Hurdle-Ridge？
-----------------------
食堂 5 分钟客流有约 92.5% 的桶是 0 人。直接做平方损失回归，模型会把大量
零桶也预测成一个小正数，MAE 反而可能比“4 周均值”基线更差——第一版就踩了
这个坑。Hurdle 模型把问题拆成两层：

    第一层：P(people > 0)          —— L2 逻辑回归（牛顿法求解）
    第二层：E[people | people>0]   —— 只在“有人”的样本上做 Ridge
    最终：  E[people] = P(people>0) × E[people | people>0]

两层都有解析/牛顿解，仍然只用 numpy，不引入 sklearn / LightGBM。

为什么不用 LightGBM？
---------------------
项目“三条铁律”第一条是“不装多余的依赖”。Ridge 有闭式解，numpy 十几行就能
稳定求解；模型文件只存系数与标准化参数，换台电脑不用装任何新库。
如果以后想换 LightGBM，只需替换 fit_ridge() / fit_logistic()，特征与评估代码不动。

本次增量（2026-11）
-------------------
* 损失加权：按 grades.json 的 loss_weighting 给午餐 release_phase 内 2.0、
  午餐其他 1.5、其余 1.0 的样本权重；加权模型与无权模型都训练，评估时同时报
  普通 MAE 和加权 MAE；最终 model.pkl 按用户选择用加权模型。
* 错峰特征：release_phase / minutes_since_release / window_category 已实现并做了消融。
  它们与 slot/window_id one-hot 完全共线，消融 MAE 完全一致，所以最终 378 维模型
  不纳入这三个特征（不硬塞）；release_phase 仍用于生成、分时段评估和 debug。
* 配置哈希：model.pkl 存 model_config_hash，脚本 4 校验；改服务时长不强制重训。

用法
----
    python 2_train_model.py
    python 2_train_model.py --val-days 10
    python 2_train_model.py --data traffic/output/traffic_5min.csv

依赖：pandas、numpy
"""

from __future__ import annotations

import argparse
import json
import pickle
from datetime import datetime
from pathlib import Path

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
# 0. 配置（与 1_generate_data.py 保持一致）
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA = BASE_DIR / "output" / "traffic_5min.csv"
DEFAULT_OUT_DIR = BASE_DIR / "output"


def portable_path(value: str | Path) -> str:
    """把路径写成相对 traffic/ 的形式，便于跨机器/跨系统复现；越界则保留原值。"""
    path = Path(value)
    try:
        return str(path.resolve().relative_to(BASE_DIR))
    except ValueError:
        return str(value)


WINDOW_IDS = list(range(1, 7))
WINDOW_NAMES = {wid: f"{wid}号窗口" for wid in WINDOW_IDS}

MEAL_ORDER = ["早餐", "午餐", "晚餐", "其他"]

# 数值特征：必须能在“未来时刻”拿到，或者能用历史/预测值递推
NUMERIC_FEATURES_BASE = [
    "lag_1",          # 过去 1 个桶（5 分钟前）
    "lag_2",          # 过去 2 个桶
    "lag_3",          # 过去 3 个桶
    "lag_6",          # 过去 30 分钟
    "lag_288",        # 昨天同一时刻
    "lag_2016",       # 上周同一时刻（7×288）
    "roll_mean_3",    # 过去 15 分钟均值
    "roll_mean_6",    # 过去 30 分钟均值
    "roll_mean_12",   # 过去 60 分钟均值
    "baseline_4w",    # 同窗口、同星期、同时段的 4 周均值（基线模型本体）
    "meal_progress",  # 处在当前餐次的时间进度 0~1
]
NUMERIC_FEATURES_FULL = NUMERIC_FEATURES_BASE + ["minutes_since_release"]

# 最终模型默认用 base 378 维：新增的 release_phase/minutes_since_release/window_category
# 与 slot/window_id one-hot 完全共线，消融显示 MAE 没有改善（见 metrics.json 的 ablation）。
NUMERIC_FEATURES = NUMERIC_FEATURES_BASE

ALPHA_CANDIDATES = [0.3, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0]
ALPHA_LOGISTIC = [3.0, 10.0, 30.0]
ALPHA_POSITIVE = [10.0, 30.0, 100.0]


def build_categorical_specs(
    cfg: dict,
    include_release: bool = False,
) -> list[tuple[str, list]]:
    """
    one-hot 规格。前 8 项保持旧版顺序；include_release=True 时追加：
      - release_phase：none / 11:40 / 12:05 / 12:30
      - window_category：fast / noodle / set_meal / snack

    默认 False：这两个 one-hot 与 slot/window_id 共线，消融无改善，
    最终模型不硬塞；它们仍用于生成/评估/debug。
    """
    specs = [
        ("window_id", WINDOW_IDS),
        ("hour", list(range(24))),
        ("minute_idx", list(range(12))),
        ("slot", list(range(288))),
        ("weekday", list(range(7))),
        ("meal", MEAL_ORDER),
        ("is_weekend", [0, 1]),
        (
            "window_meal",
            [f"{wid}|{meal}" for wid in WINDOW_IDS for meal in MEAL_ORDER],
        ),
    ]
    if include_release:
        release_labels = list(dict.fromkeys(cfg["release_phase_labels"]))
        specs.extend(
            [
                ("release_phase", release_labels),
                ("window_category", list(cfg["categories"])),
            ]
        )
    return specs


# ---------------------------------------------------------------------------
# 1. 数据与特征
# ---------------------------------------------------------------------------


def load_5min(path: Path) -> pd.DataFrame:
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
    df["people"] = df["people"].astype(float)
    return df.sort_values(["window_id", "ts"]).reset_index(drop=True)


def add_calendar(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """
    由 ts 派生日历/餐次/错峰特征。

    新增：
      - release_phase：none / 11:40 / 12:05 / 12:30（周末午餐停供 -> none）
      - minutes_since_release：距离最近一次放学的分钟数，非负
      - window_category：来自 windows.json 的 fast/noodle/set_meal/snack
    """
    df = df.copy()
    ts = pd.to_datetime(df["ts"])
    df["date"] = ts.dt.normalize()
    df["weekday"] = ts.dt.day_of_week.astype(int)
    df["hour"] = ts.dt.hour.astype(int)
    df["minute_idx"] = (ts.dt.minute // 5).astype(int)
    df["slot"] = df["hour"] * 12 + df["minute_idx"]

    minutes = (df["hour"] * 60 + df["minute_idx"] * 5).astype(int)
    df["meal"] = [meal_of_minute(int(m), cfg["meals"]) for m in minutes]
    df["meal_progress"] = [
        meal_progress(int(m), cfg["meals"]) for m in minutes
    ]

    phase_pairs = [
        release_phase_for(
            int(m),
            cfg["lunch"],
            cfg["groups"],
            weekday=int(wd),
            weekend=cfg["weekend"],
        )
        for m, wd in zip(minutes, df["weekday"])
    ]
    df["release_phase"] = [pair[0] for pair in phase_pairs]
    df["minutes_since_release"] = [pair[1] for pair in phase_pairs]

    df["is_weekend"] = (df["weekday"] >= 5).astype(int)
    df["window_meal"] = (
        df["window_id"].astype(str) + "|" + df["meal"].astype(str)
    )
    df["window_category"] = df["window_id"].map(
        {wid: cfg["windows"][wid]["category"] for wid in WINDOW_IDS}
    )
    return df


def add_lags(df: pd.DataFrame) -> pd.DataFrame:
    """
    加滞后与滚动特征。

    前提：每个窗口都是“完整 5 分钟网格”，所以 shift(288) 恰好是昨天同一时刻，
    shift(2016) 恰好是上周同一时刻。脚本会校验网格完整性。
    """
    df = df.sort_values(["window_id", "ts"]).reset_index(drop=True)
    g = df.groupby("window_id", sort=False)["people"]

    for lag in (1, 2, 3, 6, 288, 2016):
        df[f"lag_{lag}"] = g.shift(lag)

    for window in (3, 6, 12):
        df[f"roll_mean_{window}"] = df.groupby(
            "window_id", sort=False
        )["people"].transform(
            lambda s, w=window: s.shift(1).rolling(w, min_periods=1).mean()
        )
    return df


def add_baseline_4w(df: pd.DataFrame) -> pd.DataFrame:
    """
    基线特征：同窗口、同星期、同时段，过去 4 周的平均人数。

    实现要点：先按 (窗口, 星期, 时段) 分组，再按日期排序，shift(1) 后 rolling(4)。
    shift(1) 保证“今天”不会进入自己的基线，避免数据泄漏。
    历史不足 4 周时用已有的周数求均值（min_periods=1）。
    """
    df = df.sort_values(["window_id", "weekday", "slot", "date"]).copy()
    df["baseline_4w"] = df.groupby(
        ["window_id", "weekday", "slot"], sort=False
    )["people"].transform(
        lambda s: s.shift(1).rolling(4, min_periods=1).mean()
    )
    return df


def check_grid(df: pd.DataFrame) -> None:
    """校验每个窗口都是连续 5 分钟网格，否则 lag_288 的语义会被破坏。"""
    for wid, sub in df.groupby("window_id"):
        ts = pd.to_datetime(sub["ts"]).sort_values()
        diffs = ts.diff().dropna()
        if len(diffs) and not (diffs == pd.Timedelta(minutes=5)).all():
            bad = diffs[diffs != pd.Timedelta(minutes=5)].head(3)
            raise SystemExit(
                f"窗口 {wid} 的 5 分钟网格不连续，例如：\n{bad}\n"
                "请重新运行 1_generate_data.py 生成完整网格。"
            )


def build_matrix(
    df: pd.DataFrame,
    categorical_specs: list[tuple[str, list]],
    numeric_features: list[str],
) -> tuple[np.ndarray, list[str]]:
    """把 DataFrame 转成稠密设计矩阵（one-hot + 数值特征）。"""
    arrays: list[np.ndarray] = []
    names: list[str] = []

    for col, categories in categorical_specs:
        values = df[col].to_numpy()
        for cat in categories:
            arrays.append((values == cat).astype(np.float64))
            names.append(f"{col}={cat}")

    for col in numeric_features:
        arrays.append(
            pd.to_numeric(df[col], errors="coerce")
            .fillna(0.0)
            .to_numpy(dtype=np.float64)
        )
        names.append(col)

    X = np.column_stack(arrays)
    return X, names


# ---------------------------------------------------------------------------
# 2. 两个基学习器：Ridge + L2 逻辑回归
# ---------------------------------------------------------------------------


def _prepare_sample_weight(
    n_rows: int,
    sample_weight: np.ndarray | None,
) -> np.ndarray:
    """把样本权重归一化到均值 1，保证 alpha 的量级与无权重时可比。"""
    if sample_weight is None:
        return np.ones(n_rows, dtype=np.float64)
    weights = np.asarray(sample_weight, dtype=np.float64)
    if weights.shape != (n_rows,):
        raise ValueError(
            f"sample_weight 长度应为 {n_rows}，实际 {weights.shape}"
        )
    if not np.all(np.isfinite(weights)) or np.any(weights < 0):
        raise ValueError("sample_weight 必须是非负有限数值")
    total = float(weights.sum())
    if total <= 0:
        raise ValueError("sample_weight 之和必须大于 0")
    return weights / (total / n_rows)


def fit_ridge(
    X: np.ndarray,
    y: np.ndarray,
    alpha: float,
    sample_weight: np.ndarray | None = None,
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray]:
    """
    标准化 + 中心化后求解（加权）Ridge：
        w = (Xc^T W Xc + αI)^(-1) Xc^T W yc
    返回 (coef, intercept, feature_mean, feature_std)。
    """
    sw = _prepare_sample_weight(len(X), sample_weight)

    mu = np.average(X, axis=0, weights=sw)
    sd = np.sqrt(np.average((X - mu) ** 2, axis=0, weights=sw))
    sd[sd < 1e-8] = 1.0

    Xs = (X - mu) / sd
    xm = np.average(Xs, axis=0, weights=sw)
    ym = float(np.average(y, weights=sw))
    Xc = Xs - xm
    yc = y - ym

    gram = (Xc * sw[:, None]).T @ Xc
    rhs = Xc.T @ (sw * yc)
    coef = np.linalg.solve(gram + alpha * np.eye(gram.shape[0]), rhs)
    intercept = ym - float(xm @ coef)
    return coef, intercept, mu, sd


def predict_ridge(
    X: np.ndarray,
    coef: np.ndarray,
    intercept: float,
    mu: np.ndarray,
    sd: np.ndarray,
) -> np.ndarray:
    return ((X - mu) / sd) @ coef + intercept


def sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def fit_logistic(
    X: np.ndarray,
    y: np.ndarray,
    alpha: float = 10.0,
    max_iter: int = 30,
    tol: float = 1e-7,
    sample_weight: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    L2 正则（加权）逻辑回归，用牛顿法（IRLS）求解。

    y 取值 0/1；返回 (coef, feature_mean, feature_std)，其中 coef[0] 是截距。
    30 维~400 维、8 万行，牛顿法几步就收敛，比梯度下降省事。
    """
    sw = _prepare_sample_weight(len(X), sample_weight)

    mu = np.average(X, axis=0, weights=sw)
    sd = np.sqrt(np.average((X - mu) ** 2, axis=0, weights=sw))
    sd[sd < 1e-8] = 1.0
    Xs = (X - mu) / sd
    Xb = np.column_stack([np.ones(len(Xs)), Xs])
    beta = np.zeros(Xb.shape[1])

    for _ in range(max_iter):
        p = sigmoid(Xb @ beta)
        curvature = sw * np.maximum(p * (1.0 - p), 1e-6)

        grad = Xb.T @ (sw * (p - y))
        grad[1:] += alpha * beta[1:]

        hessian = (Xb * curvature[:, None]).T @ Xb
        hessian[1:, 1:] += alpha * np.eye(hessian.shape[0] - 1)
        hessian += 1e-9 * np.eye(hessian.shape[0])

        step = np.linalg.solve(hessian, grad)
        beta -= step
        if float(np.max(np.abs(step))) < tol:
            break

    return beta, mu, sd


def predict_logistic(
    X: np.ndarray,
    coef: np.ndarray,
    mu: np.ndarray,
    sd: np.ndarray,
) -> np.ndarray:
    Xs = (X - mu) / sd
    return sigmoid(coef[0] + Xs @ coef[1:])


def fit_hurdle(
    X: np.ndarray,
    y: np.ndarray,
    alpha_logistic: float,
    alpha_positive: float,
    sample_weight: np.ndarray | None = None,
) -> dict:
    """训练（加权）Hurdle-Ridge：第一层分类 + 第二层正样本回归。"""
    positive = y > 0
    if not positive.any():
        raise SystemExit("训练集没有任何正样本，无法训练 Hurdle 模型")

    stage1_weight = sample_weight
    stage2_weight = (
        np.asarray(sample_weight)[positive]
        if sample_weight is not None
        else None
    )
    w1, mu1, sd1 = fit_logistic(
        X,
        positive.astype(np.float64),
        alpha=alpha_logistic,
        sample_weight=stage1_weight,
    )
    coef2, intercept2, mu2, sd2 = fit_ridge(
        X[positive],
        y[positive],
        alpha=alpha_positive,
        sample_weight=stage2_weight,
    )
    return {
        "stage1_coef": w1,
        "stage1_mean": mu1,
        "stage1_std": sd1,
        "stage2_coef": coef2,
        "stage2_intercept": intercept2,
        "stage2_mean": mu2,
        "stage2_std": sd2,
        "alpha_logistic": float(alpha_logistic),
        "alpha_positive": float(alpha_positive),
    }


def predict_hurdle(
    X: np.ndarray,
    model: dict,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """返回 (期望人数, 有人概率, 条件人数)。"""
    p_positive = predict_logistic(
        X, model["stage1_coef"], model["stage1_mean"], model["stage1_std"]
    )
    positive_count = np.clip(
        predict_ridge(
            X,
            model["stage2_coef"],
            model["stage2_intercept"],
            model["stage2_mean"],
            model["stage2_std"],
        ),
        0.0,
        None,
    )
    return p_positive * positive_count, p_positive, positive_count


# ---------------------------------------------------------------------------
# 3. 评估指标
# ---------------------------------------------------------------------------


def mae(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.mean(np.abs(y_true - y_pred)))


def rmse(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    return float(np.sqrt(np.mean((y_true - y_pred) ** 2)))


def r2_score(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - y_true.mean()) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0


def mape_zero_safe(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """分母取 max(actual, 1)，避免 0 人数桶把 MAPE 撑爆。"""
    denom = np.maximum(np.abs(y_true), 1.0)
    return float(np.mean(np.abs(y_true - y_pred) / denom) * 100.0)


def weighted_mae(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    sample_weight: np.ndarray,
) -> float:
    sw = _prepare_sample_weight(len(y_true), sample_weight)
    return float(np.sum(sw * np.abs(y_true - y_pred)) / np.sum(sw))


def weighted_rmse(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    sample_weight: np.ndarray,
) -> float:
    sw = _prepare_sample_weight(len(y_true), sample_weight)
    return float(
        np.sqrt(np.sum(sw * (y_true - y_pred) ** 2) / np.sum(sw))
    )


def weighted_r2(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    sample_weight: np.ndarray,
) -> float:
    sw = _prepare_sample_weight(len(y_true), sample_weight)
    y_mean = float(np.sum(sw * y_true) / np.sum(sw))
    ss_res = float(np.sum(sw * (y_true - y_pred) ** 2))
    ss_tot = float(np.sum(sw * (y_true - y_mean) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0


def weighted_mape(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    sample_weight: np.ndarray,
) -> float:
    sw = _prepare_sample_weight(len(y_true), sample_weight)
    denom = np.maximum(np.abs(y_true), 1.0)
    return float(
        np.sum(sw * np.abs(y_true - y_pred) / denom) / np.sum(sw) * 100.0
    )


def metric_dict(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    sample_weight: np.ndarray | None = None,
) -> dict:
    """同时返回普通指标和加权指标；加权口径按 mean(weight)=1 归一化。"""
    sw = _prepare_sample_weight(len(y_true), sample_weight)
    return {
        "mae": round(mae(y_true, y_pred), 4),
        "rmse": round(rmse(y_true, y_pred), 4),
        "mape_pct": round(mape_zero_safe(y_true, y_pred), 2),
        "r2": round(r2_score(y_true, y_pred), 4),
        "weighted_mae": round(weighted_mae(y_true, y_pred, sw), 4),
        "weighted_rmse": round(weighted_rmse(y_true, y_pred, sw), 4),
        "weighted_mape_pct": round(weighted_mape(y_true, y_pred, sw), 2),
        "weighted_r2": round(weighted_r2(y_true, y_pred, sw), 4),
    }


# ---------------------------------------------------------------------------
# 4. 主流程
# ---------------------------------------------------------------------------


def print_section(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")

def compute_sample_weights(df: pd.DataFrame, cfg: dict) -> np.ndarray:
    """
    损失加权的样本权重（只用于训练/评估，不进入预测特征）。

    demo 方案：
      - 午餐 release_phase 内（11:40-13:10）：2.0
      - 午餐其他时段（11:20-11:40）：1.5
      - 早餐/晚餐/其他：1.0
    周末午餐停供，周末样本统一 1.0，避免把大量周末零桶重复加权。
    """
    lw = cfg["loss_weighting"]
    if not lw["enabled"]:
        return np.ones(len(df), dtype=np.float64)

    weights = np.full(
        len(df), float(lw["weights"]["breakfast_dinner_other"]), dtype=np.float64
    )
    meal = df["meal"].to_numpy()
    phase = df["release_phase"].to_numpy()
    weekday = df["weekday"].to_numpy()
    lunch_served = (weekday < 5) | bool(cfg["weekend"]["午餐"])
    lunch_mask = (meal == "午餐") & lunch_served

    weights[lunch_mask & (phase != "none")] = float(
        lw["weights"]["lunch_release_phase"]
    )
    weights[lunch_mask & (phase == "none")] = float(
        lw["weights"]["lunch_other"]
    )
    return weights


def select_alphas(
    X_train: np.ndarray,
    y_train: np.ndarray,
    w_train: np.ndarray,
    X_val: np.ndarray,
    y_val: np.ndarray,
    w_val: np.ndarray,
    use_weight: bool,
) -> dict:
    """在训练集内部切出的验证集上选 alpha；加权模型用加权 MAE 选。"""
    sample_train = w_train if use_weight else None

    ridge_results: list[dict] = []
    for alpha in ALPHA_CANDIDATES:
        coef, intercept, mu, sd = fit_ridge(
            X_train, y_train, alpha, sample_weight=sample_train
        )
        pred = np.clip(
            predict_ridge(X_val, coef, intercept, mu, sd), 0.0, None
        )
        ridge_results.append(
            {
                "alpha": alpha,
                "inner_mae": round(mae(y_val, pred), 4),
                "inner_weighted_mae": round(weighted_mae(y_val, pred, w_val), 4),
            }
        )
    best_ridge = min(
        ridge_results,
        key=lambda r: r["inner_weighted_mae"] if use_weight else r["inner_mae"],
    )

    positive = y_train > 0
    positive_models: dict[float, tuple] = {}
    for alpha_pos in ALPHA_POSITIVE:
        positive_models[alpha_pos] = fit_ridge(
            X_train[positive],
            y_train[positive],
            alpha_pos,
            sample_weight=(w_train[positive] if use_weight else None),
        )

    hurdle_results: list[dict] = []
    for alpha_log in ALPHA_LOGISTIC:
        w1, mu1, sd1 = fit_logistic(
            X_train,
            positive.astype(np.float64),
            alpha=alpha_log,
            sample_weight=sample_train,
        )
        p_val = predict_logistic(X_val, w1, mu1, sd1)
        for alpha_pos in ALPHA_POSITIVE:
            coef2, intercept2, mu2, sd2 = positive_models[alpha_pos]
            pos_val = np.clip(
                predict_ridge(X_val, coef2, intercept2, mu2, sd2), 0.0, None
            )
            pred = p_val * pos_val
            hurdle_results.append(
                {
                    "alpha_logistic": alpha_log,
                    "alpha_positive": alpha_pos,
                    "inner_mae": round(mae(y_val, pred), 4),
                    "inner_weighted_mae": round(
                        weighted_mae(y_val, pred, w_val), 4
                    ),
                }
            )
    best_hurdle = min(
        hurdle_results,
        key=lambda r: r["inner_weighted_mae"] if use_weight else r["inner_mae"],
    )
    return {
        "ridge": {
            "alpha": best_ridge["alpha"],
            "results": ridge_results,
        },
        "hurdle": {
            "alpha_logistic": best_hurdle["alpha_logistic"],
            "alpha_positive": best_hurdle["alpha_positive"],
            "results": hurdle_results,
        },
    }


def _group_metrics(sub: pd.DataFrame) -> dict:
    """一组验证样本的普通/加权 MAE。"""
    weights = sub["sample_weight"].to_numpy(dtype=np.float64)
    model_mae = float(sub["abs_err"].mean())
    baseline_mae = float(sub["base_abs_err"].mean())
    model_wmae = weighted_mae(
        sub["people"].to_numpy(dtype=np.float64),
        sub["pred"].to_numpy(dtype=np.float64),
        weights,
    )
    baseline_wmae = weighted_mae(
        sub["people"].to_numpy(dtype=np.float64),
        sub["baseline_4w"].to_numpy(dtype=np.float64),
        weights,
    )
    return {
        "rows": int(len(sub)),
        "weight_sum": round(float(weights.sum()), 2),
        "model_mae": round(model_mae, 4),
        "baseline_mae": round(baseline_mae, 4),
        "weighted_model_mae": round(model_wmae, 4),
        "weighted_baseline_mae": round(baseline_wmae, 4),
        "improvement_pct": round(
            (baseline_mae - model_mae) / baseline_mae * 100.0, 2
        )
        if baseline_mae > 0
        else 0.0,
        "weighted_improvement_pct": round(
            (baseline_wmae - model_wmae) / baseline_wmae * 100.0, 2
        )
        if baseline_wmae > 0
        else 0.0,
    }


def run_ablation(
    train_df: pd.DataFrame,
    val_df: pd.DataFrame,
    specs: list[tuple[str, list]],
    weighted_model: dict,
    alpha_logistic: float,
    alpha_positive: float,
    w_train: np.ndarray,
    w_val: np.ndarray,
) -> list[dict]:
    """
    消融：固定加权 Hurdle 的 alpha，只改变特征组，比较普通/加权 MAE。

    base      = 旧 378 维（无 release_phase / minutes_since_release / window_category）
    +release  = base + release_phase + minutes_since_release
    +category = base + window_category
    all       = 全部新特征
    """
    base_specs = [
        s for s in specs if s[0] not in ("release_phase", "window_category")
    ]
    release_spec = next(s for s in specs if s[0] == "release_phase")
    category_spec = next(s for s in specs if s[0] == "window_category")

    variants = [
        ("base", base_specs, NUMERIC_FEATURES_BASE),
        ("+release", base_specs + [release_spec], NUMERIC_FEATURES_FULL),
        ("+category", base_specs + [category_spec], NUMERIC_FEATURES_BASE),
        ("all", specs, NUMERIC_FEATURES_FULL),
    ]

    y_train = train_df["people"].to_numpy(dtype=np.float64)
    y_val = val_df["people"].to_numpy(dtype=np.float64)
    rows: list[dict] = []
    for name, variant_specs, variant_numeric in variants:
        X_tr, names = build_matrix(train_df, variant_specs, variant_numeric)
        X_val, _ = build_matrix(val_df, variant_specs, variant_numeric)
        model = fit_hurdle(
            X_tr,
            y_train,
            alpha_logistic,
            alpha_positive,
            sample_weight=w_train,
        )
        pred, _, _ = predict_hurdle(X_val, model)
        metrics = metric_dict(y_val, pred, w_val)
        rows.append(
            {
                "variant": name,
                "feature_count": len(names),
                "mae": metrics["mae"],
                "weighted_mae": metrics["weighted_mae"],
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="训练客流预测 Hurdle-Ridge 模型")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="5 分钟数据")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--val-days", type=int, default=10, help="验证集天数")
    parser.add_argument("--windows-config", type=Path, default=None)
    parser.add_argument("--grades-config", type=Path, default=None)
    args = parser.parse_args()

    try:
        cfg = load_configs(
            args.windows_config, args.grades_config, require_ready=False
        )
    except ConfigError as exc:
        raise SystemExit(f"配置错误：{exc}") from exc
    if cfg["lunch"]["overflow_policy"] == "unset":
        raise SystemExit(
            "lunch.overflow_policy=unset：先确认 12:30 组是延长还是截断，再训练。"
        )

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    print_section("① 读取数据与特征工程")
    df = load_5min(args.data)
    check_grid(df)
    df = add_calendar(df, cfg)
    df = add_baseline_4w(df)
    df = add_lags(df)

    # 缺失的滞后值用基线兜底，再用 0 兜底（只影响最初几天/最初几个桶）
    df["baseline_4w"] = df["baseline_4w"].fillna(0.0)
    for col in NUMERIC_FEATURES_FULL:
        if col == "baseline_4w":
            continue
        df[col] = df[col].fillna(df["baseline_4w"]).fillna(0.0)

    df["sample_weight"] = compute_sample_weights(df, cfg)

    dates = sorted(df["date"].dt.date.unique())
    if len(dates) <= args.val_days:
        raise SystemExit(
            f"数据只有 {len(dates)} 天，不够划分 {args.val_days} 天验证集"
        )

    train_dates = dates[: -args.val_days]
    val_dates = dates[-args.val_days :]
    train_df = df[df["date"].dt.date.isin(train_dates)].copy()
    val_df = df[df["date"].dt.date.isin(val_dates)].copy()

    specs = build_categorical_specs(cfg, include_release=False)
    full_specs = build_categorical_specs(cfg, include_release=True)
    X_train, feature_names = build_matrix(train_df, specs, NUMERIC_FEATURES)
    X_val, val_names = build_matrix(val_df, specs, NUMERIC_FEATURES)
    assert feature_names == val_names, "训练/验证特征列不一致"
    y_train = train_df["people"].to_numpy(dtype=np.float64)
    y_val = val_df["people"].to_numpy(dtype=np.float64)
    w_train = train_df["sample_weight"].to_numpy(dtype=np.float64)
    w_val = val_df["sample_weight"].to_numpy(dtype=np.float64)

    print(f"  数据文件：{args.data}")
    print(
        f"  配置：status={cfg['statuses']}  "
        f"model_hash={cfg['model_config_hash']}  "
        f"service_hash={cfg['service_config_hash']}"
    )
    print(f"  午餐：{cfg['lunch']['start']}–{cfg['lunch']['end']}  "
          f"release={[g['release_time'] for g in cfg['groups']]}")
    print(f"  周末供餐：{cfg['weekend']}  损失加权：{cfg['loss_weighting']['final_model']}")
    for warning in cfg["warnings"]:
        print(f"  ⚠ {warning}")
    print(f"  总天数：{len(dates)} 天（{dates[0]} ~ {dates[-1]}）")
    print(f"  训练集：{len(train_dates)} 天，{len(train_df):,} 行")
    print(f"  验证集：{len(val_dates)} 天，{len(val_df):,} 行")
    print(f"  特征数：{len(feature_names)}（one-hot + 数值特征）")
    print(f"  正样本占比：{100.0 * float((y_train > 0).mean()):.2f}%")
    weight_values, weight_counts = np.unique(w_train, return_counts=True)
    print(
        "  训练样本权重分布："
        + "，".join(
            f"{value:g}×{count:,}" for value, count in zip(weight_values, weight_counts)
        )
    )

    print_section("② 基线：同窗口/同星期/同时段 4 周均值")
    baseline_val = val_df["baseline_4w"].to_numpy(dtype=np.float64)
    base_metrics = metric_dict(y_val, baseline_val, w_val)
    base_mae = base_metrics["mae"]
    print(
        f"  基线 MAE：{base_metrics['mae']:.4f}（加权 {base_metrics['weighted_mae']:.4f}）"
        f"  RMSE {base_metrics['rmse']:.4f}  R² {base_metrics['r2']:.4f}"
    )

    print_section("③ 在训练集内部再切 10 天，选正则系数")
    inner_val_days = min(10, max(3, len(train_dates) // 5))
    inner_train_dates = train_dates[:-inner_val_days]
    inner_val_dates = train_dates[-inner_val_days:]
    inner_train = train_df[train_df["date"].dt.date.isin(inner_train_dates)]
    inner_val = train_df[train_df["date"].dt.date.isin(inner_val_dates)]

    X_inner_train, _ = build_matrix(inner_train, specs, NUMERIC_FEATURES)
    X_inner_val, _ = build_matrix(inner_val, specs, NUMERIC_FEATURES)
    y_inner_train = inner_train["people"].to_numpy(dtype=np.float64)
    y_inner_val = inner_val["people"].to_numpy(dtype=np.float64)
    w_inner_train = inner_train["sample_weight"].to_numpy(dtype=np.float64)
    w_inner_val = inner_val["sample_weight"].to_numpy(dtype=np.float64)

    selection_unweighted = select_alphas(
        X_inner_train,
        y_inner_train,
        w_inner_train,
        X_inner_val,
        y_inner_val,
        w_inner_val,
        use_weight=False,
    )
    selection_weighted = select_alphas(
        X_inner_train,
        y_inner_train,
        w_inner_train,
        X_inner_val,
        y_inner_val,
        w_inner_val,
        use_weight=True,
    )
    print(
        f"  无权 Hurdle：alpha_logistic={selection_unweighted['hurdle']['alpha_logistic']}，"
        f"alpha_positive={selection_unweighted['hurdle']['alpha_positive']}，"
        f"纯 Ridge alpha={selection_unweighted['ridge']['alpha']}"
    )
    print(
        f"  加权 Hurdle：alpha_logistic={selection_weighted['hurdle']['alpha_logistic']}，"
        f"alpha_positive={selection_weighted['hurdle']['alpha_positive']}，"
        f"纯 Ridge alpha={selection_weighted['ridge']['alpha']}"
    )

    print_section("④ 用前 50 天重训，后 10 天验证")
    # ---- 纯 Ridge（无权对照）----
    ridge_alpha = selection_unweighted["ridge"]["alpha"]
    coef_r, intercept_r, mu_r, sd_r = fit_ridge(
        X_train, y_train, ridge_alpha
    )
    pred_ridge = np.clip(
        predict_ridge(X_val, coef_r, intercept_r, mu_r, sd_r), 0.0, None
    )
    ridge_metrics = metric_dict(y_val, pred_ridge, w_val)

    # ---- Hurdle 无权 ----
    alpha_u = selection_unweighted["hurdle"]
    hurdle_unweighted = fit_hurdle(
        X_train,
        y_train,
        alpha_u["alpha_logistic"],
        alpha_u["alpha_positive"],
    )
    pred_unweighted, p_unweighted, pos_unweighted = predict_hurdle(
        X_val, hurdle_unweighted
    )
    metrics_unweighted = metric_dict(y_val, pred_unweighted, w_val)

    # ---- Hurdle 加权（最终候选）----
    alpha_w = selection_weighted["hurdle"]
    hurdle_weighted = fit_hurdle(
        X_train,
        y_train,
        alpha_w["alpha_logistic"],
        alpha_w["alpha_positive"],
        sample_weight=w_train,
    )
    pred_weighted, p_weighted, pos_weighted = predict_hurdle(
        X_val, hurdle_weighted
    )
    metrics_weighted = metric_dict(y_val, pred_weighted, w_val)

    # ---- 纯 Ridge 加权（对照）----
    coef_rw, intercept_rw, mu_rw, sd_rw = fit_ridge(
        X_train, y_train, selection_weighted["ridge"]["alpha"], sample_weight=w_train
    )
    pred_ridge_weighted = np.clip(
        predict_ridge(X_val, coef_rw, intercept_rw, mu_rw, sd_rw), 0.0, None
    )
    ridge_weighted_metrics = metric_dict(y_val, pred_ridge_weighted, w_val)

    final_variant = cfg["loss_weighting"]["final_model"]
    if final_variant == "weighted":
        final_model = hurdle_weighted
        pred_final = pred_weighted
        p_final = p_weighted
        pos_final = pos_weighted
        final_metrics = metrics_weighted
        final_alpha = alpha_w
    else:
        final_model = hurdle_unweighted
        pred_final = pred_unweighted
        p_final = p_unweighted
        pos_final = pos_unweighted
        final_metrics = metrics_unweighted
        final_alpha = alpha_u

    improvement = (
        (base_mae - final_metrics["mae"]) / base_mae * 100.0
        if base_mae > 0
        else 0.0
    )
    weighted_improvement = (
        (base_metrics["weighted_mae"] - final_metrics["weighted_mae"])
        / base_metrics["weighted_mae"]
        * 100.0
        if base_metrics["weighted_mae"] > 0
        else 0.0
    )

    print(
        f"  基线          MAE {base_metrics['mae']:.4f}  "
        f"加权 {base_metrics['weighted_mae']:.4f}"
    )
    print(
        f"  纯 Ridge      MAE {ridge_metrics['mae']:.4f}  "
        f"加权 {ridge_metrics['weighted_mae']:.4f}"
    )
    print(
        f"  Hurdle 无权   MAE {metrics_unweighted['mae']:.4f}  "
        f"加权 {metrics_unweighted['weighted_mae']:.4f}"
    )
    print(
        f"  Hurdle 加权   MAE {metrics_weighted['mae']:.4f}  "
        f"加权 {metrics_weighted['weighted_mae']:.4f}"
    )
    print(
        f"  最终（{final_variant}）MAE {final_metrics['mae']:.4f}  "
        f"加权 {final_metrics['weighted_mae']:.4f}  "
        f"普通改善 {improvement:+.2f}%  加权改善 {weighted_improvement:+.2f}%"
    )

    if final_metrics["mae"] < base_mae:
        print("  ✅ 最终模型普通 MAE 低于 4 周均值基线")
    else:
        print("  ⚠️ 最终模型普通 MAE 没有低于基线；不调低预测硬凑，先检查特征/权重")

    if final_variant == "weighted":
        delta = metrics_weighted["mae"] - metrics_unweighted["mae"]
        print(
            f"  加权 vs 无权：普通 MAE {delta:+.4f}，"
            f"加权 MAE {metrics_weighted['weighted_mae'] - metrics_unweighted['weighted_mae']:+.4f}"
        )

    # ---- 分窗口 / 分餐次 / 分 release_phase ----
    val_df = val_df.copy()
    val_df["pred"] = pred_final
    val_df["pred_unweighted"] = pred_unweighted
    val_df["pred_weighted"] = pred_weighted
    val_df["pred_ridge"] = pred_ridge
    val_df["p_positive"] = p_final
    val_df["pred_positive"] = pos_final
    val_df["abs_err"] = np.abs(val_df["people"] - val_df["pred"])
    val_df["base_abs_err"] = np.abs(val_df["people"] - val_df["baseline_4w"])

    print("\n  分窗口 MAE（普通 / 加权）：")
    per_window = []
    for wid in WINDOW_IDS:
        sub = val_df[val_df["window_id"] == wid]
        row = _group_metrics(sub)
        row.update(
            {
                "window_id": wid,
                "window_name": cfg["windows"][wid]["name"],
            }
        )
        per_window.append(row)
        print(
            f"    {cfg['windows'][wid]['name']}："
            f"{row['model_mae']:.3f} / {row['weighted_model_mae']:.3f}  "
            f"基线 {row['baseline_mae']:.3f} / {row['weighted_baseline_mae']:.3f}"
        )

    print("\n  分餐次 MAE（普通 / 加权）：")
    per_meal = []
    for meal in MEAL_ORDER:
        sub = val_df[val_df["meal"] == meal]
        if sub.empty:
            continue
        row = _group_metrics(sub)
        row["meal"] = meal
        per_meal.append(row)
        print(
            f"    {meal}：{row['model_mae']:.3f} / {row['weighted_model_mae']:.3f}  "
            f"基线 {row['baseline_mae']:.3f} / {row['weighted_baseline_mae']:.3f}"
        )

    print("\n  分 release_phase MAE（普通 / 加权）：")
    per_release_phase = []
    phase_order = list(dict.fromkeys(cfg["release_phase_labels"]))
    for phase in phase_order:
        sub = val_df[val_df["release_phase"] == phase]
        if sub.empty:
            continue
        row = _group_metrics(sub)
        row["release_phase"] = phase
        per_release_phase.append(row)
        print(
            f"    {phase:<6}：{row['model_mae']:.3f} / {row['weighted_model_mae']:.3f}  "
            f"基线 {row['baseline_mae']:.3f} / {row['weighted_baseline_mae']:.3f}"
            f"  (n={row['rows']:,})"
        )

    # ---- 消融 ----
    ablation = run_ablation(
        train_df,
        val_df,
        full_specs,
        hurdle_weighted,
        alpha_w["alpha_logistic"],
        alpha_w["alpha_positive"],
        w_train,
        w_val,
    )
    print("\n  特征消融（固定加权 Hurdle alpha）：")
    for row in ablation:
        print(
            f"    {row['variant']:<10} {row['feature_count']:>3} 维  "
            f"普通 MAE {row['mae']:.4f}  加权 MAE {row['weighted_mae']:.4f}"
        )

    # ---- 特征重要性 ----
    importance = pd.DataFrame(
        {
            "feature": feature_names,
            "stage1_coef": final_model["stage1_coef"][1:],
            "stage2_coef": final_model["stage2_coef"],
            "abs_stage2_coef": np.abs(final_model["stage2_coef"]),
        }
    ).sort_values("abs_stage2_coef", ascending=False)
    importance["rank"] = np.arange(1, len(importance) + 1)
    importance_path = out_dir / "feature_importance.csv"
    importance.to_csv(importance_path, index=False, encoding="utf-8-sig")

    print("\n  影响最大的 10 个特征（第二层标准化系数）：")
    for row in importance.head(10).itertuples():
        print(f"    {row.rank:>2}. {row.feature:<30} {row.stage2_coef:+.4f}")

    # ---- 保存验证集预测 ----
    val_out = val_df[
        [
            "ts",
            "window_id",
            "people",
            "pred",
            "pred_unweighted",
            "pred_weighted",
            "pred_ridge",
            "p_positive",
            "pred_positive",
            "baseline_4w",
            "sample_weight",
            "release_phase",
            "minutes_since_release",
            "window_category",
            "meal",
            "is_weekend",
            "abs_err",
            "base_abs_err",
        ]
    ].copy()
    val_out["ts"] = pd.to_datetime(val_out["ts"]).dt.strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    for col in (
        "pred",
        "pred_unweighted",
        "pred_weighted",
        "pred_ridge",
        "p_positive",
        "pred_positive",
        "baseline_4w",
        "sample_weight",
    ):
        val_out[col] = val_out[col].round(4)
    val_path = out_dir / "val_predictions.csv"
    val_out.to_csv(val_path, index=False, encoding="utf-8-sig")

    # ---- 保存模型 ----
    config_block = {
        "status": cfg["statuses"],
        "model_config_hash": cfg["model_config_hash"],
        "service_config_hash": cfg["service_config_hash"],
        "paths": {
            name: portable_path(path)
            for name, path in cfg["paths"].items()
        },
        "warnings": cfg["warnings"],
        "loss_weighting": cfg["loss_weighting"],
    }
    model = {
        "model_type": "hurdle_ridge_numpy",
        "version": 3,
        "model_variant": final_variant,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "feature_names": feature_names,
        "numeric_features": NUMERIC_FEATURES,
        "categorical_specs": [
            [col, list(cats)] for col, cats in specs
        ],
        "release_phase_labels": list(dict.fromkeys(cfg["release_phase_labels"])),
        "window_categories": list(cfg["categories"]),
        "window_categories_by_id": {
            str(wid): cfg["windows"][wid]["category"] for wid in WINDOW_IDS
        },
        "meal_windows": {
            name: [int(start), int(end)]
            for name, (start, end) in cfg["meals"].items()
        },
        "lunch": {
            "start": cfg["lunch"]["start"],
            "end": cfg["lunch"]["end"],
        },
        "release_groups": [
            {
                "id": g["id"],
                "release_time": g["release_time"],
                "weight": round(float(g["weight_effective"]), 6),
                "delay_mean_min": g["delay_mean_min"],
                "delay_sigma_min": g["delay_sigma_min"],
            }
            for g in cfg["groups"]
        ],
        "weekend": cfg["weekend"],
        "config": config_block,
        "stage1": {
            "coef": final_model["stage1_coef"].tolist(),
            "feature_mean": final_model["stage1_mean"].tolist(),
            "feature_std": final_model["stage1_std"].tolist(),
            "alpha": float(final_alpha["alpha_logistic"]),
        },
        "stage2": {
            "coef": final_model["stage2_coef"].tolist(),
            "intercept": float(final_model["stage2_intercept"]),
            "feature_mean": final_model["stage2_mean"].tolist(),
            "feature_std": final_model["stage2_std"].tolist(),
            "alpha": float(final_alpha["alpha_positive"]),
        },
        "train_days": len(train_dates),
        "val_days": len(val_dates),
        "train_range": [str(train_dates[0]), str(train_dates[-1])],
        "val_range": [str(val_dates[0]), str(val_dates[-1])],
        "metrics": {
            "model_mae": final_metrics["mae"],
            "model_weighted_mae": final_metrics["weighted_mae"],
            "baseline_mae": round(base_mae, 4),
            "baseline_weighted_mae": base_metrics["weighted_mae"],
            "improvement_pct": round(improvement, 2),
            "weighted_improvement_pct": round(weighted_improvement, 2),
        },
    }
    model_path = out_dir / "model.pkl"
    with model_path.open("wb") as f:
        pickle.dump(model, f, protocol=4)

    # 无权模型也落盘，方便复核“加权 vs 无权”的差异
    model_unweighted_path = out_dir / "model_unweighted.pkl"
    with model_unweighted_path.open("wb") as f:
        pickle.dump(
            {
                **{
                    key: value
                    for key, value in model.items()
                    if key not in {"stage1", "stage2", "model_variant", "metrics"}
                },
                "model_variant": "unweighted",
                "stage1": {
                    "coef": hurdle_unweighted["stage1_coef"].tolist(),
                    "feature_mean": hurdle_unweighted["stage1_mean"].tolist(),
                    "feature_std": hurdle_unweighted["stage1_std"].tolist(),
                    "alpha": float(alpha_u["alpha_logistic"]),
                },
                "stage2": {
                    "coef": hurdle_unweighted["stage2_coef"].tolist(),
                    "intercept": float(hurdle_unweighted["stage2_intercept"]),
                    "feature_mean": hurdle_unweighted["stage2_mean"].tolist(),
                    "feature_std": hurdle_unweighted["stage2_std"].tolist(),
                    "alpha": float(alpha_u["alpha_positive"]),
                },
                "metrics": {
                    "model_mae": metrics_unweighted["mae"],
                    "model_weighted_mae": metrics_unweighted["weighted_mae"],
                    "baseline_mae": round(base_mae, 4),
                    "baseline_weighted_mae": base_metrics["weighted_mae"],
                    "improvement_pct": round(
                        (base_mae - metrics_unweighted["mae"]) / base_mae * 100.0, 2
                    )
                    if base_mae > 0
                    else 0.0,
                },
            },
            f,
            protocol=4,
        )
    print(f"\n  模型已保存：{model_path}")
    print(f"  无权对照模型：{model_unweighted_path}")

    # ---- 保存指标 ----
    metrics = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_file": portable_path(args.data),
        "config": config_block,
        "total_days": len(dates),
        "train_days": len(train_dates),
        "val_days": len(val_dates),
        "train_rows": int(len(train_df)),
        "val_rows": int(len(val_df)),
        "feature_count": len(feature_names),
        "positive_rate_train": round(float((y_train > 0).mean()), 4),
        "selected_model": f"hurdle_ridge_{final_variant}",
        "final_model": final_variant,
        "alpha_logistic": float(final_alpha["alpha_logistic"]),
        "alpha_positive": float(final_alpha["alpha_positive"]),
        "alpha_ridge": float(ridge_alpha),
        "alpha_candidates": {
            "unweighted": selection_unweighted,
            "weighted": selection_weighted,
        },
        "baseline": base_metrics,
        "ridge": ridge_metrics,
        "ridge_weighted": ridge_weighted_metrics,
        "hurdle": final_metrics,
        "hurdle_unweighted": metrics_unweighted,
        "hurdle_weighted": metrics_weighted,
        "improvement_pct": round(improvement, 2),
        "weighted_improvement_pct": round(weighted_improvement, 2),
        "per_window": per_window,
        "per_meal": per_meal,
        "per_release_phase": per_release_phase,
        "ablation": ablation,
        "feature_selection": {
            "final_feature_set": "base_378",
            "extra_features_tested": [
                "release_phase",
                "minutes_since_release",
                "window_category",
            ],
            "decision": (
                "release_phase/window_category 与 slot/window_id one-hot 共线，"
                "minutes_since_release 是 slot 的确定性函数；消融 MAE 无改善，"
                "最终模型不纳入这三个特征，避免 387 维冗余。"
                "release_phase 仍用于生成、分时段评估和 debug。"
            ),
        },
        "top_features": importance.head(15).to_dict(orient="records"),
    }
    metrics_path = out_dir / "metrics.json"
    with metrics_path.open("w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2, default=str)
    print(f"  指标已保存：{metrics_path}")
    print(f"  验证集预测：{val_path}")
    print(f"  特征重要性：{importance_path}")

    print_section("完成")
    print("  下一步：python 3_calc_wait.py --self-test")
    print('  然后：python 4_generate_forecast.py --at "2026-11-27 12:00"')


if __name__ == "__main__":
    main()

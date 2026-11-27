#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
config_loader.py —— 读取并校验 traffic/config 下的窗口/年级错峰配置
=================================================================

这是一个**纯标准库**的小模块（不依赖 pandas/numpy），只做三件事：
1. 读取 `config/windows.json`、`config/grades.json`；
2. 校验业务约束（权重和、亲和度和、服务时长、放饭时间、尾部策略）；
3. 给 1/2/4 脚本提供统一的时间口径：餐次、release_phase、minutes_since_release、
   延迟分布在 5 分钟桶上的概率。

当前配置里三组权重、放饭时间、午餐结束 13:10、周末停供、损失加权已确认；
服务秒数、延迟分布、窗口亲和度、午餐总需求仍是 demo/placeholder。
`overflow_policy` 已从 unset 改为 extend；若以后改回 unset，生成脚本会拒绝运行。

用法：
    python traffic/config_loader.py --self-test
    python traffic/config_loader.py --self-test --require-ready

注意：demo 数字不是实测值；不要把这里的输出当成真实食堂参数。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"
DEFAULT_WINDOWS_PATH = CONFIG_DIR / "windows.json"
DEFAULT_GRADES_PATH = CONFIG_DIR / "grades.json"

# 早餐/晚餐沿用现有脚本的窗口，不放进配置（本次不改它们的形状）
BREAKFAST = (7 * 60 + 0, 8 * 60 + 30)
DINNER = (17 * 60 + 0, 18 * 60 + 30)
MEAL_ORDER = ["早餐", "午餐", "晚餐", "其他"]

# 允许的 release_phase 取值；none 表示不在午餐时段或还没到第一次放饭
RELEASE_PHASE_NONE = "none"
ALLOWED_OVERFLOW_POLICIES = {"unset", "extend", "truncate"}


class ConfigError(ValueError):
    """配置不合法；脚本应转成 SystemExit 并打印可操作的提示。"""


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------
def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ConfigError(f"找不到配置文件：{path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} 不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} 顶层必须是对象")
    return data


def parse_hhmm(value: Any, field: str) -> int:
    """把 'HH:MM' / 'HH:MM:SS' 解析成「当天第几分钟」。"""
    if not isinstance(value, str):
        raise ConfigError(f"{field} 必须是 'HH:MM' 字符串，收到 {value!r}")
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        raise ConfigError(f"{field} 格式应为 'HH:MM'，收到 {value!r}")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ConfigError(f"{field} 含非数字：{value!r}") from exc
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ConfigError(f"{field} 越界：{value!r}")
    if len(parts) == 3 and not (0 <= int(parts[2]) < 60):
        raise ConfigError(f"{field} 秒数越界：{value!r}")
    return hour * 60 + minute


def format_hhmm(minute_of_day: int) -> str:
    return f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}"


def _finite_float(value: Any, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field} 必须是数值，收到 {value!r}") from exc
    if not math.isfinite(number):
        raise ConfigError(f"{field} 必须是有限数值，收到 {value!r}")
    return number


def _positive_float(value: Any, field: str) -> float:
    number = _finite_float(value, field)
    if number <= 0:
        raise ConfigError(f"{field} 必须大于 0，收到 {number}")
    return number


def _non_negative_float(value: Any, field: str) -> float:
    number = _finite_float(value, field)
    if number < 0:
        raise ConfigError(f"{field} 不能为负，收到 {number}")
    return number


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------
def _validate_windows(data: dict[str, Any]) -> list[dict[str, Any]]:
    windows = data.get("windows")
    if not isinstance(windows, list):
        raise ConfigError("windows.json 缺少 windows 数组")

    seen: set[int] = set()
    cleaned: list[dict[str, Any]] = []
    for index, raw in enumerate(windows):
        if not isinstance(raw, dict):
            raise ConfigError(f"windows[{index}] 必须是对象")
        try:
            wid = int(str(raw["id"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ConfigError(f"windows[{index}].id 必须是 '1'~'6'") from exc
        if wid not in range(1, 7):
            raise ConfigError(f"窗口 id 必须是 1~6，收到 {raw.get('id')!r}")
        if wid in seen:
            raise ConfigError(f"窗口 id 重复：{wid}")
        seen.add(wid)

        name = raw.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ConfigError(f"窗口 {wid} 的 name 不能为空")
        category = raw.get("category")
        if not isinstance(category, str) or not category.strip():
            raise ConfigError(f"窗口 {wid} 的 category 不能为空")

        service = _positive_float(
            raw.get("avg_service_seconds"),
            f"窗口 {wid} 的 avg_service_seconds",
        )
        servers = raw.get("servers", 1)
        if isinstance(servers, bool) or not isinstance(servers, int) or servers < 1:
            raise ConfigError(f"窗口 {wid} 的 servers 必须是 >=1 的整数")

        affinity = raw.get("grade_affinity")
        if not isinstance(affinity, dict):
            raise ConfigError(f"窗口 {wid} 缺少 grade_affinity 对象")

        cleaned.append(
            {
                "id": wid,
                "name": name.strip(),
                "category": category.strip(),
                "avg_service_seconds": service,
                "servers": int(servers),
                "grade_affinity": affinity,
            }
        )

    if seen != set(range(1, 7)):
        raise ConfigError(f"窗口必须正好是 1~6，当前为 {sorted(seen)}")
    return sorted(cleaned, key=lambda w: w["id"])


def _validate_grades(
    data: dict[str, Any],
    windows: list[dict[str, Any]],
) -> tuple[
    dict[str, Any],
    list[dict[str, Any]],
    dict[str, bool],
    dict[str, Any],
    list[str],
]:
    warnings: list[str] = []
    lunch_raw = data.get("lunch")
    if not isinstance(lunch_raw, dict):
        raise ConfigError("grades.json 缺少 lunch 对象")

    start = parse_hhmm(lunch_raw.get("start"), "lunch.start")
    end = parse_hhmm(lunch_raw.get("end"), "lunch.end")
    if end <= start:
        raise ConfigError("lunch.end 必须晚于 lunch.start")

    policy = lunch_raw.get("overflow_policy", "unset")
    if policy not in ALLOWED_OVERFLOW_POLICIES:
        raise ConfigError(
            f"lunch.overflow_policy 只能是 {sorted(ALLOWED_OVERFLOW_POLICIES)}，"
            f"收到 {policy!r}"
        )
    if policy == "unset":
        warnings.append(
            "lunch.overflow_policy=unset：只允许校验/预览，生成脚本接线后会拒绝运行，"
            "直到确认 12:30 组是延长到 13:10 还是截断在 12:50。"
        )

    total_demand = _positive_float(
        lunch_raw.get("total_demand_per_day"),
        "lunch.total_demand_per_day",
    )

    groups_raw = data.get("release_groups")
    if not isinstance(groups_raw, list) or not groups_raw:
        raise ConfigError("grades.json 缺少非空的 release_groups 数组")

    groups: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_release: set[int] = set()
    for index, raw in enumerate(groups_raw):
        if not isinstance(raw, dict):
            raise ConfigError(f"release_groups[{index}] 必须是对象")
        gid = raw.get("id")
        if not isinstance(gid, str) or not gid.strip():
            raise ConfigError(f"release_groups[{index}].id 不能为空")
        gid = gid.strip()
        if gid in seen_ids:
            raise ConfigError(f"年级组 id 重复：{gid}")
        seen_ids.add(gid)

        release = parse_hhmm(
            raw.get("release_time"), f"{gid}.release_time"
        )
        if not (start <= release < end):
            raise ConfigError(
                f"{gid}.release_time={format_hhmm(release)} 必须落在午餐时段 "
                f"[{format_hhmm(start)}, {format_hhmm(end)}) 内"
            )
        if release in seen_release:
            warnings.append(
                f"{gid} 与另一组共享 release_time={format_hhmm(release)}；"
                "release_phase 会合并成同一档，确认这是有意设计。"
            )
        seen_release.add(release)

        delay_mean = _non_negative_float(
            raw.get("delay_mean_min"), f"{gid}.delay_mean_min"
        )
        delay_sigma = _positive_float(
            raw.get("delay_sigma_min"), f"{gid}.delay_sigma_min"
        )
        distribution = raw.get("delay_distribution", "normal_truncated_at_zero")
        if distribution != "normal_truncated_at_zero":
            raise ConfigError(
                f"{gid}.delay_distribution 目前只支持 normal_truncated_at_zero，"
                f"收到 {distribution!r}"
            )

        grades = raw.get("grades")
        if not isinstance(grades, list) or not grades or not all(
            isinstance(g, str) and g.strip() for g in grades
        ):
            raise ConfigError(f"{gid}.grades 必须是非空字符串数组")

        weight = raw.get("weight")
        student_count = raw.get("student_count")
        if student_count is not None:
            student_count = _positive_float(
                student_count, f"{gid}.student_count"
            )
        if weight is None and student_count is None:
            raise ConfigError(f"{gid} 必须提供 weight 或 student_count")
        if weight is not None:
            weight = _non_negative_float(weight, f"{gid}.weight")
            if weight <= 0:
                raise ConfigError(f"{gid}.weight 必须大于 0")

        groups.append(
            {
                "id": gid,
                "name": str(raw.get("name", gid)),
                "grades": [g.strip() for g in grades],
                "release_time": format_hhmm(release),
                "release_min": release,
                "weight": weight,
                "student_count": student_count,
                "delay_mean_min": delay_mean,
                "delay_sigma_min": delay_sigma,
                "delay_distribution": distribution,
            }
        )

    # 权重：优先用真实人数；三组都给了人数就按人数算，否则要求 weight 和为 1
    counts = [g["student_count"] for g in groups]
    if all(c is not None for c in counts):
        total_count = sum(float(c) for c in counts)
        for g in groups:
            derived = float(g["student_count"]) / total_count
            if g["weight"] is not None and abs(g["weight"] - derived) > 1e-6:
                raise ConfigError(
                    f"{g['id']}.weight={g['weight']} 与按 student_count 推导的 "
                    f"{derived:.6f} 不一致；二选一，不要同时给冲突值"
                )
            g["weight_effective"] = derived
        if abs(total_count - sum(float(c) for c in counts)) > 1e-9:
            raise ConfigError("student_count 汇总异常")
    elif any(c is not None for c in counts):
        raise ConfigError("student_count 要么三组都给，要么都不给")
    else:
        weight_sum = sum(float(g["weight"]) for g in groups)
        if abs(weight_sum - 1.0) > 1e-6:
            raise ConfigError(
                f"三组 weight 之和必须为 1，当前为 {weight_sum:.6f}；"
                "如果给的是人数，请填 student_count 而不是 weight"
            )
        for g in groups:
            g["weight_effective"] = float(g["weight"])

    # 亲和度：每个年级组在 6 个窗口上的份额之和必须为 1
    group_ids = {g["id"] for g in groups}
    for window in windows:
        affinity = window["grade_affinity"]
        extra = set(affinity) - group_ids
        if extra:
            raise ConfigError(
                f"窗口 {window['id']} 的 grade_affinity 含未知年级组：{sorted(extra)}"
            )
        for gid in group_ids:
            if gid not in affinity:
                raise ConfigError(
                    f"窗口 {window['id']} 的 grade_affinity 缺少年级组 {gid}"
                )
            value = _non_negative_float(
                affinity[gid], f"窗口 {window['id']}.{gid}.grade_affinity"
            )
            affinity[gid] = value

    for g in groups:
        total_affinity = sum(
            float(w["grade_affinity"][g["id"]]) for w in windows
        )
        if abs(total_affinity - 1.0) > 1e-6:
            raise ConfigError(
                f"年级组 {g['id']} 在 6 个窗口上的 affinity 之和必须为 1，"
                f"当前为 {total_affinity:.6f}"
            )

    last_release = max(g["release_min"] for g in groups)
    if end <= last_release:
        raise ConfigError(
            f"lunch.end={format_hhmm(end)} 必须晚于最晚 release_time="
            f"{format_hhmm(last_release)}"
        )

    lunch = {
        "start": format_hhmm(start),
        "end": format_hhmm(end),
        "start_min": start,
        "end_min": end,
        "overflow_policy": policy,
        "allowed_overflow_policies": sorted(ALLOWED_OVERFLOW_POLICIES),
        "total_demand_per_day": total_demand,
        "total_demand_source": lunch_raw.get("total_demand_source", ""),
        "end_status": lunch_raw.get("end_status", ""),
    }

    # 周末是否供餐：当前只实现「周末不供餐」；若以后要周末单峰，需要单独实现形状
    weekend_raw = data.get("weekend")
    if not isinstance(weekend_raw, dict):
        raise ConfigError("grades.json 缺少 weekend 对象")
    weekend: dict[str, bool] = {}
    for meal, key in (("早餐", "breakfast"), ("午餐", "lunch"), ("晚餐", "dinner")):
        value = weekend_raw.get(key)
        if not isinstance(value, bool):
            raise ConfigError(f"weekend.{key} 必须是 true/false")
        weekend[meal] = value
    if weekend["午餐"]:
        raise ConfigError(
            "当前只实现「周末不供餐」；周末午餐的单峰形状还没实现，"
            "先把 weekend.lunch 设为 false，或明确要求我补周末单峰。"
        )

    # 损失加权：demo 训练超参数；最终模型用 weighted 还是 unweighted
    lw_raw = data.get("loss_weighting", {})
    if not isinstance(lw_raw, dict):
        raise ConfigError("loss_weighting 必须是对象")
    enabled = bool(lw_raw.get("enabled", False))
    final_model = str(lw_raw.get("final_model", "weighted" if enabled else "unweighted"))
    if final_model not in {"weighted", "unweighted"}:
        raise ConfigError(
            f"loss_weighting.final_model 只能是 weighted/unweighted，收到 {final_model!r}"
        )
    if final_model == "weighted" and not enabled:
        raise ConfigError("final_model=weighted 但 loss_weighting.enabled=false")
    weights_raw = lw_raw.get("weights", {})
    if not isinstance(weights_raw, dict):
        raise ConfigError("loss_weighting.weights 必须是对象")
    weight_keys = ("lunch_release_phase", "lunch_other", "breakfast_dinner_other")
    loss_weights = {
        key: _positive_float(weights_raw.get(key), f"loss_weighting.weights.{key}")
        for key in weight_keys
    }
    loss_weighting = {
        "enabled": enabled,
        "final_model": final_model,
        "scheme": str(lw_raw.get("scheme", "demo_time_phase")),
        "weights": loss_weights,
        "note": str(lw_raw.get("note", "")),
    }

    return lunch, groups, weekend, loss_weighting, warnings


def _model_payload(
    windows: list[dict[str, Any]],
    lunch: dict[str, Any],
    groups: list[dict[str, Any]],
    weekend: dict[str, bool],
    loss_weighting: dict[str, Any],
) -> dict[str, Any]:
    """
    只哈希会影响「特征/训练数据」的字段。

    不含 avg_service_seconds/servers：服务时长只影响「人数 -> 等待」，
    不应因为改服务时长就强制重训模型；脚本 4 会单独校验服务配置。
    """
    return {
        "windows": [
            {
                "id": w["id"],
                "category": w["category"],
                "grade_affinity": {
                    gid: w["grade_affinity"][gid] for gid in sorted(w["grade_affinity"])
                },
            }
            for w in windows
        ],
        "lunch": {
            "start": lunch["start"],
            "end": lunch["end"],
            "overflow_policy": lunch["overflow_policy"],
            "total_demand_per_day": lunch["total_demand_per_day"],
        },
        "groups": [
            {
                "id": g["id"],
                "release_time": g["release_time"],
                "weight": round(float(g["weight_effective"]), 12),
                "delay_mean_min": g["delay_mean_min"],
                "delay_sigma_min": g["delay_sigma_min"],
            }
            for g in groups
        ],
        "weekend": weekend,
        "loss_weighting": {
            "enabled": loss_weighting["enabled"],
            "final_model": loss_weighting["final_model"],
            "weights": loss_weighting["weights"],
        },
    }


def _service_payload(windows: list[dict[str, Any]]) -> dict[str, Any]:
    """只哈希「人数 -> 等待」的运行时参数，不含任何需求/特征字段。"""
    return {
        "windows": [
            {
                "id": w["id"],
                "avg_service_seconds": w["avg_service_seconds"],
                "servers": w["servers"],
            }
            for w in windows
        ]
    }


def _digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    ).hexdigest()[:16]


def load_configs(
    windows_path: Path | None = None,
    grades_path: Path | None = None,
    require_ready: bool = False,
) -> dict[str, Any]:
    """
    读取并校验两份配置，返回脚本可直接使用的字典。

    require_ready=True 时：
      - meta.status 必须是 confirmed；
      - overflow_policy 不能是 unset；
      - 所有窗口 servers 必须是 1（当前只实现 M/M/1）。
    """
    windows_path = Path(windows_path) if windows_path else DEFAULT_WINDOWS_PATH
    grades_path = Path(grades_path) if grades_path else DEFAULT_GRADES_PATH

    windows_data = _load_json(windows_path)
    grades_data = _load_json(grades_path)

    for name, data in (("windows.json", windows_data), ("grades.json", grades_data)):
        version = data.get("schema_version")
        if version != 1:
            raise ConfigError(f"{name} 的 schema_version 必须是 1，收到 {version!r}")

    windows = _validate_windows(windows_data)
    lunch, groups, weekend, loss_weighting, warnings = _validate_grades(
        grades_data, windows
    )

    statuses = {
        str(windows_data.get("meta", {}).get("status", "")),
        str(grades_data.get("meta", {}).get("status", "")),
    }
    if require_ready:
        if "confirmed" not in statuses or statuses != {"confirmed"}:
            raise ConfigError(
                f"配置仍是 demo（status={sorted(statuses)}）；"
                "换成真实值后把两份文件的 meta.status 都改成 confirmed"
            )
        if lunch["overflow_policy"] == "unset":
            raise ConfigError(
                "生成前必须确认 lunch.overflow_policy：extend 或 truncate；"
                "不能保持 unset"
            )
        multi = [w for w in windows if w["servers"] != 1]
        if multi:
            raise ConfigError(
                "当前 calculate_wait 是 M/M/1，只支持 servers=1；"
                f"以下窗口是多服务台：{[(w['id'], w['servers']) for w in multi]}。"
                "需要先实现 M/M/c 再生成。"
            )
    elif any(w["servers"] != 1 for w in windows):
        warnings.append(
            "有窗口 servers>1，但当前只实现 M/M/1；接线生成前必须确认是否要改 M/M/c。"
        )

    meals = {
        "早餐": BREAKFAST,
        "午餐": (lunch["start_min"], lunch["end_min"]),
        "晚餐": DINNER,
    }

    affinity_by_group: dict[str, dict[int, float]] = {
        g["id"]: {w["id"]: float(w["grade_affinity"][g["id"]]) for w in windows}
        for g in groups
    }

    model_payload = _model_payload(
        windows, lunch, groups, weekend, loss_weighting
    )
    service_payload = _service_payload(windows)

    return {
        "windows": {w["id"]: w for w in windows},
        "window_order": [w["id"] for w in windows],
        "categories": sorted({w["category"] for w in windows}),
        "groups": sorted(groups, key=lambda g: (g["release_min"], g["id"])),
        "release_phase_labels": [
            RELEASE_PHASE_NONE,
            *[
                g["release_time"]
                for g in sorted(groups, key=lambda g: (g["release_min"], g["id"]))
            ],
        ],
        "lunch": lunch,
        "weekend": weekend,
        "loss_weighting": loss_weighting,
        "meals": meals,
        "affinity_by_group": affinity_by_group,
        "config_hash": _digest(
            {"model": model_payload, "service": service_payload}
        ),
        "model_config_hash": _digest(model_payload),
        "service_config_hash": _digest(service_payload),
        "statuses": sorted(statuses),
        "warnings": warnings,
        "paths": {"windows": str(windows_path), "grades": str(grades_path)},
    }


# ---------------------------------------------------------------------------
# 供 1/2/4 复用的时间口径
# ---------------------------------------------------------------------------
def meal_of_minute(minute_of_day: int, meals: dict[str, tuple[int, int]]) -> str:
    for name, (start, end) in meals.items():
        if start <= minute_of_day < end:
            return name
    return "其他"


def meal_progress(minute_of_day: int, meals: dict[str, tuple[int, int]]) -> float:
    for name, (start, end) in meals.items():
        if start <= minute_of_day < end:
            return (minute_of_day - start) / float(end - start)
    return 0.0


def is_meal_served(
    weekday: int,
    meal: str,
    weekend: dict[str, bool] | None = None,
) -> bool:
    """工作日全供餐；周末看 weekend 配置（当前 demo 为全部关闭）。"""
    if weekday < 5:
        return True
    if not weekend:
        return True
    return bool(weekend.get(meal, False))


def release_phase_for(
    minute_of_day: int,
    lunch: dict[str, Any],
    groups: list[dict[str, Any]],
    weekday: int = 0,
    weekend: dict[str, bool] | None = None,
) -> tuple[str, float]:
    """
    返回 (release_phase, minutes_since_release)。

    - 周末且午餐不供餐：("none", 0.0)；
    - 不在午餐时段：("none", 0.0)；
    - 午餐内但还没到第一次放饭：("none", 0.0)；
    - 否则取 release_time <= 当前时刻的最近一组，分钟数非负。
    """
    if not is_meal_served(weekday, "午餐", weekend):
        return RELEASE_PHASE_NONE, 0.0
    if not (lunch["start_min"] <= minute_of_day < lunch["end_min"]):
        return RELEASE_PHASE_NONE, 0.0
    eligible = [g for g in groups if g["release_min"] <= minute_of_day]
    if not eligible:
        return RELEASE_PHASE_NONE, 0.0
    group = max(eligible, key=lambda g: (g["release_min"], g["id"]))
    return group["release_time"], float(minute_of_day - group["release_min"])


def _norm_cdf(x: float, mean: float, sigma: float) -> float:
    return 0.5 * (1.0 + math.erf((x - mean) / (sigma * math.sqrt(2.0))))


def delay_bucket_prob(
    delay_mean_min: float,
    delay_sigma_min: float,
    bucket_start_min: float,
    bucket_minutes: float = 5.0,
) -> float:
    """
    「0 处截断的正态分布」落在 [bucket_start, bucket_start+bucket_minutes) 的概率。

    例：release 11:40、delay_mean=4、sigma=3，桶 11:40-11:45 对应
    bucket_start_min=0；桶 11:45-11:50 对应 5。三组所有桶的概率之和应约等于 1。
    """
    if delay_sigma_min <= 0:
        raise ValueError("delay_sigma_min 必须大于 0")
    hi = bucket_start_min + bucket_minutes
    if hi <= 0:
        return 0.0
    lo = max(0.0, bucket_start_min)
    normalizer = 1.0 - _norm_cdf(0.0, delay_mean_min, delay_sigma_min)
    if normalizer <= 1e-12:
        return 0.0
    mass = _norm_cdf(hi, delay_mean_min, delay_sigma_min) - _norm_cdf(
        lo, delay_mean_min, delay_sigma_min
    )
    return max(0.0, mass) / normalizer


def delay_tail_prob(
    delay_mean_min: float,
    delay_sigma_min: float,
    cutoff_min: float,
) -> float:
    """延迟超过 cutoff_min 的概率（0 处截断后归一化），用于判断 12:50 截断损失。"""
    if delay_sigma_min <= 0:
        raise ValueError("delay_sigma_min 必须大于 0")
    normalizer = 1.0 - _norm_cdf(0.0, delay_mean_min, delay_sigma_min)
    if normalizer <= 1e-12:
        return 0.0
    tail = 1.0 - _norm_cdf(cutoff_min, delay_mean_min, delay_sigma_min)
    return max(0.0, tail) / normalizer


# ---------------------------------------------------------------------------
# 自检/预览
# ---------------------------------------------------------------------------
def _print_config_summary(cfg: dict[str, Any]) -> None:
    lunch = cfg["lunch"]
    print("=" * 78)
    print("traffic/config 预览（DEMO，不是实测值）")
    print("=" * 78)
    print(
        f"配置哈希：{cfg['config_hash']}  "
        f"model={cfg['model_config_hash']}  service={cfg['service_config_hash']}  "
        f"status={cfg['statuses']}"
    )
    print(
        f"午餐时段：{lunch['start']}–{lunch['end']}  "
        f"overflow_policy={lunch['overflow_policy']}  "
        f"total_demand_per_day={lunch['total_demand_per_day']:g}"
    )

    print("\n窗口服务时长（demo）：")
    print(f"{'id':>2} {'name':<8} {'category':<10} {'sec':>6} {'servers':>8} {'cap/5min':>9}")
    for wid in cfg["window_order"]:
        w = cfg["windows"][wid]
        print(
            f"{wid:>2} {w['name']:<8} {w['category']:<10} "
            f"{w['avg_service_seconds']:>6.1f} {w['servers']:>8} "
            f"{300.0 / w['avg_service_seconds']:>9.2f}"
        )

    print("\n年级错峰（demo）：")
    print(f"{'id':<4} {'grades':<14} {'release':>7} {'weight':>8} {'delay_mean':>10} {'delay_sd':>9}")
    for g in cfg["groups"]:
        print(
            f"{g['id']:<4} {'/'.join(g['grades']):<14} {g['release_time']:>7} "
            f"{g['weight_effective']:>8.4f} {g['delay_mean_min']:>10.1f} "
            f"{g['delay_sigma_min']:>9.1f}"
        )

    print("\n年级 -> 窗口亲和度（每行和应为 1）：")
    for g in cfg["groups"]:
        shares = cfg["affinity_by_group"][g["id"]]
        values = "  ".join(f"{wid}:{shares[wid]:.2f}" for wid in cfg["window_order"])
        print(f"  {g['id']}: {values}  sum={sum(shares.values()):.6f}")

    weekend = cfg["weekend"]
    print(
        "\n周末供餐："
        + "，".join(f"{meal}={'开' if weekend[meal] else '关'}" for meal in ("早餐", "午餐", "晚餐"))
    )
    lw = cfg["loss_weighting"]
    print(
        f"损失加权：enabled={lw['enabled']}  final_model={lw['final_model']}  "
        f"weights={lw['weights']}"
    )

    print("\n最晚组在午餐结束之后的延迟尾部（截断损失检查）：")
    last = max(cfg["groups"], key=lambda g: g["release_min"])
    cutoff = lunch["end_min"] - last["release_min"]
    tail = delay_tail_prob(
        last["delay_mean_min"], last["delay_sigma_min"], cutoff
    )
    print(
        f"  最晚组 {last['id']} release={last['release_time']}，"
        f"距 {lunch['end']} 还有 {cutoff} 分钟；"
        f"延迟超过 {cutoff} 分钟的概率 = {tail:.4%}"
    )

    if cfg["warnings"]:
        print("\n警告：")
        for warning in cfg["warnings"]:
            print(f"  - {warning}")


def _self_test(cfg: dict[str, Any] | None = None) -> int:
    cfg = cfg or load_configs()
    _print_config_summary(cfg)

    errors: list[str] = []

    # 权重和
    weight_sum = sum(g["weight_effective"] for g in cfg["groups"])
    if abs(weight_sum - 1.0) > 1e-6:
        errors.append(f"权重和={weight_sum}")

    # 亲和度和
    for g in cfg["groups"]:
        total = sum(cfg["affinity_by_group"][g["id"]].values())
        if abs(total - 1.0) > 1e-6:
            errors.append(f"{g['id']} 亲和度和={total}")

    # 慢窗口 > 快窗口
    services = [cfg["windows"][wid]["avg_service_seconds"] for wid in cfg["window_order"]]
    if max(services) <= min(services):
        errors.append("没有慢窗口/快窗口差异")

    # release_phase 口径
    lunch = cfg["lunch"]
    cases = [
        (11 * 60 + 35, "none", 0.0),
        (11 * 60 + 40, "11:40", 0.0),
        (11 * 60 + 55, "11:40", 15.0),
        (12 * 60 + 4, "11:40", 24.0),
        (12 * 60 + 5, "12:05", 0.0),
        (12 * 60 + 30, "12:30", 0.0),
        (12 * 60 + 49, "12:30", 19.0),
        (12 * 60 + 50, "12:30", 20.0),
        (13 * 60 + 9, "12:30", 39.0),
        (13 * 60 + 10, "none", 0.0),
    ]
    for minute, expected_phase, expected_delta in cases:
        phase, delta = release_phase_for(
            minute, lunch, cfg["groups"], weekday=0, weekend=cfg["weekend"]
        )
        if phase != expected_phase or abs(delta - expected_delta) > 1e-9:
            errors.append(
                f"{format_hhmm(minute)} -> ({phase},{delta})，"
                f"应为 ({expected_phase},{expected_delta})"
            )

    # 周末不供餐：周六午餐时段也必须返回 none
    weekend_phase, weekend_delta = release_phase_for(
        12 * 60 + 5, lunch, cfg["groups"], weekday=5, weekend=cfg["weekend"]
    )
    if weekend_phase != "none" or weekend_delta != 0.0:
        errors.append(
            f"周六 12:05 应返回 none/0，实际 ({weekend_phase},{weekend_delta})"
        )
    if not is_meal_served(0, "午餐", cfg["weekend"]):
        errors.append("工作日午餐应供餐")
    if is_meal_served(5, "午餐", cfg["weekend"]):
        errors.append("周六午餐按配置应停供")

    # 损失加权配置
    lw = cfg["loss_weighting"]
    if lw["final_model"] not in {"weighted", "unweighted"}:
        errors.append(f"final_model 非法：{lw['final_model']}")
    if any(value <= 0 for value in lw["weights"].values()):
        errors.append("loss_weighting.weights 必须全为正")

    # 延迟分布：0..60 分钟内应覆盖 99.99% 以上
    for g in cfg["groups"]:
        total = sum(
            delay_bucket_prob(
                g["delay_mean_min"],
                g["delay_sigma_min"],
                start,
                5.0,
            )
            for start in range(0, 60, 5)
        )
        if total < 0.9999:
            errors.append(f"{g['id']} 延迟 0..60 分钟概率和只有 {total:.6f}")
        if not (0.0 <= total <= 1.0 + 1e-9):
            errors.append(f"{g['id']} 延迟概率和越界 {total}")

    print("\n" + "-" * 78)
    if errors:
        print(f"配置自检失败 {len(errors)} 项：")
        for error in errors:
            print(f"  - {error}")
        return 1
    print("配置自检通过：权重和=1、亲和度和=1、release_phase 口径、延迟分布归一 ✅")
    print(
        "注意：权重/放饭时间/午餐结束/周末已确认；服务秒数、延迟、亲和度、"
        "总需求仍是 demo，不能当实测值对外汇报。"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="校验窗口/年级错峰配置（demo）")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="打印配置预览并校验权重/亲和度/时间口径/延迟分布",
    )
    parser.add_argument(
        "--require-ready",
        action="store_true",
        help="要求配置已确认（status=confirmed、overflow_policy 已定、servers=1）",
    )
    parser.add_argument("--windows", type=Path, default=None)
    parser.add_argument("--grades", type=Path, default=None)
    args = parser.parse_args()

    try:
        cfg = load_configs(
            args.windows,
            args.grades,
            require_ready=args.require_ready,
        )
    except ConfigError as exc:
        print(f"配置错误：{exc}")
        return 2

    if args.self_test:
        return _self_test(cfg)

    _print_config_summary(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

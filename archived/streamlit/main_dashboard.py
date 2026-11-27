"""人大附中智慧食堂综合调度中心 —— 总控大屏（Streamlit · 第一阶段）

设计目标
--------
1. 只做「总控网页」：排队 / 楼层 / 营养三个板块只呈现数据与状态，
   真实算法与硬件由合作方后续接入，接口位置全部预留。
2. 每个板块都有独立的 SQLite 数据表（data/canteen.db），
   页面只通过 load_xxx_data() 取数，未来换真实数据库只改这一层。
3. 深色指挥中心风格：无 emoji，全部使用内联 SVG 线条图标。

运行
----
    .venv/bin/streamlit run main_dashboard.py
"""

from __future__ import annotations

import html
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

# ============================================================
# 一、基础配置与常量
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "canteen.db"

APP_TITLE = "人大附中智慧食堂综合调度中心"
APP_SUBTITLE = "智慧食堂综合管理与健康分析系统 · 总控大屏"

# 拥挤度阈值（与排队模块共用同一套标准）
CROWD_THRESHOLD = 20
BUSY_THRESHOLD = 10
PEOPLE_PER_MINUTE = 2.6  # 约 23 秒打一份饭

# 营养评价维度（雷达图六轴）
NUTRITION_DIMENSIONS = ["蛋白质", "碳水化合物", "膳食纤维", "维生素", "钙铁锌", "脂肪控制"]

# 主题配色：深色指挥中心 / 浅色演示模式
THEMES = {
    "dark": {
        "name": "深色 · 指挥中心",
        "bg": "#060b14",
        "bg2": "#0a1424",
        "panel": "rgba(14,26,45,0.74)",
        "panel2": "rgba(8,16,29,0.86)",
        "line": "rgba(94,167,255,0.16)",
        "line2": "rgba(94,167,255,0.36)",
        "text": "#e8f0fb",
        "muted": "#8ba3c2",
        "dim": "#5d7690",
        "accent": "#38bdf8",
        "accent2": "#7c8cf8",
        "ok": "#2dd4a7",
        "warn": "#f5a524",
        "danger": "#fb5c72",
        "grid": "rgba(56,189,248,0.06)",
        "shadow": "0 18px 40px rgba(0,0,0,0.45)",
    },
    "light": {
        "name": "浅色 · 演示模式",
        "bg": "#eef3f9",
        "bg2": "#f8fbfe",
        "panel": "rgba(255,255,255,0.94)",
        "panel2": "#f3f8fd",
        "line": "rgba(12,74,110,0.14)",
        "line2": "rgba(12,74,110,0.30)",
        "text": "#0d2233",
        "muted": "#4a6480",
        "dim": "#8098ae",
        "accent": "#0a6ea8",
        "accent2": "#4f46e5",
        "ok": "#0f8a63",
        "warn": "#b45309",
        "danger": "#be123c",
        "grid": "rgba(10,110,168,0.05)",
        "shadow": "0 12px 28px rgba(15,45,75,0.10)",
    },
}

# ============================================================
# 二、SVG 图标库（线条风格，替代 emoji）
# ============================================================

ICONS: dict[str, str] = {
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>'
            '<rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/>',
    "queue": '<circle cx="9" cy="8" r="3.2"/><path d="M3.5 20v-1.6a4.4 4.4 0 0 1 4.4-4.4h2.2a4.4 4.4 0 0 1 4.4 4.4V20"/>'
             '<path d="M16.5 4.6a3.2 3.2 0 0 1 0 6.2"/><path d="M18 20v-1.6a4.4 4.4 0 0 0-2-3.7"/>',
    "floor": '<path d="M12 2.5 2.8 7 12 11.5 21.2 7 12 2.5z"/><path d="M2.8 12 12 16.5 21.2 12"/><path d="M2.8 17 12 21.5 21.2 17"/>',
    "nutrition": '<path d="M20.5 3.5c0 8.6-5.3 12-9.4 12-2.4 0-4.1-1.7-4.1-4.1 0-4.3 4.6-7.9 13.5-7.9z"/>'
                 '<path d="M3.5 20.5c1.2-4.6 4.2-7.6 8.2-8.9"/>',
    "camera": '<path d="M21 19.2a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9.4a2 2 0 0 1 2-2h2.6l1.6-2.6h5.6l1.6 2.6H19a2 2 0 0 1 2 2z"/>'
              '<circle cx="12" cy="13.6" r="3.6"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 6.8V12l3.6 2.2"/>',
    "alert": '<path d="M10.3 3.9 1.9 18a2 2 0 0 0 1.7 3h16.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'
             '<path d="M12 9v4.2"/><path d="M12 17h.01"/>',
    "database": '<ellipse cx="12" cy="5.5" rx="8.5" ry="3.2"/><path d="M3.5 5.5v13c0 1.8 3.8 3.2 8.5 3.2s8.5-1.4 8.5-3.2v-13"/>'
                '<path d="M3.5 12c0 1.8 3.8 3.2 8.5 3.2s8.5-1.4 8.5-3.2"/>',
    "server": '<rect x="3" y="3.5" width="18" height="6.5" rx="1.6"/><rect x="3" y="14" width="18" height="6.5" rx="1.6"/>'
              '<path d="M7 6.75h.01"/><path d="M7 17.25h.01"/>',
    "wifi": '<path d="M5 12.6a10 10 0 0 1 14 0"/><path d="M1.8 9.2a15 15 0 0 1 20.4 0"/>'
            '<path d="M8.4 16.1a5.4 5.4 0 0 1 7.2 0"/><path d="M12 19.8h.01"/>',
    "cpu": '<rect x="5.5" y="5.5" width="13" height="13" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/>'
           '<path d="M9 2.5v3M15 2.5v3M9 18.5v3M15 18.5v3M2.5 9h3M2.5 15h3M18.5 9h3M18.5 15h3"/>',
    "bell": '<path d="M18 8.5a6 6 0 0 0-12 0c0 6.5-2.5 8.5-2.5 8.5h17S18 15 18 8.5z"/><path d="M13.7 20.5a2 2 0 0 1-3.4 0"/>',
    "trend": '<path d="M3 17.5 9.5 11l4 4L21 7.5"/><path d="M15.5 7.5H21v5.5"/>',
    "pie": '<path d="M21 12a9 9 0 1 1-9-9v9z"/><path d="M21 8.6A9 9 0 0 0 15.4 3"/>',
    "seat": '<path d="M5 17.5v-5a2.5 2.5 0 0 1 2.5-2.5h9A2.5 2.5 0 0 1 19 12.5v5"/><path d="M3.5 17.5h17"/>'
            '<path d="M7.5 10V6.5A2 2 0 0 1 9.5 4.5h5a2 2 0 0 1 2 2V10"/>',
    "wallet": '<path d="M20.5 11V7.5H5.5a2 2 0 0 1 0-4h13V11"/><path d="M3.5 5.5v13a2 2 0 0 0 2 2h15v-5"/>'
              '<path d="M17.5 11.5a2 2 0 0 0 0 4h4v-4z"/>',
    "send": '<path d="M21.5 2.5 10.5 13.5"/><path d="M21.5 2.5 15 21.5l-4.5-8-8-4.5z"/>',
    "refresh": '<path d="M20.5 4v5.5H15"/><path d="M3.5 20v-5.5H9"/>'
               '<path d="M3.9 9.4a8.5 8.5 0 0 1 14-3.2l2.6 2.6"/><path d="M1.5 14.3l2.6 2.6a8.5 8.5 0 0 0 14-3.2"/>',
    "check": '<path d="M21 11.1V12a9 9 0 1 1-5.3-8.2"/><path d="M21 4 12 13.1l-2.8-2.8"/>',
    "shield": '<path d="M12 21.5s7.5-3.6 7.5-9.5V5.4L12 2.5 4.5 5.4v6.6c0 5.9 7.5 9.5 7.5 9.5z"/><path d="M9 12l2 2 4-4"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="16" rx="2"/><path d="M16 2.5v5M8 2.5v5M3.5 10.5h17"/>',
    "filter": '<path d="M21.5 3.5h-19l7.6 9v7.2l3.8 2V12.5z"/>',
    "layers": '<path d="M12 3 3 7.5 12 12l9-4.5L12 3z"/><path d="M3 12.5 12 17l9-4.5"/><path d="M3 17 12 21.5 21 17"/>',
    "user": '<circle cx="12" cy="8" r="3.6"/><path d="M4.5 20.5v-1.4a5 5 0 0 1 5-5h5a5 5 0 0 1 5 5v1.4"/>',
    "link": '<path d="M10 13.5a5 5 0 0 0 7 0l2.6-2.6a5 5 0 0 0-7-7L11 5.5"/>'
            '<path d="M14 10.5a5 5 0 0 0-7 0L4.4 13a5 5 0 0 0 7 7L13 18.5"/>',
    "radio": '<circle cx="12" cy="12" r="2.2"/><path d="M7.8 7.8a6 6 0 0 0 0 8.4"/><path d="M16.2 16.2a6 6 0 0 0 0-8.4"/>'
             '<path d="M4.9 4.9a10 10 0 0 0 0 14.2"/><path d="M19.1 19.1a10 10 0 0 0 0-14.2"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.5"/><path d="M12 3.5v3M12 17.5v3M3.5 12h3M17.5 12h3"/>',
    "download": '<path d="M12 3.5v12"/><path d="M7 10.5 12 15.5l5-5"/><path d="M4 20.5h16"/>',
}


def svg(name: str, size: int = 18, cls: str = "ico") -> str:
    """生成一个内联 SVG 图标（跟随文字颜色）。"""
    body = ICONS.get(name, ICONS["grid"])
    return (
        f'<svg class="{cls}" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )


# ============================================================
# 三、数据层：SQLite（每个板块一张表）
# ============================================================


def _d(day_offset: int = 0) -> str:
    """今天的日期字符串（可偏移）。"""
    return (datetime.now() + timedelta(days=day_offset)).strftime("%Y-%m-%d")


def _ts(minutes_ago: int = 0) -> str:
    """当前时间往前推 n 分钟。"""
    return (datetime.now() - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


STUDENTS = [
    ("S2023001", "王小明", "高二(3)班", "6221 0034", "男"),
    ("S2023002", "李佳怡", "高二(3)班", "6221 0117", "女"),
    ("S2023003", "陈子豪", "高二(3)班", "6221 0208", "男"),
    ("S2023004", "赵雨欣", "高一(1)班", "6221 0326", "女"),
    ("S2023005", "孙浩然", "高一(1)班", "6221 0415", "男"),
    ("S2023006", "周思远", "高一(2)班", "6221 0509", "男"),
    ("S2023007", "吴偲玥", "高一(2)班", "6221 0621", "女"),
    ("S2023008", "郑一诺", "高三(1)班", "6221 0712", "女"),
    ("S2023009", "冯启航", "高三(1)班", "6221 0803", "男"),
    ("S2023010", "许安琪", "高三(2)班", "6221 0918", "女"),
    ("S2023011", "林嘉树", "高三(2)班", "6221 1005", "男"),
    ("S2023012", "何若溪", "高二(1)班", "6221 1130", "女"),
]

DISHES = [
    ("D01", "宫保鸡丁盖饭", "盖饭", 620, 28.5, 78.0, 21.0, 4.2, 16.0, 42.0, 3.1, 14.0),
    ("D02", "土豆牛肉盖饭", "盖饭", 680, 31.0, 82.0, 24.0, 3.8, 12.0, 46.0, 3.6, 16.0),
    ("D03", "番茄鸡蛋面", "面食", 540, 20.5, 78.0, 14.0, 3.1, 22.0, 58.0, 2.4, 11.0),
    ("D04", "牛肉拉面", "面食", 610, 27.0, 84.0, 17.0, 2.9, 10.0, 38.0, 3.2, 13.0),
    ("D05", "鱼香肉丝盖饭", "盖饭", 650, 25.0, 80.0, 25.0, 3.4, 14.0, 40.0, 2.7, 14.0),
    ("D06", "清炒时蔬", "素菜", 120, 4.5, 12.0, 6.0, 3.6, 48.0, 68.0, 1.8, 5.0),
    ("D07", "香菇青菜", "素菜", 110, 3.8, 11.0, 5.4, 3.9, 42.0, 74.0, 1.6, 5.0),
    ("D08", "红烧排骨", "热菜", 580, 34.0, 22.0, 38.0, 1.2, 8.0, 26.0, 2.2, 15.0),
    ("D09", "香煎鸡胸", "热菜", 320, 42.0, 8.0, 12.0, 0.6, 6.0, 18.0, 1.4, 12.0),
    ("D10", "小米粥", "汤粥", 130, 4.0, 27.0, 1.2, 1.1, 5.0, 12.0, 1.2, 3.0),
    ("D11", "紫菜蛋花汤", "汤粥", 90, 6.5, 6.0, 4.0, 0.8, 12.0, 38.0, 1.1, 3.0),
    ("D12", "酸奶", "水果酸奶", 140, 6.0, 18.0, 4.5, 0.2, 8.0, 180.0, 0.2, 4.0),
    ("D13", "时令水果拼盘", "水果酸奶", 110, 1.2, 26.0, 0.4, 4.1, 62.0, 28.0, 0.7, 5.0),
    ("D14", "牛肉手抓饭", "清真窗口", 700, 33.0, 86.0, 24.0, 3.2, 11.0, 44.0, 3.8, 16.0),
    ("D15", "木耳炒山药", "素菜", 150, 3.2, 20.0, 6.0, 4.4, 30.0, 56.0, 1.9, 6.0),
    ("D16", "清蒸鱼", "热菜", 290, 32.0, 4.0, 16.0, 0.4, 9.0, 62.0, 1.0, 16.0),
]

WINDOWS = [
    (1, 1, "1号窗口 · 盖饭", "盖饭", "CAM-01"),
    (2, 1, "2号窗口 · 面食", "面食", "CAM-02"),
    (3, 1, "3号窗口 · 小炒", "热菜", "CAM-03"),
    (4, 2, "4号窗口 · 汤粥主食", "汤粥", "CAM-04"),
    (5, 2, "5号窗口 · 水果酸奶", "水果酸奶", "CAM-05"),
    (6, 3, "6号窗口 · 清真窗口", "清真窗口", "CAM-06"),
]

CAMERAS = [
    ("CAM-01", "一层 · 1号窗口", 1, 1, "1920×1080", 25, "在线", "正常"),
    ("CAM-02", "一层 · 2号窗口", 1, 2, "1920×1080", 25, "在线", "正常"),
    ("CAM-03", "一层 · 3号窗口", 1, 3, "1280×720", 25, "在线", "正常"),
    ("CAM-04", "二层 · 4号窗口", 2, 4, "1920×1080", 25, "在线", "正常"),
    ("CAM-05", "二层 · 5号窗口", 2, 5, "1280×720", 15, "在线", "码率偏低"),
    ("CAM-06", "三层 · 6号窗口", 3, 6, "1920×1080", 25, "在线", "正常"),
    ("CAM-07", "一层 · 入口通道", 1, None, "1920×1080", 25, "离线", "网络中断"),
    ("CAM-08", "三层 · 就餐区", 3, None, "1280×720", 0, "离线", "设备未上电"),
]


def _seed_database(conn: sqlite3.Connection) -> None:
    """首次运行生成演示数据（固定随机种子，保证每次演示结果一致）。"""
    rng = random.Random(20261115)
    cur = conn.cursor()

    # --- 学生 ---
    cur.executemany(
        "INSERT INTO students(student_id, name, class_name, card_no, gender) VALUES (?,?,?,?,?)",
        STUDENTS,
    )

    # --- 菜品（含营养素，营养分析模块的数据源） ---
    cur.executemany(
        "INSERT INTO dishes(dish_id, name, category, kcal, protein, carb, fat, fiber, vitamin, calcium, iron, price) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        DISHES,
    )

    # --- 窗口 / 摄像头 ---
    cur.executemany(
        "INSERT INTO windows(window_id, floor, name, category, camera_id) VALUES (?,?,?,?,?)",
        WINDOWS,
    )
    cur.executemany(
        "INSERT INTO cameras(camera_id, name, floor, window_id, resolution, fps, status, note) "
        "VALUES (?,?,?,?,?,?,?,?)",
        CAMERAS,
    )

    # --- 近 7 天点餐记录（营养模块 / 总览「今日就餐人次」的来源之一） ---
    dish_pool = {d[0]: d for d in DISHES}
    dish_ids = list(dish_pool)
    record_rows = []
    for day_offset in range(7, -1, -1):
        day = _d(-day_offset)
        for student in STUDENTS:
            sid = student[0]
            for meal_type, hour in (("早餐", 7), ("午餐", 12), ("晚餐", 17)):
                if meal_type == "早餐" and rng.random() < 0.35:
                    continue
                # 早餐一般 1 份，午餐/晚餐多为「主食 + 菜」2 份，这样日均摄入接近真实水平
                dish_count = 1 if meal_type == "早餐" else 2
                for _ in range(dish_count):
                    dish_id = rng.choice(dish_ids)
                    window_id = rng.randint(1, 6)
                    minute = rng.randint(0, 50)
                    record_rows.append(
                        (
                            sid,
                            window_id,
                            dish_id,
                            meal_type,
                            f"{day} {hour:02d}:{minute:02d}:00",
                            round(dish_pool[dish_id][11] * rng.uniform(0.95, 1.15), 1),
                        )
                    )
    cur.executemany(
        "INSERT INTO meal_records(student_id, window_id, dish_id, meal_type, ts, amount) "
        "VALUES (?,?,?,?,?,?)",
        record_rows,
    )

    # --- 排队快照：最近 3 小时，每 10 分钟一次，6 个窗口 ---
    # 当前值写死，保证演示时「1号窗口拥挤」这条告警一定出现
    current_counts = {1: 23, 2: 8, 3: 5, 4: 3, 5: 12, 6: 6}
    snapshot_rows = []
    for step in range(18, -1, -1):  # 18 → 0，0 表示当前
        for window_id, now_count in current_counts.items():
            drift = rng.randint(-4, 4) * step / 18
            people = max(0, int(round(now_count + drift)))
            snapshot_rows.append(
                (
                    _ts(step * 10),
                    window_id,
                    people,
                    round(max(0.5, people / PEOPLE_PER_MINUTE), 1),
                )
            )
    cur.executemany(
        "INSERT INTO queue_snapshots(ts, window_id, people, wait_min) VALUES (?,?,?,?)",
        snapshot_rows,
    )

    # --- 楼层实时状态 + 分时人流 ---
    floor_now = {1: (402, 480), 2: (318, 520), 3: (190, 360)}
    for floor, (occupied, seats) in floor_now.items():
        diners = int(occupied * rng.uniform(1.15, 1.25))
        cur.execute(
            "INSERT INTO floor_stats(ts, floor, diners, seats, occupied) VALUES (?,?,?,?,?)",
            (_ts(2), floor, diners, seats, occupied),
        )
    hourly_profile = {7: 60, 8: 45, 9: 20, 10: 15, 11: 210, 12: 430, 13: 160,
                      14: 30, 15: 20, 16: 25, 17: 190, 18: 360, 19: 120, 20: 40}
    for hour, diners in hourly_profile.items():
        for floor in (1, 2, 3):
            share = {1: 0.46, 2: 0.33, 3: 0.21}[floor] * rng.uniform(0.9, 1.1)
            cur.execute(
                "INSERT INTO floor_flow(day, hour, floor, diners) VALUES (?,?,?,?)",
                (_d(), hour, floor, int(diners * share)),
            )

    # --- 近 7 天总览指标 ---
    daily = {6: (1180, 8.2, 6, 2), 5: (1240, 7.9, 6, 1), 4: (1310, 8.6, 8, 4),
             3: (1105, 7.2, 8, 1), 2: (1290, 8.1, 7, 2), 1: (1226, 7.6, 7, 3),
             0: (1286, 7.5, 6, 3)}
    for day_offset, (diners, wait, cams, alerts) in daily.items():
        cur.execute(
            "INSERT INTO daily_metrics(day, diners, avg_wait, online_cams, alerts) VALUES (?,?,?,?,?)",
            (_d(-day_offset), diners, wait, cams, alerts),
        )
    for hour, diners in hourly_profile.items():
        cur.execute(
            "INSERT INTO hourly_diners(day, hour, diners) VALUES (?,?,?)",
            (_d(), hour, diners),
        )

    # --- 告警 / 系统日志 ---
    alert_rows = [
        (_ts(2), "critical", "排队监控", "1号窗口当前拥挤，排队 23 人，超过 20 人阈值", 0),
        (_ts(18), "warning", "视频监控", "CAM-07（一层入口通道）心跳丢失，已持续 18 分钟", 0),
        (_ts(41), "warning", "排队监控", "5号窗口等待时间升至 5 分钟，触发关注阈值", 1),
        (_ts(75), "info", "营养分析", "高二(3)班营养周报生成完成，已推送 34 位家长", 1),
        (_ts(120), "info", "数据中台", "餐卡点餐记录同步完成，新增 1,286 条", 1),
        (_ts(180), "info", "系统自检", "调度中心自检通过，三模块接口响应正常", 1),
    ]
    cur.executemany(
        "INSERT INTO alerts(ts, level, source, message, handled) VALUES (?,?,?,?,?)",
        alert_rows,
    )

    # --- 营养分析：按点餐记录聚合出「每日营养」再打分（数据自洽，经得起追问） ---
    targets = {"kcal": 2000, "protein": 60, "carb": 300, "fat": 65, "fiber": 25, "vitamin": 100}
    daily_rows = []
    for student in STUDENTS:
        sid = student[0]
        for day_offset in range(7, -1, -1):
            day = _d(-day_offset)
            cur.execute(
                "SELECT d.kcal, d.protein, d.carb, d.fat, d.fiber, d.vitamin "
                "FROM meal_records m JOIN dishes d ON d.dish_id = m.dish_id "
                "WHERE m.student_id = ? AND substr(m.ts,1,10) = ?",
                (sid, day),
            )
            # 注意：fetchall() 只能读一次，必须先取出所有行再按列求和
            dish_rows = cur.fetchall()
            totals = [sum(r[i] for r in dish_rows) for i in range(6)]
            daily_rows.append((sid, day, *[round(v, 1) for v in totals]))
    cur.executemany(
        "INSERT INTO nutrition_daily(student_id, day, kcal, protein, carb, fat, fiber, vitamin) "
        "VALUES (?,?,?,?,?,?,?,?)",
        daily_rows,
    )

    week_label = datetime.now().strftime("%Y-W%W")
    for student in STUDENTS:
        sid = student[0]
        cur.execute(
            "SELECT AVG(kcal), AVG(protein), AVG(carb), AVG(fat), AVG(fiber), AVG(vitamin) "
            "FROM nutrition_daily WHERE student_id = ?",
            (sid,),
        )
        kcal, protein, carb, fat, fiber, vitamin = [v or 0 for v in cur.fetchone()]
        # 本周餐费 = 该生全部点餐金额之和（与 records 表自洽）
        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM meal_records WHERE student_id = ?", (sid,))
        week_cost = cur.fetchone()[0] or 0
        score = {
            "protein": min(100, protein / targets["protein"] * 100),
            "carb": min(100, carb / targets["carb"] * 100),
            "fiber": min(100, fiber / targets["fiber"] * 100),
            "vitamin": min(100, vitamin / targets["vitamin"] * 100),
            "minerals": min(100, (fiber / targets["fiber"] * 60 + vitamin / targets["vitamin"] * 40)),
            "fat_control": max(20, 100 - max(0, fat / targets["fat"] * 100 - 100) * 1.6),
        }
        cur.execute(
            "INSERT INTO nutrition_weekly(student_id, week, protein, carb, fiber, vitamin, "
            "minerals, fat_control, kcal_avg, cost, score) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                sid, week_label,
                round(score["protein"], 1), round(score["carb"], 1), round(score["fiber"], 1),
                round(score["vitamin"], 1), round(score["minerals"], 1), round(score["fat_control"], 1),
                round(kcal, 0), round(week_cost, 1),
                round(sum(score.values()) / len(score), 0),
            ),
        )

    # --- 推送记录 ---
    push_rows = [
        (_d(-6), "S2023001", "微信服务号", "成功", "第 44 周营养周报"),
        (_d(-6), "S2023002", "微信服务号", "成功", "第 44 周营养周报"),
        (_d(-6), "S2023007", "微信服务号", "失败", "家长未关注服务号"),
    ]
    cur.executemany(
        "INSERT INTO push_logs(day, student_id, channel, status, detail) VALUES (?,?,?,?,?)",
        push_rows,
    )

    # --- 组件状态（总览页「系统状态」用） ---
    comp_rows = [
        ("调度中心前端", "运行中", 12),
        ("排队检测接口", "待接入", 0),
        ("楼层汇总接口", "待接入", 0),
        ("营养数据接口", "模拟数据", 35),
        ("摄像头网关", "6/8 在线", 88),
        ("本地数据库", "运行中", 3),
    ]
    cur.executemany(
        "INSERT INTO system_status(component, status, latency_ms) VALUES (?,?,?)", comp_rows
    )

    conn.commit()


def init_database() -> None:
    """建库建表 + 首次灌入演示数据。整个流程只跑一次。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS students(
            student_id TEXT PRIMARY KEY, name TEXT, class_name TEXT, card_no TEXT, gender TEXT);
        CREATE TABLE IF NOT EXISTS dishes(
            dish_id TEXT PRIMARY KEY, name TEXT, category TEXT, kcal REAL, protein REAL, carb REAL,
            fat REAL, fiber REAL, vitamin REAL, calcium REAL, iron REAL, price REAL);
        CREATE TABLE IF NOT EXISTS windows(
            window_id INTEGER PRIMARY KEY, floor INTEGER, name TEXT, category TEXT, camera_id TEXT);
        CREATE TABLE IF NOT EXISTS cameras(
            camera_id TEXT PRIMARY KEY, name TEXT, floor INTEGER, window_id INTEGER,
            resolution TEXT, fps INTEGER, status TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS meal_records(
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT, window_id INTEGER, dish_id TEXT,
            meal_type TEXT, ts TEXT, amount REAL);
        CREATE TABLE IF NOT EXISTS queue_snapshots(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, window_id INTEGER, people INTEGER, wait_min REAL);
        CREATE TABLE IF NOT EXISTS floor_stats(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, floor INTEGER, diners INTEGER,
            seats INTEGER, occupied INTEGER);
        CREATE TABLE IF NOT EXISTS floor_flow(
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, hour INTEGER, floor INTEGER, diners INTEGER);
        CREATE TABLE IF NOT EXISTS daily_metrics(
            day TEXT PRIMARY KEY, diners INTEGER, avg_wait REAL, online_cams INTEGER, alerts INTEGER);
        CREATE TABLE IF NOT EXISTS hourly_diners(day TEXT, hour INTEGER, diners INTEGER);
        CREATE TABLE IF NOT EXISTS alerts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, level TEXT, source TEXT, message TEXT, handled INTEGER);
        CREATE TABLE IF NOT EXISTS nutrition_daily(
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT, day TEXT, kcal REAL, protein REAL,
            carb REAL, fat REAL, fiber REAL, vitamin REAL);
        CREATE TABLE IF NOT EXISTS nutrition_weekly(
            id INTEGER PRIMARY KEY AUTOINCREMENT, student_id TEXT, week TEXT, protein REAL, carb REAL,
            fiber REAL, vitamin REAL, minerals REAL, fat_control REAL, kcal_avg REAL, cost REAL, score REAL);
        CREATE TABLE IF NOT EXISTS push_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, student_id TEXT, channel TEXT, status TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS system_status(
            component TEXT PRIMARY KEY, status TEXT, latency_ms INTEGER);
        """
    )
    cur.execute("SELECT COUNT(*) FROM students")
    if cur.fetchone()[0] == 0:
        _seed_database(conn)
    conn.close()


@st.cache_resource(show_spinner=False)
def ensure_database() -> str:
    init_database()
    return str(DB_PATH)


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    """统一查询入口：页面里所有数字都从这里来。"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def execute(sql: str, params: tuple = ()) -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


# ============================================================
# 四、数据适配层：页面只认识这些 load_xxx_data()
#     【接口预留】未来接入真实系统时，只改这一层的函数体，页面代码不用动。
# ============================================================


def crowd_level(people: int) -> str:
    if people >= CROWD_THRESHOLD:
        return "拥挤"
    if people >= BUSY_THRESHOLD:
        return "一般"
    return "通畅"


def estimate_wait(people: int) -> str:
    return f"约 {max(1, round(people / PEOPLE_PER_MINUTE))} 分钟"


def load_overview_data() -> dict:
    """总览页：今日指标、环比、分时人流、模块状态、告警。"""
    today = query("SELECT * FROM daily_metrics WHERE day = ?", (_d(),))
    yday = query("SELECT * FROM daily_metrics WHERE day = ?", (_d(-1),))
    today = dict(today[0]) if today else {"diners": 0, "avg_wait": 0, "online_cams": 0, "alerts": 0}
    yday = dict(yday[0]) if yday else today

    queue_now = query(
        "SELECT q.window_id, w.name, q.people, q.wait_min FROM queue_snapshots q "
        "JOIN windows w ON w.window_id = q.window_id "
        "WHERE q.ts = (SELECT MAX(ts) FROM queue_snapshots) ORDER BY q.window_id"
    )
    total_people = sum(r["people"] for r in queue_now)
    crowded = [r["name"] for r in queue_now if r["people"] >= CROWD_THRESHOLD]

    hourly = query("SELECT hour, diners FROM hourly_diners WHERE day = ? ORDER BY hour", (_d(),))
    modules = query("SELECT component, status, latency_ms FROM system_status")
    alerts = query("SELECT ts, level, source, message, handled FROM alerts ORDER BY id DESC LIMIT 5")
    floors = query("SELECT * FROM floor_stats ORDER BY floor")

    return {
        "today": today,
        "yesterday": yday,
        "queue": [dict(r) for r in queue_now],
        "queue_total": total_people,
        "crowded_windows": crowded,
        "avg_wait_now": round(sum(r["wait_min"] for r in queue_now) / max(1, len(queue_now)), 1),
        "hourly": [dict(r) for r in hourly],
        "modules": [dict(r) for r in modules],
        "alerts": [dict(r) for r in alerts],
        "floors": [dict(r) for r in floors],
    }


def load_queue_data() -> dict:
    """排队页：当前各窗口人数、今日趋势、摄像头状态。

    【接口预留】此处未来替换为真实 CV 算法接口：
        真实落地时由 partner 的 YOLO 服务写入 queue_snapshots 表（或直接返回同结构数据），
        本页面代码无需改动。
    """
    latest_ts = query("SELECT MAX(ts) AS ts FROM queue_snapshots")[0]["ts"]
    rows = query(
        "SELECT w.window_id, w.name, w.floor, q.people, q.wait_min "
        "FROM queue_snapshots q JOIN windows w ON w.window_id = q.window_id "
        "WHERE q.ts = ? ORDER BY q.window_id",
        (latest_ts,),
    )
    windows = [
        {
            "窗口": r["name"],
            "楼层": r["floor"],
            "排队人数": r["people"],
            "预计等待": estimate_wait(r["people"]),
            "拥挤度": crowd_level(r["people"]),
        }
        for r in rows
    ]
    trend = query(
        "SELECT ts, window_id, people FROM queue_snapshots ORDER BY ts"
    )
    cameras = query("SELECT * FROM cameras ORDER BY camera_id")
    return {
        "updated_at": latest_ts,
        "windows": windows,
        "total": sum(w["排队人数"] for w in windows),
        "trend": [dict(r) for r in trend],
        "cameras": [dict(r) for r in cameras],
    }


def load_floor_data() -> dict:
    """楼层页：各楼层实时占用 + 分时人流 + 分流建议。

    【接口预留】此处未来汇总多个区域（多路摄像头）的人流数据，
        再由分流算法给出建议；当前为模拟数据。
    """
    stats = query("SELECT * FROM floor_stats ORDER BY floor")
    flow = query("SELECT hour, floor, diners FROM floor_flow WHERE day = ? ORDER BY hour", (_d(),))
    floor_names = {1: "一楼", 2: "二楼", 3: "三楼"}
    rows = []
    for r in stats:
        usage = r["occupied"] / r["seats"] * 100 if r["seats"] else 0
        rows.append(
            {
                "楼层": floor_names.get(r["floor"], f"{r['floor']}楼"),
                "floor": r["floor"],
                "座位数": r["seats"],
                "在座人数": r["occupied"],
                "座位使用率": round(usage, 1),
                "就餐总人数": r["diners"],
            }
        )
    # 分流建议：在座率最低、等待最短的楼层优先
    best = min(rows, key=lambda x: x["座位使用率"]) if rows else None
    return {
        "floors": rows,
        "flow": [dict(r) for r in flow],
        "best": best,
        "total_diners": sum(r["就餐总人数"] for r in rows),
    }


def load_student_list() -> list[str]:
    return [f"{r['class_name']} · {r['name']}" for r in query("SELECT * FROM students ORDER BY student_id")]


def load_nutrition_data(student_label: str) -> dict:
    """营养页：按学号查询本周点餐与营养得分。

    【接口预留】此处未来接入餐卡数据库：把下面的查询换成学校餐卡系统的真实表即可。
    """
    name = student_label.split("·")[-1].strip() if student_label else ""
    student = query("SELECT * FROM students WHERE name = ?", (name,))
    if not student:
        student = query("SELECT * FROM students ORDER BY student_id LIMIT 1")
    student = dict(student[0])
    sid = student["student_id"]

    weekly = query("SELECT * FROM nutrition_weekly WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,))
    weekly = dict(weekly[0]) if weekly else {}
    daily = query("SELECT * FROM nutrition_daily WHERE student_id = ? ORDER BY day", (sid,))
    records = query(
        "SELECT m.ts, m.meal_type, d.name, d.kcal, m.amount FROM meal_records m "
        "JOIN dishes d ON d.dish_id = m.dish_id WHERE m.student_id = ? "
        "ORDER BY m.ts DESC LIMIT 10",
        (sid,),
    )
    pushes = query(
        "SELECT p.day, p.channel, p.status, p.detail FROM push_logs p WHERE p.student_id = ? "
        "ORDER BY p.day DESC LIMIT 5",
        (sid,),
    )
    return {
        "student": student,
        "weekly": weekly,
        "daily": [dict(r) for r in daily],
        "records": [dict(r) for r in records],
        "pushes": [dict(r) for r in pushes],
        "week_label": weekly.get("week", datetime.now().strftime("%Y-W%W")),
    }


# ============================================================
# 五、视觉层：CSS 变量 + 组件渲染（全部使用 SVG 图标，不使用 emoji）
# ============================================================

STATIC_CSS = """
<style>
:root{--bg:#060b14;--bg2:#0a1424;--panel:rgba(14,26,45,.74);--panel2:rgba(8,16,29,.86);
--line:rgba(94,167,255,.16);--line2:rgba(94,167,255,.36);--text:#e8f0fb;--muted:#8ba3c2;
--dim:#5d7690;--accent:#38bdf8;--accent2:#7c8cf8;--ok:#2dd4a7;--warn:#f5a524;--danger:#fb5c72;
--grid:rgba(56,189,248,.06);--shadow:0 18px 40px rgba(0,0,0,.45);}

html,body,.stApp,[class*="st-"]{
  font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;}
.stApp{background:
  radial-gradient(1100px 520px at 12% -10%,color-mix(in srgb,var(--accent) 16%,transparent),transparent 62%),
  radial-gradient(900px 460px at 92% 0%,color-mix(in srgb,var(--accent2) 14%,transparent),transparent 58%),
  var(--bg);color:var(--text);}
.stApp::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
  background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);
  background-size:44px 44px;
  mask-image:radial-gradient(1200px 700px at 50% -10%,#000 20%,transparent 78%);}
[data-testid="stMain"] .block-container{position:relative;z-index:1;padding-top:1.2rem;padding-bottom:2rem;max-width:1500px;}
header[data-testid="stHeader"]{background:transparent;}
[data-testid="stToolbar"],[data-testid="stAppDeployButton"]{display:none!important;}
#MainMenu{visibility:hidden;}

/* ---------- 侧边栏 ---------- */
section[data-testid="stSidebar"]{background:linear-gradient(180deg,var(--bg2),var(--bg));
  border-right:1px solid var(--line);}
section[data-testid="stSidebar"] .block-container{padding-top:1.4rem;}
.brand{display:flex;gap:12px;align-items:center;margin:2px 0 6px;}
.brand-mark{width:38px;height:38px;border-radius:12px;display:flex;align-items:center;justify-content:center;
  color:var(--accent);border:1px solid var(--line2);background:color-mix(in srgb,var(--accent) 12%,transparent);
  box-shadow:0 0 22px color-mix(in srgb,var(--accent) 22%,transparent);}
.brand-t{font-size:15px;font-weight:700;letter-spacing:.02em;}
.brand-s{font-size:11px;color:var(--dim);letter-spacing:.12em;text-transform:uppercase;}
.side-label{font-size:11px;letter-spacing:.16em;color:var(--dim);text-transform:uppercase;margin:14px 0 6px;}
.side-stat{display:flex;justify-content:space-between;align-items:center;font-size:12.5px;
  padding:7px 10px;border-radius:9px;border:1px solid var(--line);margin-bottom:6px;
  background:color-mix(in srgb,var(--accent) 4%,transparent);color:var(--muted);}
.side-stat b{color:var(--text);font-weight:600;}

[data-testid="stSidebar"] [role="radiogroup"]{gap:5px;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]{width:100%;padding:9px 11px;border-radius:10px;
  border:1px solid transparent;transition:all .16s ease;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] p{font-size:13.5px;letter-spacing:.02em;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:hover{
  background:color-mix(in srgb,var(--accent) 9%,transparent);border-color:var(--line);}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:has(input:checked){
  background:linear-gradient(90deg,color-mix(in srgb,var(--accent) 22%,transparent),transparent);
  border-color:var(--line2);box-shadow:inset 2px 0 0 var(--accent);}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] div:first-child{display:none;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] p{color:var(--muted)!important;font-weight:500;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:hover p{color:var(--text)!important;}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:has(input:checked) p{color:var(--text)!important;font-weight:650;}
[data-testid="stSidebarCollapseButton"],[data-testid="stSidebarResizeHandle"]{display:none!important;}

/* ---------- 顶部标题 ---------- */
.hero{position:relative;overflow:hidden;border-radius:20px;padding:24px 28px;margin:4px 0 14px;
  background:linear-gradient(120deg,color-mix(in srgb,var(--accent) 15%,transparent),
    color-mix(in srgb,var(--accent2) 11%,transparent) 48%,transparent 78%),var(--panel);
  border:1px solid var(--line2);box-shadow:var(--shadow);}
.hero::after{content:"";position:absolute;inset:0;pointer-events:none;
  background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);
  background-size:36px 36px;
  mask-image:radial-gradient(520px 240px at 18% 0%,#000,transparent);}
.hero-inner{position:relative;display:flex;justify-content:space-between;gap:28px;align-items:center;flex-wrap:wrap;}
.hero-tag{display:inline-flex;align-items:center;gap:8px;font-size:11.5px;letter-spacing:.18em;
  color:var(--accent);text-transform:uppercase;border:1px solid var(--line2);border-radius:999px;
  padding:4px 12px;background:color-mix(in srgb,var(--accent) 10%,transparent);}
.hero h1{margin:14px 0 6px;font-size:31px;line-height:1.22;letter-spacing:.01em;font-weight:750;color:var(--text);}
.hero p{margin:0;color:var(--muted);font-size:13.5px;letter-spacing:.02em;}
.hero-chips{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap;}
.hero-right{display:flex;gap:12px;flex-wrap:wrap;}
.hero-stat{min-width:118px;padding:12px 14px;border-radius:14px;border:1px solid var(--line);
  background:color-mix(in srgb,var(--bg2) 70%,transparent);}
.hero-stat .k{font-size:10.5px;letter-spacing:.14em;color:var(--dim);text-transform:uppercase;}
.hero-stat .v{font-size:20px;font-weight:700;margin-top:6px;font-variant-numeric:tabular-nums;}
.hero-stat .s{font-size:11px;color:var(--muted);margin-top:2px;}

/* ---------- 指标卡 ---------- */
.kpi{position:relative;overflow:hidden;padding:15px 17px;border-radius:16px;min-height:128px;
  background:var(--panel);border:1px solid var(--line);box-shadow:var(--shadow);}
.kpi::before{content:"";position:absolute;left:0;top:0;height:2px;width:100%;
  background:linear-gradient(90deg,var(--accent),color-mix(in srgb,var(--accent) 10%,transparent) 65%,transparent);}
.kpi-top{display:flex;align-items:center;gap:9px;color:var(--muted);font-size:12.5px;letter-spacing:.05em;}
.kpi-ico{width:28px;height:28px;border-radius:9px;display:inline-flex;align-items:center;justify-content:center;
  color:var(--accent);border:1px solid var(--line);background:color-mix(in srgb,var(--accent) 13%,transparent);}
.kpi-val{margin-top:12px;font-size:32px;font-weight:720;line-height:1.06;letter-spacing:-.01em;
  font-variant-numeric:tabular-nums;display:flex;align-items:baseline;gap:7px;}
.kpi-unit{font-size:12.5px;color:var(--muted);font-weight:500;}
.kpi-foot{margin-top:11px;display:flex;justify-content:space-between;align-items:center;gap:8px;
  font-size:11.5px;color:var(--dim);}

/* ---------- 标签 ---------- */
.badge{display:inline-flex;align-items:center;gap:5px;padding:2px 9px;border-radius:999px;
  font-size:11.5px;line-height:1.7;border:1px solid var(--line);color:var(--muted);
  background:color-mix(in srgb,var(--text) 4%,transparent);white-space:nowrap;}
.b-ok{color:var(--ok);border-color:color-mix(in srgb,var(--ok) 38%,transparent);
  background:color-mix(in srgb,var(--ok) 12%,transparent);}
.b-warn{color:var(--warn);border-color:color-mix(in srgb,var(--warn) 38%,transparent);
  background:color-mix(in srgb,var(--warn) 12%,transparent);}
.b-danger{color:var(--danger);border-color:color-mix(in srgb,var(--danger) 38%,transparent);
  background:color-mix(in srgb,var(--danger) 12%,transparent);}
.b-accent{color:var(--accent);border-color:var(--line2);background:color-mix(in srgb,var(--accent) 12%,transparent);}
.dot{width:7px;height:7px;border-radius:50%;display:inline-block;background:currentColor;
  box-shadow:0 0 0 3px color-mix(in srgb,currentColor 22%,transparent);}

/* ---------- 区块标题 ---------- */
.sec{display:flex;justify-content:space-between;align-items:flex-end;margin:20px 0 10px;gap:12px;}
.sec-l{display:flex;gap:10px;align-items:flex-start;}
.sec-ico{color:var(--accent);margin-top:2px;}
.sec-title{font-size:16px;font-weight:650;letter-spacing:.02em;color:var(--text);}
.sec-sub{font-size:11.5px;color:var(--dim);margin-top:3px;letter-spacing:.03em;}
.sec-r{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);white-space:nowrap;}

/* ---------- 面板 ---------- */
[data-testid="stVerticalBlockBorderWrapper"]{background:var(--panel);border:1px solid var(--line)!important;
  border-radius:16px;box-shadow:var(--shadow);}
[data-testid="stVerticalBlockBorderWrapper"] > div{padding:12px 16px 8px;}

/* ---------- 表格 ---------- */
.tbl-wrap{overflow-x:auto;}
.tbl{width:100%;border-collapse:separate;border-spacing:0;font-size:13px;}
.tbl th{text-align:left;padding:9px 12px;color:var(--dim);font-weight:500;font-size:11.5px;
  letter-spacing:.08em;text-transform:uppercase;border-bottom:1px solid var(--line2);
  background:color-mix(in srgb,var(--accent) 5%,transparent);white-space:nowrap;}
.tbl td{padding:10px 12px;border-bottom:1px solid var(--line);color:var(--text);white-space:nowrap;}
.tbl tr:last-child td{border-bottom:none;}
.tbl tbody tr:hover td{background:color-mix(in srgb,var(--accent) 6%,transparent);}
.tbl .num{font-variant-numeric:tabular-nums;text-align:right;}
.tbl .mono{font-family:"SF Mono",ui-monospace,Menlo,monospace;font-size:12.5px;color:var(--muted);}

/* ---------- 告警时间线 ---------- */
.tl{display:flex;flex-direction:column;gap:8px;}
.tl-item{display:grid;grid-template-columns:64px 74px 1fr;gap:10px;align-items:center;
  padding:8px 11px;border-radius:10px;border:1px solid var(--line);font-size:12.5px;
  background:color-mix(in srgb,var(--accent) 4%,transparent);}
.tl-item .t{color:var(--dim);font-family:"SF Mono",ui-monospace,monospace;font-size:11.5px;}
/* 下拉浮层跟随主题变量，避免深色大屏里弹出一块白底 */
div[data-baseweb="popover"] ul, div[data-baseweb="popover"] li,
div[data-baseweb="popover"] div[data-baseweb="menu"]{background:var(--panel2)!important;color:var(--text)!important}
div[data-baseweb="popover"] li:hover{background:var(--panel)!important}
.adv-list{display:flex;flex-direction:column}
.adv-item{display:flex;flex-direction:column;gap:3px;padding:10px 0;border-bottom:1px dashed var(--line)}
.adv-item:last-child{border-bottom:none}
.adv-k{font-size:12.5px;color:var(--warn);font-weight:600;letter-spacing:.3px}
.adv-v{font-size:12.5px;color:var(--muted);line-height:1.6}
.tl-item .m{color:var(--muted);overflow:hidden;text-overflow:ellipsis;}

/* ---------- 摄像头阵列 ---------- */
.cams{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;}
.cam{border:1px solid var(--line);border-radius:12px;padding:10px 11px;background:var(--panel2);}
.cam-h{display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--dim);}
.cam-name{font-size:12.5px;color:var(--text);margin-top:7px;font-weight:600;}
.cam-prev{height:56px;margin:9px 0;border-radius:8px;display:flex;align-items:center;justify-content:center;
  font-size:11px;color:var(--dim);letter-spacing:.06em;
  background:repeating-linear-gradient(135deg,color-mix(in srgb,var(--accent) 7%,transparent) 0 6px,transparent 6px 12px),
    color-mix(in srgb,var(--bg2) 80%,transparent);border:1px dashed var(--line);}
.cam-foot{display:flex;justify-content:space-between;font-size:11px;color:var(--dim);}

/* ---------- 进度条 ---------- */
.bar{height:6px;border-radius:999px;overflow:hidden;background:color-mix(in srgb,var(--text) 9%,transparent);}
.bar>i{display:block;height:100%;border-radius:999px;
  background:linear-gradient(90deg,var(--accent),var(--accent2));}
.bar.warn>i{background:linear-gradient(90deg,var(--warn),#f97316);}
.bar.danger>i{background:linear-gradient(90deg,var(--danger),#f97362);}
.bar-row{margin:11px 0;}
.bar-head{display:flex;justify-content:space-between;font-size:12px;color:var(--muted);margin-bottom:6px;}
.bar-head b{color:var(--text);font-variant-numeric:tabular-nums;}

/* ---------- 模块卡片 ---------- */
.mod{display:flex;justify-content:space-between;align-items:center;padding:11px 12px;border-radius:12px;
  border:1px solid var(--line);margin-bottom:8px;background:color-mix(in srgb,var(--accent) 4%,transparent);}
.mod-l{display:flex;align-items:center;gap:10px;}
.mod-ico{width:30px;height:30px;border-radius:9px;display:flex;align-items:center;justify-content:center;
  color:var(--accent);border:1px solid var(--line);background:color-mix(in srgb,var(--accent) 12%,transparent);}
.mod-t{font-size:13px;color:var(--text);}
.mod-s{font-size:11px;color:var(--dim);margin-top:2px;}

/* ---------- 建议卡 ---------- */
.advice{position:relative;overflow:hidden;border-radius:18px;padding:18px 22px;border:1px solid var(--line2);
  background:linear-gradient(120deg,color-mix(in srgb,var(--ok) 16%,transparent),transparent 62%),var(--panel);
  box-shadow:var(--shadow);}
.advice-k{font-size:11px;letter-spacing:.16em;color:var(--ok);text-transform:uppercase;}
.advice-t{font-size:24px;font-weight:720;margin:8px 0 6px;}
.advice-d{font-size:13px;color:var(--muted);line-height:1.7;}
.advice-meta{display:flex;gap:10px;margin-top:12px;flex-wrap:wrap;}

/* ---------- 页脚 ---------- */
.foot{display:flex;justify-content:space-between;align-items:center;margin-top:22px;padding-top:12px;
  border-top:1px solid var(--line);font-size:11.5px;color:var(--dim);letter-spacing:.04em;flex-wrap:wrap;gap:8px;}

/* ---------- Streamlit 控件微调 ---------- */
.stButton>button{background:linear-gradient(90deg,var(--accent),var(--accent2));color:#fff;border:none;
  border-radius:10px;font-weight:600;padding:.5rem 1.1rem;box-shadow:0 8px 22px color-mix(in srgb,var(--accent) 28%,transparent);}
.stButton>button:hover{filter:brightness(1.08);color:#fff;}
.stSelectbox div[data-baseweb="select"]>div{background:var(--panel2);border-color:var(--line);border-radius:10px;}
[data-testid="stWidgetLabel"] p{font-size:12.5px;color:var(--muted);letter-spacing:.04em;}
.stAlert{border-radius:12px;}
/* 深色主题下的提示条：统一底色，错误/警告用左侧色条区分 */
[data-testid="stAlertContainer"]{background:var(--panel2)!important;border:1px solid var(--line2)!important;
  border-left:3px solid var(--accent)!important;border-radius:12px!important;padding:2px 4px;}
[data-testid="stAlertContainer"] p,[data-testid="stAlertContainer"] div{color:var(--text)!important;}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]){background:color-mix(in srgb,var(--danger) 12%,var(--panel2))!important;
  border-left-color:var(--danger)!important;border-color:color-mix(in srgb,var(--danger) 34%,transparent)!important;}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]){background:color-mix(in srgb,var(--warn) 12%,var(--panel2))!important;
  border-left-color:var(--warn)!important;}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]){background:color-mix(in srgb,var(--ok) 12%,var(--panel2))!important;
  border-left-color:var(--ok)!important;}
[data-testid="stCaptionContainer"]{color:var(--dim)!important;}
.stSelectbox div[data-baseweb="select"] div{color:var(--text)!important;}
[data-testid="stExpander"] details{background:var(--panel);border:1px solid var(--line);border-radius:12px;}
[data-testid="stSidebar"] .stRadio>label{display:none;}
hr{border-color:var(--line);}
</style>
"""


def inject_theme(theme_key: str) -> dict:
    """把主题变量写进 CSS 变量，并注入全局样式。"""
    t = THEMES[theme_key]
    vars_css = (
        ":root{"
        f"--bg:{t['bg']};--bg2:{t['bg2']};--panel:{t['panel']};--panel2:{t['panel2']};"
        f"--line:{t['line']};--line2:{t['line2']};--text:{t['text']};--muted:{t['muted']};"
        f"--dim:{t['dim']};--accent:{t['accent']};--accent2:{t['accent2']};--ok:{t['ok']};"
        f"--warn:{t['warn']};--danger:{t['danger']};--grid:{t['grid']};--shadow:{t['shadow']};"
        "}"
    )
    st.markdown(f"<style>{vars_css}</style>", unsafe_allow_html=True)
    st.markdown(STATIC_CSS, unsafe_allow_html=True)
    return t


def page_header(t: dict, icon: str, crumbs: str, title: str, subtitle: str, stats: list[tuple[str, str, str]]) -> None:
    """子页面顶部标题条：面包屑 + 标题 + 三个右侧小指标。"""
    stat_html = "".join(
        f'<div class="hero-stat"><div class="k">{html.escape(k)}</div>'
        f'<div class="v">{html.escape(v)}</div><div class="s">{html.escape(s)}</div></div>'
        for k, v, s in stats
    )
    st.markdown(
        f"""<div class="hero"><div class="hero-inner">
        <div>
          <div class="hero-tag">{svg(icon, 13)} {html.escape(crumbs)}</div>
          <h1>{html.escape(title)}</h1>
          <p>{html.escape(subtitle)}</p>
        </div>
        <div class="hero-right">{stat_html}</div>
        </div></div>""",
        unsafe_allow_html=True,
    )


def section(t: dict, icon: str, title: str, sub: str = "", right: str = "") -> None:
    st.markdown(
        f"""<div class="sec"><div class="sec-l"><span class="sec-ico">{svg(icon, 17)}</span>
        <div><div class="sec-title">{html.escape(title)}</div>
        <div class="sec-sub">{html.escape(sub)}</div></div></div>
        <div class="sec-r">{html.escape(right)}</div></div>""",
        unsafe_allow_html=True,
    )


def kpi(t: dict, icon: str, label: str, value: str, unit: str, delta: str = "",
        delta_dir: str = "flat", source: str = "") -> None:
    """一张指标卡（HTML，不使用 st.metric，方便做科技感样式）。"""
    dcls = {"up": "b-ok", "down": "b-warn", "danger": "b-danger", "flat": ""}.get(delta_dir, "")
    dicon = {"up": "trend", "down": "trend", "danger": "alert", "flat": ""}.get(delta_dir, "")
    delta_html = (
        f'<span class="badge {dcls}">{svg(dicon, 12)} {html.escape(delta)}</span>' if delta else "<span></span>"
    )
    st.markdown(
        f"""<div class="kpi">
        <div class="kpi-top"><span class="kpi-ico">{svg(icon, 15)}</span>{html.escape(label)}</div>
        <div class="kpi-val">{html.escape(value)}<span class="kpi-unit">{html.escape(unit)}</span></div>
        <div class="kpi-foot">{delta_html}<span>{html.escape(source)}</span></div>
        </div>""",
        unsafe_allow_html=True,
    )


def table(headers: list[str], rows: list[list[str]], numeric: set[int] | None = None) -> None:
    """渲染一张 HTML 表格（比 st.dataframe 更贴合大屏风格）。"""
    numeric = numeric or set()
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = []
    for row in rows:
        cells = []
        for idx, cell in enumerate(row):
            text = str(cell)
            is_tag = text.startswith("@")
            cls = "num" if idx in numeric else ""
            if is_tag:
                kind = {"@ok": "b-ok", "@warn": "b-warn", "@danger": "b-danger", "@accent": "b-accent"}.get(
                    text.split("|")[0], ""
                )
                label = text.split("|")[-1]
                cells.append(f'<td><span class="badge {kind}">{html.escape(label)}</span></td>')
            else:
                cells.append(f'<td class="{cls}">{html.escape(text)}</td>')
        body.append("<tr>" + "".join(cells) + "</tr>")
    st.markdown(
        f'<div class="tbl-wrap"><table class="tbl"><thead><tr>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table></div>",
        unsafe_allow_html=True,
    )


def bar_row(label: str, value: float, suffix: str = "", tone: str = "") -> str:
    pct = max(0.0, min(100.0, value))
    tone_cls = f" {tone}" if tone else ""
    return (
        f'<div class="bar-row"><div class="bar-head"><span>{html.escape(label)}</span>'
        f"<b>{html.escape(suffix)}</b></div>"
        f'<div class="bar{tone_cls}"><i style="width:{pct:.1f}%"></i></div></div>'
    )


def camera_grid(cameras: list[dict]) -> None:
    cards = []
    for cam in cameras:
        online = cam["status"] == "在线"
        badge = (
            '<span class="badge b-ok"><span class="dot"></span>在线</span>'
            if online
            else '<span class="badge b-danger"><span class="dot"></span>离线</span>'
        )
        preview = "LIVE PREVIEW" if online else "NO SIGNAL"
        cards.append(
            f"""<div class="cam">
            <div class="cam-h"><span>{html.escape(cam['camera_id'])}</span>{badge}</div>
            <div class="cam-name">{html.escape(cam['name'])}</div>
            <div class="cam-prev">{html.escape(preview)}</div>
            <div class="cam-foot"><span>{html.escape(cam['resolution'])}</span>
            <span>{cam['fps']} FPS</span><span>{html.escape(cam['note'])}</span></div>
            </div>"""
        )
    st.markdown(f'<div class="cams">{"".join(cards)}</div>', unsafe_allow_html=True)


def timeline(alerts: list[dict]) -> None:
    level_map = {"critical": ("b-danger", "严重"), "warning": ("b-warn", "警告"), "info": ("b-accent", "提示")}
    items = []
    for a in alerts:
        cls, label = level_map.get(a["level"], ("b-accent", "提示"))
        clock = a["ts"][11:16]
        items.append(
            f"""<div class="tl-item">
            <span class="t">{html.escape(clock)}</span>
            <span><span class="badge {cls}">{label}</span></span>
            <span class="m">{html.escape(a['message'])}</span></div>"""
        )
    st.markdown(f'<div class="tl">{"".join(items)}</div>', unsafe_allow_html=True)


def nutrition_advice(weekly: dict) -> str:
    """按六维得分挑出最薄弱的两项，生成可执行的饮食建议（不依赖任何外部接口）。"""
    dims = [
        ("蛋白质", weekly.get("protein", 0), "每天加一份鸡蛋、牛奶或豆制品"),
        ("碳水化合物", weekly.get("carb", 0), "主食别只吃精米面，可搭配杂粮饭或玉米"),
        ("膳食纤维", weekly.get("fiber", 0), "每天一份深色蔬菜，外加一份水果"),
        ("维生素", weekly.get("vitamin", 0), "多选清炒时蔬，少选油炸类"),
        ("钙铁锌", weekly.get("minerals", 0), "每天一份奶制品，红肉每周 2-3 次"),
        ("脂肪控制", weekly.get("fat_control", 0), "少选油炸、红烧与重油菜品"),
    ]
    weakest = sorted(dims, key=lambda d: d[1])[:2]
    rows = "".join(
        f'<div class="adv-item"><span class="adv-k">{name} · {score:.0f} 分</span>'
        f'<span class="adv-v">{tip}</span></div>'
        for name, score, tip in weakest
    )
    return f'<div class="adv-list">{rows}</div>'


def footer(t: dict) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    st.markdown(
        f"""<div class="foot"><span>数据中台 · SQLite 本地库 · {html.escape(str(DB_PATH.name))}</span>
        <span>最后刷新 {now} · 三模块接口预留 · 第一阶段</span></div>""",
        unsafe_allow_html=True,
    )


# ============================================================
# 六、图表：统一 Plotly 科技风主题
# ============================================================


def style_fig(fig: go.Figure, t: dict, height: int = 320, legend: bool = True) -> go.Figure:
    fig.update_layout(
        height=height,
        margin=dict(l=8, r=8, t=26, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=t["muted"], size=12, family="-apple-system, PingFang SC, Microsoft YaHei, sans-serif"),
        colorway=[t["accent"], t["accent2"], t["ok"], t["warn"], t["danger"]],
        hoverlabel=dict(bgcolor=t["bg2"], bordercolor=t["line2"], font_color=t["text"]),
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, bgcolor="rgba(0,0,0,0)"),
    )
    fig.update_xaxes(
        showgrid=False, zeroline=False, linecolor=t["line"], tickfont=dict(color=t["dim"], size=11)
    )
    fig.update_yaxes(
        gridcolor=t["grid"], zeroline=False, linecolor="rgba(0,0,0,0)",
        tickfont=dict(color=t["dim"], size=11),
    )
    return fig


def fig_hourly(hourly: list[dict], t: dict) -> go.Figure:
    hours = [f"{h['hour']:02d}:00" for h in hourly]
    vals = [h["diners"] for h in hourly]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=hours, y=vals, mode="lines", fill="tozeroy", name="就餐人次",
            line=dict(color=t["accent"], width=2.4, shape="spline"),
            fillcolor="rgba(56,189,248,0.14)",
            hovertemplate="%{x}<br>%{y} 人次<extra></extra>",
        )
    )
    peak = max(vals) if vals else 0
    if vals:
        idx = vals.index(peak)
        fig.add_trace(
            go.Scatter(
                x=[hours[idx]], y=[peak], mode="markers+text", name="午高峰",
                marker=dict(size=9, color=t["warn"], line=dict(width=2, color=t["bg"])),
                text=[f"峰值 {peak}"], textposition="top center",
                textfont=dict(color=t["warn"], size=11), hoverinfo="skip",
            )
        )
    return style_fig(fig, t, height=300)


def fig_queue_bar(windows: list[dict], t: dict) -> go.Figure:
    names = [w["窗口"].replace("窗口 · ", "·").replace("窗口", "") for w in windows]
    vals = [w["排队人数"] for w in windows]
    colors = []
    for w in windows:
        lvl = w["拥挤度"]
        colors.append(t["danger"] if lvl == "拥挤" else t["warn"] if lvl == "一般" else t["ok"])
    fig = go.Figure(
        go.Bar(
            x=names, y=vals, marker=dict(color=colors, line=dict(width=0)),
            text=[f"{v} 人" for v in vals], textposition="outside",
            textfont=dict(color=t["muted"], size=11),
            hovertemplate="%{x}<br>排队 %{y} 人<extra></extra>", width=0.55,
        )
    )
    fig.add_hline(
        y=CROWD_THRESHOLD, line=dict(color=t["danger"], width=1.2, dash="dash"),
        annotation_text=f"拥挤阈值 {CROWD_THRESHOLD} 人",
        annotation_position="top right",
        annotation_font=dict(color=t["danger"], size=11),
    )
    fig.update_layout(bargap=0.35)
    fig.update_yaxes(range=[0, max(vals + [CROWD_THRESHOLD]) * 1.28])
    return style_fig(fig, t, height=320, legend=False)


def fig_queue_trend(trend: list[dict], t: dict) -> go.Figure:
    by_window: dict[int, list[dict]] = {}
    for r in trend:
        by_window.setdefault(r["window_id"], []).append(r)
    fig = go.Figure()
    palette = [t["accent"], t["accent2"], t["ok"], t["warn"], t["danger"], "#a78bfa"]
    for i, (wid, rows) in enumerate(sorted(by_window.items())):
        rows.sort(key=lambda x: x["ts"])
        fig.add_trace(
            go.Scatter(
                x=[r["ts"][11:16] for r in rows], y=[r["people"] for r in rows],
                mode="lines", name=f"{wid}号窗口",
                line=dict(width=2, color=palette[i % len(palette)]),
                hovertemplate="%{x}<br>%{y} 人<extra>" + f"{wid}号窗口" + "</extra>",
            )
        )
    fig.add_hline(y=CROWD_THRESHOLD, line=dict(color=t["danger"], width=1, dash="dot"))
    return style_fig(fig, t, height=300)


def fig_floor_donut(floors: list[dict], t: dict) -> go.Figure:
    labels = [f["楼层"] for f in floors]
    vals = [f["就餐总人数"] for f in floors]
    fig = go.Figure(
        go.Pie(
            labels=labels, values=vals, hole=0.62, sort=False,
            marker=dict(colors=[t["accent"], t["ok"], t["warn"]], line=dict(color=t["bg"], width=3)),
            textinfo="label+percent", textfont=dict(color=t["text"], size=12),
            hovertemplate="%{label}<br>%{value} 人 · %{percent}<extra></extra>",
        )
    )
    total = sum(vals)
    fig.update_layout(
        annotations=[
            dict(
                text=f"<span style='font-size:22px;font-weight:700'>{total}</span>"
                     f"<br><span style='font-size:11px'>在餐总人数</span>",
                showarrow=False, font=dict(color=t["text"], size=12),
            )
        ]
    )
    return style_fig(fig, t, height=300, legend=False)


def fig_floor_flow(flow: list[dict], t: dict) -> go.Figure:
    floors = sorted({f["floor"] for f in flow})
    name_map = {1: "一楼", 2: "二楼", 3: "三楼"}
    colors = {1: t["accent"], 2: t["ok"], 3: t["warn"]}
    fig = go.Figure()
    for floor in floors:
        rows = sorted([f for f in flow if f["floor"] == floor], key=lambda x: x["hour"])
        fig.add_trace(
            go.Scatter(
                x=[f"{r['hour']:02d}:00" for r in rows], y=[r["diners"] for r in rows],
                mode="lines", stackgroup="one", name=name_map.get(floor, f"{floor}楼"),
                line=dict(width=0.8, color=colors.get(floor, t["accent"])),
                fillcolor=colors.get(floor, t["accent"]),
                hovertemplate="%{x}<br>%{y} 人<extra>" + name_map.get(floor, "") + "</extra>",
            )
        )
    fig = style_fig(fig, t, height=320)
    fig.update_layout(margin=dict(l=8, r=8, t=54, b=8))  # 给顶部图例留出空间，避免被区块标题压住
    return fig


def fig_radar(weekly: dict, t: dict) -> go.Figure:
    keys = ["protein", "carb", "fiber", "vitamin", "minerals", "fat_control"]
    actual = [weekly.get(k, 0) for k in keys]
    fig = go.Figure()
    fig.add_trace(
        go.Scatterpolar(
            r=[100] * len(keys), theta=NUTRITION_DIMENSIONS, fill="toself", name="推荐标准",
            line=dict(color=t["dim"], width=1, dash="dot"),
            fillcolor="rgba(140,160,190,0.10)", hoverinfo="skip",
        )
    )
    fig.add_trace(
        go.Scatterpolar(
            r=actual + [actual[0]], theta=NUTRITION_DIMENSIONS + [NUTRITION_DIMENSIONS[0]],
            fill="toself", name="本周实际",
            line=dict(color=t["accent"], width=2.2),
            fillcolor="rgba(56,189,248,0.18)",
            hovertemplate="%{theta}<br>%{r:.0f} 分<extra></extra>",
        )
    )
    fig.update_layout(
        polar=dict(
            bgcolor="rgba(0,0,0,0)",
            radialaxis=dict(visible=True, range=[0, 100], gridcolor=t["grid"],
                            tickfont=dict(color=t["dim"], size=10), linecolor=t["line"]),
            angularaxis=dict(gridcolor=t["grid"], tickfont=dict(color=t["muted"], size=12),
                             linecolor=t["line"]),
        )
    )
    return style_fig(fig, t, height=360)


def fig_nutrition_trend(daily: list[dict], t: dict) -> go.Figure:
    # 用「月-日」做分类轴，避免 Plotly 把 "11-06" 解析成 2011 年的日期
    days = [d["day"][5:].replace("-", "/") for d in daily]
    fig = go.Figure()
    fig.add_trace(
        go.Bar(x=days, y=[d["kcal"] for d in daily], name="热量 kcal",
               marker=dict(color="rgba(56,189,248,0.55)"), hovertemplate="%{x}<br>%{y} kcal<extra></extra>")
    )
    fig.add_trace(
        go.Scatter(x=days, y=[d["protein"] * 10 for d in daily], name="蛋白质 ×10 g",
                   mode="lines+markers", line=dict(color=t["ok"], width=2),
                   marker=dict(size=6), yaxis="y")
    )
    fig = style_fig(fig, t, height=280)
    fig.update_xaxes(type="category")
    return fig


def fig_meal_mix(records: list[dict], t: dict) -> go.Figure:
    mix: dict[str, float] = {}
    for r in records:
        mix[r["meal_type"]] = mix.get(r["meal_type"], 0) + r["kcal"]
    fig = go.Figure(
        go.Pie(
            labels=list(mix.keys()), values=list(mix.values()), hole=0.55, sort=False,
            marker=dict(colors=[t["accent"], t["accent2"], t["ok"]], line=dict(color=t["bg"], width=2)),
            textinfo="percent", textfont=dict(color=t["text"], size=11),
            hovertemplate="%{label}<br>%{value:.0f} kcal<extra></extra>",
        )
    )
    return style_fig(fig, t, height=280, legend=True)


# ============================================================
# 七、四个页面
# ============================================================


def page_overview(t: dict) -> None:
    """系统总览：全校食堂运行的「驾驶舱」。"""
    data = load_overview_data()
    today, yday = data["today"], data["yesterday"]

    diner_delta = (today["diners"] - yday["diners"]) / max(1, yday["diners"]) * 100
    wait_delta = today["avg_wait"] - yday["avg_wait"]
    offline_cams = 8 - today["online_cams"]

    page_header(
        t, "grid", "CONTROL CENTER / OVERVIEW", APP_TITLE,
        "排队拥堵监控 · 楼层分流建议 · 营养健康分析 —— 三模块统一接入的调度中枢",
        [
            ("SYSTEM", "运行中", "三模块接口预留就绪"),
            ("QUEUE", f"{data['queue_total']} 人", "当前在途排队"),
            ("ALERTS", f"{today['alerts']} 条", "今日累计告警"),
        ],
    )

    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        kpi(t, "user", "今日就餐人次", f"{today['diners']:,}", "人次",
            f"{diner_delta:+.1f}% 环比昨日", "up" if diner_delta >= 0 else "down", "餐卡刷卡记录")
    with c2:
        kpi(t, "queue", "当前排队总人数", str(data["queue_total"]), "人",
            f"最挤 {max((w['people'] for w in data['queue']), default=0)} 人", "danger" if data["crowded_windows"] else "flat",
            "排队监控模块")
    with c3:
        kpi(t, "clock", "今日平均等待", f"{today['avg_wait']:.1f}", "分钟",
            f"{wait_delta:+.1f} 分钟 环比昨日", "down" if wait_delta <= 0 else "up", "取餐时间差统计")
    with c4:
        kpi(t, "camera", "系统在线摄像头", f"{today['online_cams']}/8", "路",
            f"离线 {offline_cams} 路", "danger" if offline_cams else "flat", "心跳检测")

    # ---- 分时人流 + 模块接入状态 ----
    left, right = st.columns([1.45, 1], gap="medium")
    with left:
        with st.container(border=True):
            section(t, "trend", "今日就餐人次分布", "按小时统计的进出场人流，用于预判拥堵时段", "TODAY / HOURLY")
            st.plotly_chart(fig_hourly(data["hourly"], t), width="stretch",
                            config={"displayModeBar": False})
    with right:
        with st.container(border=True):
            section(t, "layers", "模块接入状态", "三个业务板块与基础服务的连通情况", "MODULES")
            mod_icons = {"调度中心前端": "grid", "排队检测接口": "queue", "楼层汇总接口": "floor",
                         "营养数据接口": "nutrition", "摄像头网关": "camera", "本地数据库": "database"}
            rows_html = ""
            for m in data["modules"]:
                status = m["status"]
                cls = "b-ok" if status in ("运行中", "6/8 在线") else "b-warn" if "待接入" in status else "b-accent"
                latency = f"时延 {m['latency_ms']} ms" if m["latency_ms"] else "尚未联通"
                rows_html += (
                    f'<div class="mod"><div class="mod-l">'
                    f'<div class="mod-ico">{svg(mod_icons.get(m["component"], "server"), 15)}</div>'
                    f'<div><div class="mod-t">{html.escape(m["component"])}</div>'
                    f'<div class="mod-s">{latency}</div></div></div>'
                    f'<span class="badge {cls}">{html.escape(status)}</span></div>'
                )
            st.markdown(rows_html, unsafe_allow_html=True)

    # ---- 楼层承载 / 告警 / 资源 ----
    a, b, c = st.columns([1, 1.4, 1], gap="medium")
    with a:
        with st.container(border=True):
            section(t, "seat", "楼层承载", "实时座位占用", "FLOORS")
            bars = ""
            for f in data["floors"]:
                usage = f["occupied"] / f["seats"] * 100
                tone = "danger" if usage >= 80 else "warn" if usage >= 65 else ""
                bars += bar_row(f"{f['floor']} 楼", usage, f"{usage:.1f}%", tone)
            st.markdown(bars, unsafe_allow_html=True)
            st.markdown(
                f'<div class="sec-sub" style="margin-top:6px">红色为高负荷楼层，建议优先分流</div>',
                unsafe_allow_html=True,
            )
    with b:
        with st.container(border=True):
            section(t, "bell", "实时告警", "按时间倒序，红色为需要立即处理", "ALERTS")
            timeline(data["alerts"])
    with c:
        with st.container(border=True):
            section(t, "cpu", "系统资源", "采集自本地数据中台", "SYSTEM")
            cam_rate = today["online_cams"] / 8 * 100
            api_rate = sum(1 for m in data["modules"] if m["status"] not in ("待接入",)) / max(1, len(data["modules"])) * 100
            blocks = (
                bar_row("摄像头在线率", cam_rate, f"{cam_rate:.0f}%", "" if cam_rate > 80 else "warn")
                + bar_row("接口连通率", api_rate, f"{api_rate:.0f}%", "" if api_rate > 80 else "warn")
                + bar_row("数据同步完整率", 98, "98%")
            )
            st.markdown(blocks, unsafe_allow_html=True)

    st.markdown("")
    st.info(
        "**集成说明**：三个板块目前均由本地 SQLite 演示库提供数据，页面只调用 `load_xxx_data()` 取数。"
        "合作方接入真实硬件 / 算法后，只需把数据写进对应数据表（或替换该函数），本页所有指标、图表、告警会自动更新。",
    )
    footer(t)


def page_queue(t: dict) -> None:
    """排队拥堵监控：告警 + 各窗口实时人数 + 摄像头阵列。"""
    data = load_queue_data()
    windows = data["windows"]
    crowded = [w for w in windows if w["拥挤度"] == "拥挤"]
    busiest = max(windows, key=lambda w: w["排队人数"]) if windows else None

    avg_people = sum(w["排队人数"] for w in windows) / max(1, len(windows))
    avg_wait = round(avg_people / PEOPLE_PER_MINUTE, 1)

    page_header(
        t, "queue", "CONTROL CENTER / QUEUE", "排队拥堵监控",
        "摄像头 → YOLO 人体检测 → 窗口分区计数：实时判断各窗口拥挤度",
        [
            ("QUEUE NOW", f"{data['total']} 人", "六个窗口合计"),
            ("BUSIEST", busiest["窗口"].split("·")[0].strip() if busiest else "-", "当前最拥挤窗口"),
            ("UPDATED", data["updated_at"][11:16], "最近一次快照"),
        ],
    )

    # 拥挤告警（用户要求保留 st.error 形式）
    for w in crowded:
        st.error(
            f"{w['窗口']} 当前拥挤，排队 {w['排队人数']} 人（超过 {CROWD_THRESHOLD} 人阈值），"
            f"{w['预计等待']}——建议引导至「楼层分流建议」查看其他楼层窗口。"
        )

    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        kpi(t, "queue", "当前排队总人数", str(data["total"]), "人", f"{len(crowded)} 个窗口拥挤", "danger" if crowded else "flat", "实时快照")
    with c2:
        kpi(t, "target", "最拥挤窗口", (busiest["窗口"].split("·")[0].strip() if busiest else "-"), "",
            f"排队 {busiest['排队人数']} 人" if busiest else "", "danger",
            busiest["窗口"].split("·")[-1].strip() if busiest else "")
    with c3:
        kpi(t, "clock", "窗口平均等待", f"{avg_wait:.1f}", "分钟", "按 2.6 人/分钟估算", "flat", "排队模型")
    with c4:
        kpi(t, "camera", "摄像头在线", f"{sum(1 for c in data['cameras'] if c['status'] == '在线')}/{len(data['cameras'])}", "路",
            "2 路离线待修", "danger", "心跳检测")

    left, right = st.columns([1.35, 1], gap="medium")
    with left:
        with st.container(border=True):
            section(t, "trend", "各窗口排队人数", "柱高为当前排队人数，红色虚线为拥挤阈值", "WINDOW / NOW")
            st.plotly_chart(fig_queue_bar(windows, t), width="stretch",
                            config={"displayModeBar": False})
    with right:
        with st.container(border=True):
            section(t, "database", "窗口实时明细", "数据来自 queue_snapshots 表的最新快照", "SNAPSHOT")
            table(
                ["窗口", "楼层", "排队", "预计等待", "拥挤度"],
                [
                    [
                        w["窗口"], f"{w['楼层']}F", f"{w['排队人数']} 人", w["预计等待"],
                        "@danger|拥挤" if w["拥挤度"] == "拥挤" else "@warn|一般" if w["拥挤度"] == "一般" else "@ok|通畅",
                    ]
                    for w in windows
                ],
                numeric={2},
            )

    with st.container(border=True):
        section(t, "trend", "近 3 小时排队趋势", "每 10 分钟一个采样点，可看出拥堵是否回落", "TREND / 3H")
        st.plotly_chart(fig_queue_trend(data["trend"], t), width="stretch",
                        config={"displayModeBar": False})

    with st.container(border=True):
        section(t, "camera", "摄像头阵列", "在线设备实时预览占位，第二阶段由 YOLO 服务推流", "CAMERA GRID")
        camera_grid(data["cameras"])

    st.info(
        "**此处未来替换为真实 CV 算法接口**：合作方用 OpenCV + YOLO 统计各窗口排队人数后，"
        "把结果写入 `queue_snapshots` 表（ts、window_id、people、wait_min）即可，本页会自动刷新告警与图表。",
    )
    if st.button("刷新监控数据", type="primary"):
        st.rerun()
    footer(t)


def page_floor(t: dict) -> None:
    """楼层分流建议：三层承载 + AI 分流建议。"""
    data = load_floor_data()
    floors = data["floors"]
    best = data["best"]

    page_header(
        t, "floor", "CONTROL CENTER / FLOOR", "楼层分流建议",
        "汇总各楼层人流与座位占用，给出「去哪一层就餐最省时间」的建议",
        [
            ("DINERS", f"{data['total_diners']} 人", "三层在餐总人数"),
            ("RECOMMEND", best["楼层"] if best else "-", "当前推荐楼层"),
            ("SEATS", f"{sum(f['座位数'] for f in floors)} 座", "三个楼层座位总量"),
        ],
    )

    if best:
        st.markdown(
            f"""<div class="advice">
            <div class="advice-k">{svg('target', 13)} AI 分流建议 · 实时计算</div>
            <div class="advice-t">现在请前往「{html.escape(best['楼层'])}」就餐</div>
            <div class="advice-d">该楼层在座 {best['在座人数']} 人 / 座位 {best['座位数']} 个，
            座位使用率 {best['座位使用率']}%，为三层中最低；按当前排队模型估算，可直接打饭的概率最高。</div>
            <div class="advice-meta">
              <span class="badge b-ok">{svg('check', 12)} 替代方案：{
                html.escape(min([f for f in floors if f['楼层'] != best['楼层']], key=lambda x: x['座位使用率'])['楼层'])
                if len(floors) > 1 else '-'}</span>
              <span class="badge b-accent">{svg('clock', 12)} 建议前往耗时 约 2 分钟</span>
              <span class="badge">{svg('shield', 12)} 数据完好性校验通过</span>
            </div></div>""",
            unsafe_allow_html=True,
        )

    c1, c2, c3, c4 = st.columns(4, gap="medium")
    rate_cls = lambda v: "danger" if v >= 80 else "warn" if v >= 65 else "flat"  # noqa: E731
    for col, floor in zip((c1, c2, c3), floors):
        with col:
            kpi(t, "seat", f"{floor['楼层']}座位使用率", f"{floor['座位使用率']:.1f}", "%",
                f"在座 {floor['在座人数']} / {floor['座位数']}", rate_cls(floor["座位使用率"]), "floor_stats")
    with c4:
        kpi(t, "clock", "推荐楼层等待", "2", "分钟", "按排队模型估算", "flat", "分流算法")

    left, right = st.columns([1, 1.2], gap="medium")
    with left:
        with st.container(border=True):
            section(t, "pie", "各楼层就餐人数占比", "按最后一次楼层快照统计", "SHARE")
            st.plotly_chart(fig_floor_donut(floors, t), width="stretch",
                            config={"displayModeBar": False})
    with right:
        with st.container(border=True):
            section(t, "database", "楼层实时状态", "座位使用率 = 在座人数 ÷ 座位数", "FLOOR STATUS")
            table(
                ["楼层", "座位数", "在座", "使用率", "等待"],
                [
                    [
                        f["楼层"], str(f["座位数"]), str(f["在座人数"]),
                        "@danger|" + f"{f['座位使用率']:.1f}%" if f["座位使用率"] >= 80
                        else "@warn|" + f"{f['座位使用率']:.1f}%" if f["座位使用率"] >= 65
                        else "@ok|" + f"{f['座位使用率']:.1f}%",
                        "约 10 分钟" if f["座位使用率"] >= 80 else "约 5 分钟" if f["座位使用率"] >= 65 else "约 2 分钟",
                    ]
                    for f in floors
                ],
                numeric={1, 2},
            )
            st.markdown("")
            bars = "".join(
                bar_row(f"{f['楼层']} · 使用率 {f['座位使用率']:.1f}%", f["座位使用率"], "",
                        "danger" if f["座位使用率"] >= 80 else "warn" if f["座位使用率"] >= 65 else "")
                for f in floors
            )
            st.markdown(bars, unsafe_allow_html=True)

    with st.container(border=True):
        section(t, "layers", "三层人流分布（今日）", "堆叠面积图展示各楼层分时就餐人数", "FLOW / TODAY")
        st.plotly_chart(fig_floor_flow(data["flow"], t), width="stretch",
                        config={"displayModeBar": False})

    st.info(
        "**此处未来汇总多个区域的人流数据**：将一 / 二 / 三楼多路摄像头的窗口级检测结果汇总为楼层级数据，"
        "再结合座位空余与步行距离给出分流建议，并把结论同步到食堂门口大屏。",
    )
    footer(t)


def page_nutrition(t: dict) -> None:
    """营养健康分析：按学号查询 + 雷达图 + 周报推送。"""
    students = load_student_list()
    # 用会话状态记住上次选中的学生：先算数据渲染横幅，再把下拉框放在横幅下方
    current = st.session_state.get("nutrition_student", students[0])
    if current not in students:
        current = students[0]
    data = load_nutrition_data(current)
    student, weekly, daily = data["student"], data["weekly"], data["daily"]

    page_header(
        t, "nutrition", "CONTROL CENTER / NUTRITION", "营养健康分析",
        "读取学生餐卡点餐记录，生成六维营养雷达图与家长周报",
        [
            ("STUDENT", student["name"], student["class_name"]),
            ("WEEK", data["week_label"], "统计周期"),
            ("SCORE", f"{weekly.get('score', 0):.0f}", "综合营养得分"),
        ],
    )

    sel_col, hint_col = st.columns([1, 1.7], gap="medium")
    with sel_col:
        picked = st.selectbox("选择学生（按学号查询餐卡记录）", students, index=students.index(current))
    with hint_col:
        st.markdown(
            f'<div class="sec-sub" style="padding-top:34px">数据来源：餐卡点餐系统 · meal_records / dishes 两表关联　'
            f'｜　统计周期：{html.escape(data["week_label"])}</div>',
            unsafe_allow_html=True,
        )
    if picked != current:
        st.session_state["nutrition_student"] = picked
        st.rerun()

    c1, c2, c3, c4 = st.columns(4, gap="medium")
    with c1:
        kpi(t, "nutrition", "日均热量", f"{weekly.get('kcal_avg', 0):.0f}", "kcal", "推荐 2000 kcal", "flat", "餐卡点餐记录")
    with c2:
        kpi(t, "shield", "蛋白质达标率", f"{weekly.get('protein', 0):.0f}", "%", "推荐 60 g/日", "up" if weekly.get("protein", 0) >= 90 else "down", "菜品营养库")
    with c3:
        kpi(t, "wallet", "本周餐费", f"{weekly.get('cost', 0):.1f}", "元",
            f"日均 {weekly.get('cost', 0) / 8:.1f} 元", "flat", "消费记录")
    with c4:
        kpi(t, "target", "综合营养得分", f"{weekly.get('score', 0):.0f}", "分", "六维加权平均", "up", "营养模型")

    left, right = st.columns([1, 1.15], gap="medium")
    with left:
        with st.container(border=True):
            section(t, "target", "本周营养摄入雷达图", "虚线为推荐标准，实线为本学期实际摄入", "RADAR / WEEK")
            st.plotly_chart(fig_radar(weekly, t), width="stretch",
                            config={"displayModeBar": False})
        with st.container(border=True):
            section(t, "shield", "营养师建议", "按六维得分自动生成", "ADVICE")
            st.markdown(nutrition_advice(weekly), unsafe_allow_html=True)
    with right:
        with st.container(border=True):
            section(t, "trend", "每日热量与蛋白质趋势", "柱为热量，线为蛋白质（已放大 10 倍便于同图比较）", "TREND / 8D")
            st.plotly_chart(fig_nutrition_trend(daily, t), width="stretch",
                            config={"displayModeBar": False})
        with st.container(border=True):
            section(t, "pie", "餐次热量构成", "早 / 中 / 晚三餐占比", "MEAL MIX")
            st.plotly_chart(fig_meal_mix(data["records"], t), width="stretch",
                            config={"displayModeBar": False})

    info_col, push_col = st.columns([1.25, 1], gap="medium")
    with info_col:
        with st.container(border=True):
            section(t, "database", "最近点餐记录", "来自 meal_records + dishes 两表关联", "RECORDS")
            table(
                ["时间", "餐次", "菜品", "热量", "金额"],
                [
                    [r["ts"][5:16], r["meal_type"], r["name"], f"{r['kcal']:.0f} kcal", f"¥{r['amount']:.1f}"]
                    for r in data["records"]
                ],
                numeric={3, 4},
            )
    with push_col:
        with st.container(border=True):
            section(t, "send", "家长周报推送", "推送到微信服务号（当前为模拟发送）", "PUSH")
            st.markdown(
                f'<div class="advice-d">将生成《{html.escape(student["class_name"])} {html.escape(student["name"])}'
                f' · {html.escape(data["week_label"])} 营养周报》，包含六维雷达图、三餐热量构成与改进建议。</div>',
                unsafe_allow_html=True,
            )
            if st.button("生成并推送家长微信", type="primary"):
                execute(
                    "INSERT INTO push_logs(day, student_id, channel, status, detail) VALUES (?,?,?,?,?)",
                    (_d(), student["student_id"], "微信服务号", "成功", f"{data['week_label']} 营养周报"),
                )
                st.success(f"已为「{student['class_name']} · {student['name']}」生成周报并推送到家长微信（模拟）")
            if data["pushes"]:
                st.markdown("")
                table(
                    ["日期", "渠道", "状态"],
                    [[p["day"][5:], p["channel"], "@ok|成功" if p["status"] == "成功" else "@danger|失败"] for p in data["pushes"]],
                )

    with st.expander("查看营养周报正文（推送内容预览）"):
        st.markdown(
            f"""**{student['class_name']} · {student['name']}　{data['week_label']} 营养周报**

- 日均热量：{weekly.get('kcal_avg', 0):.0f} kcal（推荐 2000 kcal）
- 蛋白质达标率：{weekly.get('protein', 0):.0f}%（{weekly.get('protein', 0) / 100 * 60:.0f} g/日）
- 膳食纤维：{weekly.get('fiber', 0):.0f} 分　·　维生素：{weekly.get('vitamin', 0):.0f} 分
- 脂肪控制：{weekly.get('fat_control', 0):.0f} 分　·　综合得分：{weekly.get('score', 0):.0f} 分

**建议**：本周脂肪摄入偏高、蔬菜类摄入不足。建议在 2、3 号窗口适当增加豆制品与绿叶菜，
同时控制油炸类菜品，保持三餐规律。"""
        )

    st.caption("【接口预留】此处未来接入餐卡数据库：按学号查询本周点餐记录，再对照菜品营养表计算。")
    footer(t)


# ============================================================
# 八、导航与主入口
# ============================================================

PAGE_NAMES = ["系统总览", "排队拥堵监控", "楼层分流建议", "营养健康分析"]
PAGES = {
    "系统总览": page_overview,
    "排队拥堵监控": page_queue,
    "楼层分流建议": page_floor,
    "营养健康分析": page_nutrition,
}


def render_sidebar() -> tuple[str, str]:
    """左侧导航：品牌、四个页面、主题切换、系统状态。"""
    with st.sidebar:
        st.markdown(
            f"""<div class="brand"><div class="brand-mark">{svg('grid', 20)}</div>
            <div><div class="brand-t">智慧食堂</div>
            <div class="brand-s">Control Center</div></div></div>""",
            unsafe_allow_html=True,
        )
        st.markdown('<div class="side-label">主导航 · Navigation</div>', unsafe_allow_html=True)
        page = st.radio("页面导航", PAGE_NAMES, label_visibility="collapsed", key="nav_page")

        st.markdown('<div class="side-label">显示主题 · Theme</div>', unsafe_allow_html=True)
        theme_label = st.radio(
            "显示主题", [THEMES["dark"]["name"], THEMES["light"]["name"]],
            label_visibility="collapsed", key="theme_choice",
        )
        theme_key = "dark" if theme_label == THEMES["dark"]["name"] else "light"

        st.markdown('<div class="side-label">系统状态 · Status</div>', unsafe_allow_html=True)
        stats = query("SELECT component, status FROM system_status ORDER BY rowid")
        rows = "".join(
            f'<div class="side-stat"><span>{html.escape(r["component"])}</span>'
            f'<b>{html.escape(r["status"])}</b></div>'
            for r in stats
        )
        st.markdown(rows, unsafe_allow_html=True)
        st.markdown(
            '<div style="font-size:11px;color:var(--dim);margin-top:14px;line-height:1.7">'
            "v0.2 · 第一阶段框架<br>数据源：本地 SQLite 演示库<br>三模块接口已预留</div>",
            unsafe_allow_html=True,
        )
    return page, theme_key


def main() -> None:
    st.set_page_config(page_title=APP_TITLE, layout="wide", initial_sidebar_state="expanded")
    ensure_database()
    page, theme_key = render_sidebar()
    t = inject_theme(theme_key)
    PAGES[page](t)


if __name__ == "__main__":
    main()

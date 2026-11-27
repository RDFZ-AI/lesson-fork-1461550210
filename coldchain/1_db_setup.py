#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
===============================================================================
 1_db_setup.py  ——  冷链温控预警系统 · 数据库初始化脚本
===============================================================================
 作用：
   1) 在脚本所在目录创建 SQLite 数据库文件 coldchain.db（已存在则复用，不会覆盖数据）
   2) 创建核心数据表 temperature_logs 以及查询索引
   3) 打开 WAL 日志模式，让「采集脚本写库」与「网页大屏读库」可以同时进行，
      不会出现 database is locked 互相卡死

 表结构 temperature_logs：
   id               INTEGER  主键，自增
   ts               TEXT     采样时间（ISO8601 本地时间，例如 2026-11-27T11:36:58+08:00）
   device_id        TEXT     设备名，默认 "冷库1号"
   celsius_raw      REAL     传感器原始读数（℃）
   celsius_smooth   REAL     移动中位数滤波后的读数（℃）

 用法：
   python 1_db_setup.py                    # 正常初始化（幂等，重复执行无副作用）
   python 1_db_setup.py --force            # 删掉旧库重建（会清空所有历史数据，谨慎！）
   python 1_db_setup.py --with-demo-data   # 初始化并灌入 1 小时演示数据，方便先看大屏效果
===============================================================================
"""

import argparse
import math
import os
import random
import sqlite3
import statistics
import sys
from datetime import datetime, timedelta

# =============================== 基本配置 ===============================
# 数据库文件固定放在脚本同目录下，这样无论从哪个路径启动都不会找错文件
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "coldchain.db")

# 默认设备名（与采集脚本保持一致，方便大屏按设备筛选）
DEFAULT_DEVICE_ID = "冷库1号"

# 建表语句：字段与题目要求一一对应
#   - 用 IF NOT EXISTS 保证可以重复执行（幂等）
#   - ts 用 TEXT 存 ISO8601 字符串，既方便 SQL 比较大小，又方便人肉查看
DDL_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS temperature_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT    NOT NULL,
    device_id       TEXT    NOT NULL DEFAULT '冷库1号',
    celsius_raw     REAL,
    celsius_smooth  REAL
);
"""

# 索引：大屏每次都要 "取最近 1 小时并按时间排序"，没有索引会全表扫描
DDL_CREATE_INDEX_TS = """
CREATE INDEX IF NOT EXISTS idx_temp_logs_ts
    ON temperature_logs (ts);
"""

DDL_CREATE_INDEX_DEVICE_TS = """
CREATE INDEX IF NOT EXISTS idx_temp_logs_device_ts
    ON temperature_logs (device_id, ts);
"""


# =============================== 数据库连接 ===============================
def connect_db(db_path: str = DB_PATH) -> sqlite3.Connection:
    """
    打开数据库连接，并设置成适合「多进程同时读写」的参数。

    WAL（Write-Ahead Logging）模式是这里最关键的设置：
      采集脚本在写、Streamlit 页面在 3 秒一次地读，
      默认的 rollback journal 模式会让读写互相阻塞，页面会频繁报 database is locked。
    """
    conn = sqlite3.connect(db_path, timeout=10.0)

    # journal_mode 会返回一行结果，必须 fetch 一下才算真正生效
    conn.execute("PRAGMA journal_mode=WAL;").fetchone()
    # 写入不必每次都等磁盘落盘（断电极端情况下最多丢最后几条，对温度日志完全可以接受）
    conn.execute("PRAGMA synchronous=NORMAL;")
    # 万一真的碰上锁，最多等 10 秒再报错，而不是立刻抛异常
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.commit()
    return conn


# =============================== 建表 / 建索引 ===============================
def create_schema(conn: sqlite3.Connection) -> None:
    """创建数据表与索引。已存在则跳过，不会破坏已有数据。"""
    conn.execute(DDL_CREATE_TABLE)
    conn.execute(DDL_CREATE_INDEX_TS)
    conn.execute(DDL_CREATE_INDEX_DEVICE_TS)
    conn.commit()


def get_stats(conn: sqlite3.Connection) -> tuple:
    """返回 (总记录数, 最新一条记录的时间, 最新一条记录的温度)，库为空时后两项为 None。"""
    total = conn.execute("SELECT COUNT(*) FROM temperature_logs;").fetchone()[0]
    row = conn.execute(
        "SELECT ts, celsius_smooth FROM temperature_logs ORDER BY id DESC LIMIT 1;"
    ).fetchone()
    if row is None:
        return total, None, None
    return total, row[0], row[1]


# =============================== 演示数据（可选） ===============================
def _movmedian(values, window=5):
    """移动中位数：窗口内取中位数，能有效抹掉开门造成的单点温度毛刺。"""
    out = []
    for i in range(len(values)):
        chunk = values[max(0, i - window + 1): i + 1]
        out.append(round(statistics.median(chunk), 2))
    return out


def seed_demo_data(conn: sqlite3.Connection, device_id: str, minutes: int = 60,
                   interval_sec: int = 3) -> int:
    """
    生成一段「像真的」历史数据，用于第一次打开大屏时不至于看见空白。

    曲线构成（模拟一个真实冷库的 1 小时）：
      · 基准温度 4℃ 上下，随制冷机组启停缓慢正弦波动
      · 叠加 ±0.15℃ 的传感器白噪声
      · 中途 2 次「开门」造成 1~2 个采样点的瞬时毛刺（原始值跳高，平滑值不动）
      · 结尾处一段「制冷故障」持续升温并超阈值，用于演示报警效果
    """
    rng = random.Random(20261127)          # 固定种子，保证每次演示数据形态一致
    total_points = max(1, int(minutes * 60 / interval_sec))
    now = datetime.now().astimezone()
    start = now - timedelta(minutes=minutes)

    raw_values = []
    # 「超温故障」安排在最后约 3 分钟，这样大屏一打开就能看到红色报警
    fault_start = int(total_points * 0.95)
    fault_end = total_points

    for i in range(total_points):
        base = 4.0 + 0.8 * math.sin(i / 21.0)                 # 制冷启停的缓慢波动
        noise = rng.gauss(0, 0.15)                            # 传感器噪声
        spike = 0.0
        # 两次模拟开门：瞬时的单点毛刺
        if i in (int(total_points * 0.25), int(total_points * 0.62)):
            spike += rng.uniform(3.5, 5.0)
        # 结尾的制冷故障：持续升温
        if fault_start <= i < fault_end:
            spike += 4.8
        raw_values.append(round(base + noise + spike, 2))

    smooth_values = _movmedian(raw_values, window=5)

    rows = []
    for i, (raw, smooth) in enumerate(zip(raw_values, smooth_values)):
        ts = (start + timedelta(seconds=i * interval_sec)).isoformat(timespec="seconds")
        rows.append((ts, device_id, raw, smooth))

    conn.executemany(
        "INSERT INTO temperature_logs (ts, device_id, celsius_raw, celsius_smooth) "
        "VALUES (?, ?, ?, ?);",
        rows,
    )
    conn.commit()
    return len(rows)


# =============================== 主流程 ===============================
def main() -> int:
    parser = argparse.ArgumentParser(
        description="冷链温控系统 · 初始化 SQLite 数据库",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--force", action="store_true",
                        help="删除已有数据库后重建（会清空全部历史数据！）")
    parser.add_argument("--with-demo-data", action="store_true",
                        help="初始化后灌入 1 小时演示数据，方便先看大屏效果")
    parser.add_argument("--db", default=DB_PATH, help=f"数据库路径（默认 {DB_PATH}）")
    args = parser.parse_args()

    db_path = os.path.abspath(args.db)

    print("=" * 62)
    print(" 冷链温控系统 · 数据库初始化")
    print("=" * 62)

    # ---- 1. 需要时先删库 ----
    if args.force:
        removed = []
        # 注意：WAL 模式会额外产生 -wal / -shm 两个伴随文件，必须一起删干净
        for suffix in ("", "-wal", "-shm"):
            target = db_path + suffix
            if os.path.exists(target):
                os.remove(target)
                removed.append(os.path.basename(target))
        if removed:
            print(f" 已删除旧库文件 : {', '.join(removed)}")
        else:
            print(" 旧库文件不存在，直接新建")

    # ---- 2. 连接并建表 ----
    first_time = not os.path.exists(db_path)
    try:
        conn = connect_db(db_path)
    except sqlite3.Error as exc:
        print(f"[✗] 无法打开数据库：{exc}", file=sys.stderr)
        return 1

    try:
        create_schema(conn)
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    except sqlite3.Error as exc:
        print(f"[✗] 建表失败：{exc}", file=sys.stderr)
        conn.close()
        return 1

    # ---- 3. 打印结果 ----
    print(f" 数据库文件     : {db_path}")
    print(f" 文件状态       : {'✅ 新创建' if first_time else '✅ 已存在（复用）'}")
    print(f" 日志模式       : {journal_mode.upper()}（允许多进程同时读写）")
    print(f" 数据表         : temperature_logs  ✅ 已就绪")
    print(f" 索引           : idx_temp_logs_ts / idx_temp_logs_device_ts  ✅ 已就绪")

    # ---- 4. 可选：灌演示数据 ----
    if args.with_demo_data:
        inserted = seed_demo_data(conn, DEFAULT_DEVICE_ID)
        print(f" 演示数据       : ✅ 已写入 {inserted} 条（最近 60 分钟，含一次结尾超温事件）")

    # ---- 5. 当前库内概况 ----
    total, last_ts, last_temp = get_stats(conn)
    print(f" 当前记录总数   : {total} 条")
    if last_ts:
        print(f" 最近一条记录   : {last_ts}   {last_temp:.2f} ℃")
    else:
        print(" 最近一条记录   : （暂无数据）")

    conn.close()

    print("=" * 62)
    print(" 下一步：")
    print("   ① 启动采集脚本（macOS 无硬件时加 --mock）：")
    print("        python 2_sensor_reader.py --mock")
    print("   ② 打开监控大屏：")
    print("        streamlit run 3_coldchain_view.py")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    sys.exit(main())

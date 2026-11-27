#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
===============================================================================
 2_sensor_reader.py  ——  冷链温控 · 串口采集与入库脚本（核心脚本）
===============================================================================
 数据流：
   USB 温度传感器 --(串口每 3 秒读一行)--> 解析出温度 --> 移动中位数滤波
                                                          --> SQLite(coldchain.db)

 四个设计要点：
   ①  USE_MOCK —— 置为 True 就用随机数模拟温度，完全不需要任何硬件。
      模拟数据里故意包含「开门瞬间毛刺」和「制冷机组故障」，
      正好用来验证中位数滤波和大屏报警是否工作正常。
   ②  断线重连 —— 串口被拔掉/读失败时，不会崩溃，只打印警告、等 5 秒、自动重连。
   ③  数据库容错 —— 库被锁、连接失效、甚至忘了跑 1_db_setup.py（会自动建表），都不会崩。
   ④  优雅退出 —— Ctrl+C 时先关串口、关数据库，再干净退出。

 用法：
   python 2_sensor_reader.py                     # 按下面「用户配置区」的设置运行
   python 2_sensor_reader.py --mock              # 强制使用模拟数据（Mac 没硬件时用这个）
   python 2_sensor_reader.py --port /dev/ttyACM0 --device 冷藏柜A
   python 2_sensor_reader.py --interval 1        # 加快到 1 秒一次（演示用）
===============================================================================
"""

import argparse
import logging
import math
import os
import random
import re
import signal
import sqlite3
import statistics
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from logging.handlers import RotatingFileHandler

# pyserial 只在「真实串口模式」下才需要；模拟模式即使没装也能跑
try:
    import serial
    HAS_PYSERIAL = True
except ImportError:                                    # pragma: no cover
    serial = None
    HAS_PYSERIAL = False

# 串口相关的异常类型（没装 pyserial 时就只捕获 OSError）
SERIAL_EXCEPTIONS = (serial.SerialException, OSError) if HAS_PYSERIAL else (OSError,)

# =============================================================================
#                          用 户 配 置 区（改这里就行）
# =============================================================================
SERIAL_PORT = "/dev/ttyUSB0"   # Linux 串口号；macOS 一般是 /dev/tty.usbserial-xxxx
BAUD_RATE = 9600               # 波特率，必须和传感器说明书一致

# 硬件开关：False = 读真实串口；True = 用随机数模拟（没有硬件时改成 True）
USE_MOCK = False

# 演示兜底开关：串口打不开时，是否自动降级为模拟数据继续跑。
#   True  —— 插着硬件也能先看效果，不会因为串口写错一个字母就跑不起来
#   False —— 严格模式，串口不通就一直等（生产环境建议改成 False）
AUTO_FALLBACK_TO_MOCK = True

DEVICE_ID = "冷库1号"          # 设备名，会一起写进数据库
SAMPLE_INTERVAL = 3.0          # 采样间隔（秒）—— 题目要求每 3 秒采集一次
SMOOTH_WINDOW = 5              # 中位数滤波窗口：取最近 5 个点的中位数
RECONNECT_DELAY = 5.0          # 串口断开后等待多久重连（秒）

# 高温报警阈值（℃）：仅用于在日志里标一个 🚨 提示，
# 真正的报警展示在 Streamlit 大屏上，两边的值请保持一致
ALARM_HIGH = 8.0

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "coldchain.db")
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sensor_reader.log")

# 物理合理性范围：超出这个范围的读数一律当噪声丢弃，防止协议解析错位把乱七八糟的数字写进库
TEMP_MIN, TEMP_MAX = -60.0, 150.0

# 历史数据保留天数（防止数据库无限膨胀），设为 None 表示永久保留
RETENTION_DAYS = 7
PURGE_EVERY_SEC = 300          # 每 5 分钟清理一次过期数据

# =============================================================================
#                                  日志
# =============================================================================
logger = logging.getLogger("coldchain.reader")


def setup_logging(verbose: bool = False) -> None:
    """同时输出到控制台和滚动日志文件，方便事后排查。"""
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)

    try:
        # 单个文件最大 1MB，保留 3 个历史文件，不会把磁盘写满
        file_handler = RotatingFileHandler(
            LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError as exc:
        logger.warning("无法写入日志文件 %s：%s（仅输出到控制台）", LOG_PATH, exc)


# =============================================================================
#                          温度解析（适配多种串口协议）
# =============================================================================
# 形如 2026-11-27 / 11:36:58 的时间片段，解析前先剔除，避免把 "2026" 当成温度
_RE_DATE_LIKE = re.compile(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?")
# 带温度关键字的写法：T=23.5 / TEMP:23.5 / TEMPERATURE 23.5 / t=23.5
_RE_TEMP_KEYED = re.compile(
    r"(?:TEMP(?:ERATURE)?|\bT)\s*[:=,，]?\s*([-+]?\d+(?:\.\d+)?)", re.IGNORECASE
)
# 兜底：抓任意一个数字
_RE_ANY_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")


def parse_temperature(line: str):
    """
    从串口返回的一行文本里解析出温度值（℃）。

    支持的常见格式（先按带关键字的规则找，找不到再退回「第一个合理数字」）：
        "T=23.5"          "TEMP:23.5"        "TEMPERATURE 23.5"
        "23.56"           "23.56,45.2"（温湿度，取第一个）
        "2026-11-27 11:36:58 T=4.2"（先剔除时间戳）

    如果你的传感器是特殊二进制协议，只需要改这一个函数即可，其它逻辑都不用动。
    """
    if not line:
        return None

    text = _RE_DATE_LIKE.sub(" ", line)          # ① 去掉时间戳

    m = _RE_TEMP_KEYED.search(text)              # ② 优先匹配带 T/TEMP 关键字的
    if m:
        value = float(m.group(1))
        return value if TEMP_MIN <= value <= TEMP_MAX else None

    for m in _RE_ANY_NUMBER.finditer(text):      # ③ 兜底：第一个落在合理范围的数字
        value = float(m.group(0))
        if TEMP_MIN <= value <= TEMP_MAX:
            return value
    return None


# =============================================================================
#                              移动中位数滤波
# =============================================================================
class MedianFilter:
    """
    移动中位数滤波器：维护最近 N 个原始读数的滑动窗口，输出它们的中位数。

    为什么用中位数而不是平均值？
      冷库开门时，热空气涌入会让温度传感器瞬间跳高 3~5℃，
      这类毛刺只持续 1~2 个采样点。取中位数时，孤立的尖峰落在窗口边缘，
      完全不影响中位数结果；而平均值会被明显拉高。
      真正的持续升温（比如制冷故障）则会稳定反映到中位数上 —— 该报的警一个不漏。
    """

    def __init__(self, window: int = 5):
        self.window = max(1, int(window))
        self._buf = deque(maxlen=self.window)

    def update(self, value: float) -> float:
        self._buf.append(value)
        return round(statistics.median(self._buf), 2)

    @property
    def size(self) -> int:
        """当前窗口里已有的样本数（刚开始采集时会从 0 逐渐涨到 window）。"""
        return len(self._buf)

    def reset(self) -> None:
        self._buf.clear()


# =============================================================================
#                            模拟传感器（无需硬件）
# =============================================================================
MOCK_BASE_TEMP = 4.0        # 冷库基准温度
MOCK_SWING = 0.8            # 制冷机组启停造成的缓慢波动幅度
MOCK_NOISE = 0.15           # 传感器白噪声标准差
MOCK_DOOR_SPIKE = 4.6       # 开门瞬间的温度跳升
MOCK_DOOR_PROB = 0.035      # 每个采样点发生「开门」的概率
MOCK_FAULT_SPIKE = 4.8      # 制冷故障时的升温幅度（让它超过 8℃ 阈值）


class MockSensor:
    """
    模拟一个真实的冷库温度传感器。生成的数据包含三种行为：

      1. 正常工况：4℃ 附近随制冷机组缓慢正弦波动，叠加 ±0.15℃ 白噪声
      2. 开门毛刺：随机发生，持续 1~2 个采样点，温度瞬间跳到 8℃ 以上
         —— 中位数滤波会把它们抹平，最终入库的平滑值依然正常
      3. 制冷故障：每隔约 2~4 分钟发生一次，持续 18~36 秒升温到 9℃ 左右
         —— 平滑值也会跟着超阈值，大屏上的红色报警就是靠它触发的
    """

    def __init__(self, seed=None):
        self._rng = random.Random(seed)
        self._tick = 0
        self._door_left = 0                                  # 开门毛刺剩余采样点数
        self._fault_left = 0                                 # 制冷故障剩余采样点数
        self._next_fault = self._rng.randint(40, 80)         # 距离下次故障还有几个采样点

    def read(self) -> float:
        self._tick += 1
        base = MOCK_BASE_TEMP + MOCK_SWING * math.sin(self._tick / 21.0)

        # ---- 制冷故障优先判定：故障期间一定不做开门毛刺 ----
        # 两个毛刺同时叠加会造出 13~14℃ 这种「4℃ 冷库里根本不可能出现」的读数，
        # 所以故障一旦开始，顺手把进行中的开门毛刺也取消掉。
        fault_spike = 0.0
        if self._fault_left > 0:
            self._fault_left -= 1
            fault_spike = MOCK_FAULT_SPIKE
            self._door_left = 0
        else:
            self._next_fault -= 1
            if self._next_fault <= 0:
                self._fault_left = self._rng.randint(6, 12)   # 3 秒 × 6~12 = 18~36 秒
                self._next_fault = self._rng.randint(40, 80)  # 2~4 分钟后再来一次
                fault_spike = MOCK_FAULT_SPIKE
                self._door_left = 0

        # ---- 开门毛刺：持续 1~2 个采样点的瞬时跳升（只在非故障期间发生）----
        door_spike = 0.0
        if fault_spike > 0:
            pass                                    # 故障中，不开门
        elif self._door_left > 0:
            self._door_left -= 1
            door_spike = MOCK_DOOR_SPIKE
        elif self._rng.random() < MOCK_DOOR_PROB:
            self._door_left = self._rng.randint(1, 2)

        noise = self._rng.gauss(0, MOCK_NOISE)
        return round(base + door_spike + fault_spike + noise, 2)


# =============================================================================
#                                 数据库
# =============================================================================
DDL_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS temperature_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT    NOT NULL,
    device_id       TEXT    NOT NULL DEFAULT '冷库1号',
    celsius_raw     REAL,
    celsius_smooth  REAL
);
"""

DDL_CREATE_INDEX = """
CREATE INDEX IF NOT EXISTS idx_temp_logs_ts ON temperature_logs (ts);
"""

INSERT_SQL = (
    "INSERT INTO temperature_logs (ts, device_id, celsius_raw, celsius_smooth) "
    "VALUES (?, ?, ?, ?);"
)


def connect_db() -> sqlite3.Connection:
    """
    打开数据库连接。WAL 模式 + busy_timeout 是「一写多读」场景的关键，
    否则采集脚本和大屏同时开时很容易撞上 database is locked。
    """
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.execute("PRAGMA journal_mode=WAL;").fetchone()
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.commit()
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    """即使忘了先跑 1_db_setup.py，这里也会自动补建表结构，不会直接报错退出。"""
    conn.execute(DDL_CREATE_TABLE)
    conn.execute(DDL_CREATE_INDEX)
    conn.commit()


def write_reading(conn: sqlite3.Connection, ts: str, device_id: str,
                  raw: float, smooth: float) -> bool:
    """写入一条记录，写成功返回 True；失败只记日志、不抛异常（保证主循环不中断）。"""
    try:
        conn.execute(INSERT_SQL, (ts, device_id, raw, smooth))
        conn.commit()
        return True
    except sqlite3.Error as exc:
        logger.error("❌ 写库失败：%s", exc)
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        return False


def purge_old_records(conn: sqlite3.Connection) -> int:
    """清理超过 RETENTION_DAYS 天的历史数据，返回删除条数。"""
    if not RETENTION_DAYS:
        return 0
    cutoff = (datetime.now().astimezone() - timedelta(days=RETENTION_DAYS)).isoformat(
        timespec="seconds")
    try:
        cur = conn.execute("DELETE FROM temperature_logs WHERE ts < ?;", (cutoff,))
        conn.commit()
        return cur.rowcount or 0
    except sqlite3.Error as exc:
        logger.warning("清理历史数据失败：%s", exc)
        return 0


# =============================================================================
#                                 串口
# =============================================================================
def open_serial():
    """
    尝试打开串口，成功返回 Serial 对象，失败返回 None（并且只打印警告，不抛异常）。
    """
    if not HAS_PYSERIAL:
        logger.error("未安装 pyserial，无法使用真实串口。请执行：pip install pyserial")
        return None

    try:
        ser = serial.Serial(
            port=SERIAL_PORT,
            baudrate=BAUD_RATE,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1.0,          # 读超时 1 秒，避免 readline 永久阻塞
        )
        time.sleep(0.2)           # 打开后稍等一下，让 USB 转串口芯片稳定下来
        ser.reset_input_buffer()  # 丢掉打开瞬间的脏数据
        logger.info("✅ 串口已打开：%s @ %d bps", SERIAL_PORT, BAUD_RATE)
        return ser
    except (serial.SerialException, OSError, ValueError) as exc:
        logger.warning("⚠️  串口打开失败（%s）：%s", SERIAL_PORT, exc)
        if isinstance(exc, serial.SerialException) and "Permission denied" in str(exc):
            logger.warning("   看起来是权限问题，Linux 下把当前用户加入 dialout 组：")
            logger.warning("   sudo usermod -aG dialout $USER  然后注销重新登录")
        return None


def read_sample(ser, deadline: float):
    """
    在 deadline（单调时钟）之前，反复读串口行，直到解析出一个有效温度。

    返回 (温度, 原始文本) —— 超时没读到有效数据时返回 (None, None)。
    """
    text = None
    while time.monotonic() < deadline:
        line = ser.readline()            # 阻塞到读到一行 或 1 秒超时
        if not line:
            continue                     # 超时没数据，继续等（本轮窗口内）
        text = line.decode("utf-8", errors="ignore").strip()
        if not text:
            continue
        value = parse_temperature(text)
        if value is not None:
            return value, text
    return None, text


# =============================================================================
#                                 主流程
# =============================================================================
def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="冷链温控 · 串口温度采集与入库",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：  python 2_sensor_reader.py --mock",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--mock", dest="mock", action="store_true", default=None,
                      help="强制使用模拟数据（不碰硬件）")
    mode.add_argument("--real", dest="mock", action="store_false", default=None,
                      help="强制使用真实串口（忽略 AUTO_FALLBACK_TO_MOCK）")
    p.add_argument("--port", default=None, help=f"串口设备路径（默认 {SERIAL_PORT}）")
    p.add_argument("--device", default=None, help=f"设备名（默认 {DEVICE_ID}）")
    p.add_argument("--interval", type=float, default=None,
                   help=f"采样间隔秒数（默认 {SAMPLE_INTERVAL:.0f}）")
    p.add_argument("--db", default=None, help="数据库路径")
    p.add_argument("-v", "--verbose", action="store_true", help="输出更详细的调试日志")
    return p


def main() -> int:
    global SERIAL_PORT, DEVICE_ID, SAMPLE_INTERVAL, DB_PATH

    args = build_arg_parser().parse_args()

    # 命令行参数优先于文件顶部的常量
    if args.port:
        SERIAL_PORT = args.port
    if args.device:
        DEVICE_ID = args.device
    if args.interval:
        SAMPLE_INTERVAL = max(0.5, float(args.interval))
    if args.db:
        DB_PATH = os.path.abspath(args.db)

    setup_logging(args.verbose)

    # ---------- 退出信号：Ctrl+C / kill 都能优雅收尾 ----------
    stop_event = threading.Event()

    def _on_signal(signum, _frame):
        if not stop_event.is_set():
            logger.info("收到退出信号（%s），正在优雅关闭……", signal.Signals(signum).name)
        stop_event.set()

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    # ---------- 准备数据库 ----------
    try:
        conn = connect_db()
        ensure_schema(conn)
    except sqlite3.Error as exc:
        logger.error("无法打开数据库 %s：%s", DB_PATH, exc)
        return 1

    # ---------- 决定运行模式：模拟 / 真实串口 ----------
    use_mock = USE_MOCK if args.mock is None else args.mock
    mock_sensor = None
    ser = None

    if use_mock:
        mock_sensor = MockSensor()
        logger.warning("🧪 运行模式：模拟数据（USE_MOCK=True），不需要任何硬件")
    else:
        ser = open_serial()
        if ser is None:
            if args.mock is False:
                logger.warning("%.0f 秒后重试串口……（严格模式，不会自动切模拟）", RECONNECT_DELAY)
            elif AUTO_FALLBACK_TO_MOCK:
                mock_sensor = MockSensor()
                logger.warning("🔁 串口不可用，已自动降级为【模拟数据】模式，程序继续运行。")
                logger.warning("   想用真实传感器：检查设备路径、接线和 dialout 权限后重新启动。")
            else:
                logger.warning("%.0f 秒后重试串口……", RECONNECT_DELAY)

    mode_label = "MOCK" if mock_sensor is not None else "串口"
    logger.info("─" * 62)
    logger.info("设备：%s ｜ 模式：%s ｜ 间隔：%.1fs ｜ 滤波窗口：%d 点",
                DEVICE_ID, mode_label, SAMPLE_INTERVAL, SMOOTH_WINDOW)
    logger.info("数据库：%s", DB_PATH)
    logger.info("─" * 62)

    median_filter = MedianFilter(SMOOTH_WINDOW)
    last_purge = time.monotonic()
    ok_count = 0
    fail_count = 0
    empty_streak = 0                     # 连续「读不到有效数据」的采样次数

    try:
        while not stop_event.is_set():
            tick_start = time.monotonic()

            # ========== ① 串口断了就在这重连（等 5 秒再试，程序不退出） ==========
            if ser is None and mock_sensor is None:
                if stop_event.wait(RECONNECT_DELAY):
                    break
                ser = open_serial()
                if ser is None:
                    continue                              # 失败就下一轮继续等
                logger.info("✅ 串口重连成功，恢复采集")

            # ========== ② 采一个温度 ==========
            raw_value = None
            try:
                if mock_sensor is not None:
                    raw_value = mock_sensor.read()
                else:
                    raw_value, line_text = read_sample(
                        ser, tick_start + SAMPLE_INTERVAL * 0.9
                    )
                    if raw_value is None:
                        empty_streak += 1
                        if empty_streak in (5, 20, 60):
                            logger.warning(
                                "⚠️  已连续 %d 次没读到有效温度，请检查传感器是否在输出数据"
                                "（最近收到：%s）", empty_streak, line_text or "（空）")
                        if stop_event.wait(max(0.0, SAMPLE_INTERVAL -
                                               (time.monotonic() - tick_start))):
                            break
                        continue
                    empty_streak = 0

            except SERIAL_EXCEPTIONS as exc:
                # ========== 串口异常（多半是 USB 被拔了）：关掉 → 置空 → 下一轮重连 ==========
                logger.warning("⚠️  串口读取异常：%s", exc)
                try:
                    if ser is not None:
                        ser.close()
                except Exception:
                    pass
                ser = None
                median_filter.reset()       # 断线期间的温度不该参与滤波
                logger.warning("   串口已断开，%.0f 秒后自动重连……程序不会崩溃。", RECONNECT_DELAY)
                # 这里不要再 sleep：重连等待统一由循环顶部的「串口重连」分支负责，
                # 否则两处各等一次，实际要等 10 秒才重连（已踩过这个坑）。
                continue

            # ========== ③ 滤波 ==========
            smooth_value = median_filter.update(raw_value)
            ts = datetime.now().astimezone().isoformat(timespec="seconds")

            # ========== ④ 入库（失败时自动重开连接再试一次） ==========
            ok = write_reading(conn, ts, DEVICE_ID, raw_value, smooth_value)
            if not ok:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
                try:
                    conn = connect_db()
                    ensure_schema(conn)
                    ok = write_reading(conn, ts, DEVICE_ID, raw_value, smooth_value)
                except sqlite3.Error as exc:
                    logger.error("重开数据库连接也失败：%s", exc)

            if ok:
                ok_count += 1
                fail_count = 0
            else:
                fail_count += 1

            over = "🚨超温" if smooth_value > ALARM_HIGH else ""
            logger.info("原始 %6.2f ℃ │ 平滑 %6.2f ℃ │ 平滑窗口 %d/%d │ %-4s │ %s %s",
                        raw_value, smooth_value, median_filter.size, SMOOTH_WINDOW,
                        mode_label, "✅ 已入库" if ok else "❌ 入库失败", over)

            # ========== ⑤ 定期清理过期数据 ==========
            if time.monotonic() - last_purge >= PURGE_EVERY_SEC:
                last_purge = time.monotonic()
                deleted = purge_old_records(conn)
                if deleted:
                    logger.info("🧹 已清理 %d 条超过 %s 天的历史记录", deleted, RETENTION_DAYS)

            # ========== ⑥ 保持 3 秒节奏（扣掉本轮实际耗时，避免累积漂移） ==========
            elapsed = time.monotonic() - tick_start
            if stop_event.wait(max(0.0, SAMPLE_INTERVAL - elapsed)):
                break

    except KeyboardInterrupt:              # 双保险：某些环境下 SIGINT 可能直接抛异常
        logger.info("收到 Ctrl+C，准备退出……")
    finally:
        logger.info("─" * 62)
        logger.info("本次共成功写入 %d 条记录（失败 %d 次）", ok_count, fail_count)
        if ser is not None:
            try:
                ser.close()
                logger.info("串口已关闭")
            except Exception:
                pass
        try:
            conn.close()
            logger.info("数据库连接已关闭")
        except sqlite3.Error:
            pass
        logger.info("👋 采集脚本已安全退出")

    return 0


if __name__ == "__main__":
    sys.exit(main())

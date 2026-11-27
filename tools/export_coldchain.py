#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
===============================================================================
 export_coldchain.py  ——  把冷链温度库导出成总控网页能读的 JSON
===============================================================================
 链路：
   coldchain.db ──(本脚本)──> web/data/coldchain.json ──> 总控网页「冷链温控」页

 为什么要这一步：
   总控大屏是纯静态页面（双击 index.html 就能开，不依赖任何服务），
   它只认 web/data/*.json，不会去连 SQLite。所以中间必须有一个导出环节。

 用法：
   python3 tools/export_coldchain.py                  # 导出一次
   python3 tools/export_coldchain.py --watch          # 每 3 秒重新导出（配合大屏实时看）
   python3 tools/export_coldchain.py --watch -i 1     # 每 1 秒导出一次
   python3 tools/export_coldchain.py --hours 3        # 导出最近 3 小时

 字段遵循 web/docs/INTERFACE.md 的通用约定：
   时间 = "YYYY-MM-DD HH:MM:SS" 字符串，数字 = number，单位单独放 unit。
===============================================================================
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "coldchain" / "coldchain.db"
OUT_JSON = ROOT / "web" / "data" / "coldchain.json"

# 大屏折线图最多画多少个点（太多会让 SVG 变重，肉眼也看不出差别）
MAX_POINTS = 140
# 超过这个秒数没有新数据，判定为采集脚本离线
OFFLINE_TIMEOUT_SEC = 20


def connect(db_path: Path) -> sqlite3.Connection:
    """只读打开数据库，避免和采集脚本抢锁。"""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def thin(rows: list, max_points: int) -> list:
    """等间隔抽稀，最后一个点（当前值）必须保留。"""
    if len(rows) <= max_points:
        return rows
    step = max(1, len(rows) // max_points)
    out = rows[::step]
    if out[-1] is not rows[-1]:
        out.append(rows[-1])
    return out


def fmt_ts(iso_text: str, with_seconds: bool = True) -> str:
    """把库里的 ISO8601 转成总控约定的 "YYYY-MM-DD HH:MM:SS"。解析失败就原样返回。"""
    try:
        dt = datetime.fromisoformat(iso_text)
        return dt.strftime("%Y-%m-%d %H:%M:%S" if with_seconds else "%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return str(iso_text)


def build_payload(db_path: Path, hours: int, threshold: float) -> dict:
    """从数据库读出数据，组装成 coldchain.json 的结构。"""
    now = datetime.now().astimezone()

    if not db_path.exists():
        raise FileNotFoundError(f"找不到数据库：{db_path}\n请先运行 python coldchain/1_db_setup.py")

    conn = connect(db_path)
    try:
        # ---- 窗口内的数据（画曲线用）----
        cutoff = (now - timedelta(hours=hours)).isoformat(timespec="seconds")
        rows = conn.execute(
            "SELECT ts, device_id, celsius_raw, celsius_smooth "
            "FROM temperature_logs WHERE ts >= ? ORDER BY ts ASC;",
            (cutoff,),
        ).fetchall()

        # 窗口内没数据时，退回取最近 200 条，免得页面空白
        degraded = False
        if not rows:
            rows = conn.execute(
                "SELECT ts, device_id, celsius_raw, celsius_smooth "
                "FROM temperature_logs ORDER BY ts DESC LIMIT 200;"
            ).fetchall()[::-1]
            degraded = True

        # ---- 最近 24 小时的统计 ----
        day_cutoff = (now - timedelta(hours=24)).isoformat(timespec="seconds")
        stat = conn.execute(
            "SELECT COUNT(*), MAX(celsius_smooth), MIN(celsius_smooth), AVG(celsius_smooth) "
            "FROM temperature_logs WHERE ts >= ?;",
            (day_cutoff,),
        ).fetchone()
        total_all = conn.execute("SELECT COUNT(*) FROM temperature_logs;").fetchone()[0]

        # ---- 24 小时内的超温事件段 ----
        over_rows = conn.execute(
            "SELECT ts, celsius_raw, celsius_smooth FROM temperature_logs "
            "WHERE ts >= ? AND celsius_smooth > ? ORDER BY ts ASC;",
            (day_cutoff, threshold),
        ).fetchall()
    finally:
        conn.close()

    # 超温事件合并成「段」：相邻记录间隔不超过 30 秒算同一段
    episodes: list[dict] = []
    for ts_text, raw, smooth in over_rows:
        try:
            t = datetime.fromisoformat(ts_text)
        except (ValueError, TypeError):
            continue
        if episodes and (t - episodes[-1]["_last"]).total_seconds() <= 30:
            ep = episodes[-1]
            ep["_last"] = t
            ep["peak"] = max(ep["peak"], round(smooth, 2))
            ep["_n"] += 1
        else:
            episodes.append({"_start": t, "_last": t, "peak": round(smooth, 2), "_n": 1})
    alert_list = []
    for ep in episodes[-8:]:
        dur = int((ep["_last"] - ep["_start"]).total_seconds()) + 3
        alert_list.append({
            "time": ep["_start"].strftime("%H:%M:%S"),
            "level": "critical",
            "text": f"温度冲高至 {ep['peak']:.1f}℃（阈值 {threshold:.1f}℃），持续约 {dur} 秒",
        })
    alert_list.reverse()          # 最新的在最上面

    # ---- 当前值 ----
    current = {"online": False, "ts": "--", "celsius_raw": None,
               "celsius_smooth": None, "stale_sec": None, "device": "冷库1号"}
    if rows:
        last_ts, last_dev, last_raw, last_smooth = rows[-1]
        try:
            last_dt = datetime.fromisoformat(last_ts)
            stale = max(0.0, (now - last_dt).total_seconds())
        except (ValueError, TypeError):
            stale = None
        current = {
            "online": bool(stale is not None and stale <= OFFLINE_TIMEOUT_SEC),
            "ts": fmt_ts(last_ts),
            "celsius_raw": round(last_raw, 2) if last_raw is not None else None,
            "celsius_smooth": round(last_smooth, 2) if last_smooth is not None else None,
            "stale_sec": int(stale) if stale is not None else None,
            "device": last_dev or "冷库1号",
        }

    # ---- 折线图数据 ----
    picked = thin(rows, MAX_POINTS)
    # 横轴标签只留 HH:MM：带上日期会让 8 个刻度互相压字（实测会糊成一片）
    categories = [fmt_ts(r[0])[11:16] for r in picked]
    raw_series = [round(r[2], 2) if r[2] is not None else None for r in picked]
    smooth_series = [round(r[3], 2) if r[3] is not None else None for r in picked]

    # 超温点（给折线图打红点用）：连续超温算一段，只标这一段的峰值，
    # 否则同一段里十几个点都打标签，图上会糊成一团
    markers = []
    run_start = None
    for i, v in enumerate(smooth_series + [None]):
        over = v is not None and v > threshold
        if over and run_start is None:
            run_start = i
        elif not over and run_start is not None:
            seg = smooth_series[run_start:i]
            peak_off = max(range(len(seg)), key=lambda k: seg[k])
            peak_i = run_start + peak_off
            markers.append({"index": peak_i, "value": smooth_series[peak_i],
                            "label": f"{smooth_series[peak_i]:.1f}℃"})
            run_start = None

    # ---- 最近 12 条明细 ----
    recent = []
    for ts_text, _dev, raw, smooth in rows[-12:][::-1]:
        recent.append({
            "time": fmt_ts(ts_text),
            "raw": round(raw, 2) if raw is not None else "--",
            "smooth": round(smooth, 2) if smooth is not None else "--",
            "status": "超温" if (smooth is not None and smooth > threshold) else "正常",
        })

    cur_smooth = current["celsius_smooth"]
    cur_raw = current["celsius_raw"]
    is_over = bool(cur_smooth is not None and cur_smooth > threshold)

    # ---- KPI（4 个，顺序固定）----
    kpis = [
        {
            "icon": "flame",
            "label": "当前温度（平滑）",
            "value": f"{cur_smooth:.2f}" if cur_smooth is not None else "--",
            "unit": "℃",
            "tone": "danger" if is_over else "ok",
            "delta": "已超阈值" if is_over else f"阈值 {threshold:.1f}℃",
            "source": "中位数滤波",
        },
        {
            "icon": "alert",
            "label": "24 小时超温事件",
            "value": str(len(episodes)),
            "unit": "次",
            "tone": "warn" if episodes else "ok",
            "delta": "需要处理" if episodes else "暂无异常",
            "source": "SQLite",
        },
        {
            "icon": "target",
            "label": "24 小时最高 / 平均",
            "value": f"{(stat[1] or 0):.1f} / {(stat[3] or 0):.1f}",
            "unit": "℃",
            "tone": "warn" if (stat[1] or 0) > threshold else "ok",
            "delta": f"最低 {(stat[2] or 0):.1f}℃",
            "source": "24h 窗口",
        },
        {
            "icon": "database",
            "label": "累计采集样本",
            "value": f"{total_all:,}",
            "unit": "条",
            "tone": "accent",
            "delta": f"库内 24h {stat[0]} 条",
            "source": "coldchain.db",
        },
    ]

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "window_hours": hours,
        "threshold": threshold,
        "device": {
            "name": current["device"],
            "port": "/dev/ttyUSB0",
            "baud": 9600,
            "interval_sec": 3,
            "db": "coldchain/coldchain.db",
        },
        "status": {
            "online": current["online"],
            "stale_sec": current["stale_sec"],
            "last_ts": current["ts"],
            "degraded": degraded,
        },
        "current": {
            "celsius_raw": cur_raw,
            "celsius_smooth": cur_smooth,
            "alarm": is_over,
        },
        "kpis": kpis,
        "series": {
            "categories": categories,
            "smooth": smooth_series,
            "raw": raw_series,
            "markers": markers,
        },
        "alerts": alert_list,
        "recent": recent,
    }


def dump(db_path: Path, hours: int, threshold: float) -> int:
    """导出一次，返回写出的字节数。"""
    payload = build_payload(db_path, hours, threshold)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    OUT_JSON.write_text(text, encoding="utf-8")
    return len(text.encode("utf-8"))


def main() -> int:
    ap = argparse.ArgumentParser(description="把 coldchain.db 导出成 web/data/coldchain.json")
    ap.add_argument("--db", default=str(DEFAULT_DB), help=f"数据库路径（默认 {DEFAULT_DB}）")
    ap.add_argument("--hours", type=int, default=1, help="导出最近几小时（默认 1）")
    ap.add_argument("--threshold", type=float, default=8.0, help="超温阈值 ℃（默认 8.0）")
    ap.add_argument("--watch", action="store_true", help="持续导出（配合大屏实时刷新）")
    ap.add_argument("-i", "--interval", type=float, default=3.0, help="watch 模式下的间隔秒数")
    args = ap.parse_args()

    db_path = Path(args.db).expanduser().resolve()

    if not args.watch:
        try:
            size = dump(db_path, args.hours, args.threshold)
        except FileNotFoundError as exc:
            print(f"[✗] {exc}", file=sys.stderr)
            return 1
        print(f"✅ 已导出 → {OUT_JSON.relative_to(ROOT)}（{size / 1024:.1f} KB，最近 {args.hours} 小时）")
        return 0

    print(f"🔄 持续导出模式：每 {args.interval:.0f} 秒刷新一次，Ctrl+C 退出")
    print(f"   数据源 {db_path}")
    print(f"   输出   {OUT_JSON}")
    n = 0
    try:
        while True:
            try:
                size = dump(db_path, args.hours, args.threshold)
                n += 1
                payload = json.loads(OUT_JSON.read_text(encoding="utf-8"))
                cur = payload["current"]["celsius_smooth"]
                flag = "🚨" if payload["current"]["alarm"] else "  "
                print(f"   {payload['generated_at']}  {flag} 当前 {cur}℃  "
                      f"{size / 1024:.1f} KB  #{n}")
            except FileNotFoundError as exc:
                print(f"[✗] {exc}", file=sys.stderr)
                return 1
            except (sqlite3.Error, json.JSONDecodeError) as exc:
                print(f"[!] 本轮导出失败：{exc}", file=sys.stderr)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print(f"\n已停止，共导出 {n} 次。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

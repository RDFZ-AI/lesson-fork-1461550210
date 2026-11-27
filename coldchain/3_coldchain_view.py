#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
===============================================================================
 3_coldchain_view.py  ——  冷链温控预警系统 · Streamlit 实时监控大屏
===============================================================================
 功能：
   · 只读 SQLite 数据库 coldchain.db，展示最近 1 小时（可在侧边栏调整）的温度曲线
   · 借助 streamlit-autorefresh 每 3 秒自动刷新，无需手动按 R
   · Plotly 交互式折线图：平滑温度为主线，原始读数可叠加对比，8℃ 阈值红线标记
   · 最新温度 > 8℃ 时，页面最顶端弹出巨大红色报警，并显示报警发生的具体时间

 用法：
   streamlit run 3_coldchain_view.py
   （浏览器会自动打开 http://localhost:8501）

 注意：
   本页面只负责「看」，不负责「采」。数据要靠 2_sensor_reader.py 源源不断写进来。
===============================================================================
"""

import math
import os
import sqlite3
import sys
from datetime import datetime, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ------------------------------------------------------------------ 基本配置
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "coldchain.db")

ALARM_HIGH = 8.0            # 高温报警阈值（℃）——题目要求 > 8℃ 报警，侧边栏可临时调整
REFRESH_MS = 3000           # 自动刷新间隔（毫秒）——题目要求每 3 秒
OFFLINE_TIMEOUT_SEC = 20    # 超过这么久没有新数据，就认为采集脚本挂了（3 秒一采，容错 6 倍）
HISTORY_HOURS = 1           # 默认展示最近 1 小时
MAX_PLOT_POINTS = 700       # 单条曲线最多画多少个点；再多 Plotly 每次重绘会超过 3 秒，页面会卡在骨架屏

# 系统本地时区（数据库里存的就是带时区的本地时间，这里统一换算用）
LOCAL_TZ = datetime.now().astimezone().tzinfo

# ------------------------------------------------------------------ 页面设置
# st.set_page_config 必须是第一个 Streamlit 命令，否则会报错
st.set_page_config(
    page_title="冷链温控预警系统",
    page_icon="🧊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# 自动刷新组件（单独 try，没装也能把页面打开，只是不会自动刷新）
try:
    from streamlit_autorefresh import st_autorefresh
    HAS_AUTOREFRESH = True
except ImportError:                                        # pragma: no cover
    HAS_AUTOREFRESH = False


# ------------------------------------------------------------------ 全局样式
def inject_css() -> None:
    """注入少量 CSS：把报警条做得又大又醒目，指标卡做成卡片样式。"""
    st.markdown(
        """
        <style>
        /* 页面留白收紧一点，更像一块大屏 */
        .block-container { padding-top: 1.1rem; padding-bottom: 2rem; max-width: 1500px; }

        /* ★ 报警条：巨大字号 + 加粗 + 呼吸灯边框 */
        div[data-testid="stAlert"] {
            border-radius: 14px;
            overflow: hidden;
        }
        div[data-testid="stAlert"] p,
        div[data-testid="stAlert"] div[data-testid="stMarkdownContainer"] p {
            font-size: 1.45rem !important;
            font-weight: 800 !important;
            line-height: 1.6 !important;
            letter-spacing: 0.3px;
        }
        /* 只有红色（error）报警做呼吸灯；warning/info/success 保持安静 */
        div[data-testid="stAlert"]:has([data-testid="stAlertContentError"]) {
            animation: cc-breathe 1.8s ease-in-out infinite;
        }
        @keyframes cc-breathe {
            0%, 100% { box-shadow: 0 0 0 0 rgba(231, 76, 60, 0.55); }
            50%      { box-shadow: 0 0 0 12px rgba(231, 76, 60, 0.0); }
        }

        /* 指标卡 */
        div[data-testid="stMetric"] {
            background: #ffffff;
            border: 1px solid #e8eaed;
            border-radius: 14px;
            padding: 16px 20px 12px 20px;
            box-shadow: 0 1px 3px rgba(16, 24, 40, 0.05);
        }
        div[data-testid="stMetricValue"] { font-size: 1.95rem; font-weight: 700; }
        div[data-testid="stMetricLabel"] p { font-size: 0.92rem; color: #5b6472; }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ------------------------------------------------------------------ 数据读取
def load_temperature(hours: int):
    """
    从数据库读取最近 N 小时的数据。

    返回 (DataFrame, 是否退化为「全部最近记录」, 错误信息)
      · 数据库文件不存在      → 返回错误信息，页面给出明确指引
      · 选定时段内没有数据    → 退化取最近 60 条，保证有东西可看
    """
    if not os.path.exists(DB_PATH):
        return None, False, (
            f"找不到数据库文件：{DB_PATH}\n\n"
            f"请先在终端执行：`python 1_db_setup.py`"
        )

    sql_window = """
        SELECT ts, device_id, celsius_raw, celsius_smooth
        FROM temperature_logs
        WHERE ts >= ?
        ORDER BY ts ASC
        LIMIT 200000;
    """
    sql_latest = """
        SELECT ts, device_id, celsius_raw, celsius_smooth
        FROM temperature_logs
        ORDER BY ts DESC
        LIMIT 60;
    """

    try:
        # 普通连接即可（只跑 SELECT），不用 mode=ro，免得 WAL 的 -shm 文件让只读连接打不开
        conn = sqlite3.connect(DB_PATH, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            cutoff = (datetime.now().astimezone() - timedelta(hours=hours)).isoformat(
                timespec="seconds")
            df = pd.read_sql_query(sql_window, conn, params=(cutoff,))
            fallback = False
            if df.empty:
                df = pd.read_sql_query(sql_latest, conn)
                fallback = True
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return None, False, f"读取数据库失败：{exc}"

    if df.empty:
        return df, fallback, None

    # 时间统一转成带本地时区的 Timestamp，方便画图与比较
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce", utc=True).dt.tz_convert(LOCAL_TZ)
    df = df.dropna(subset=["ts"]).sort_values("ts").reset_index(drop=True)
    return df, fallback, None


# ------------------------------------------------------------------ 绘图
def downsample(df: pd.DataFrame, max_points: int = MAX_PLOT_POINTS) -> pd.DataFrame:
    """
    等间隔抽稀，把上万个点压到 max_points 以内。

    为什么必须做：大屏每 3 秒重绘一次，1 小时的 3 秒采样就是 1200 个点，
    Plotly 前端每次都要重新生成整条 SVG 路径，重绘耗时一旦超过 3 秒，
    下一个自动刷新又到了 —— 页面会永远停在骨架屏上转圈，看起来像「卡死」。
    抽稀到几百个点后，曲线的形状完全看不出来差别，但重绘能稳定在 1 秒内。

    注意：最后一个点（当前温度）一定会保留，否则指标卡和图对不上。
    """
    if df is None or df.empty or len(df) <= max_points:
        return df
    step = math.ceil(len(df) / max_points)
    sampled = df.iloc[::step]
    if len(sampled) == 0 or sampled.index[-1] != df.index[-1]:
        sampled = pd.concat([sampled, df.iloc[[-1]]])
    return sampled


def build_chart(df: pd.DataFrame, alarm_high: float, show_raw: bool) -> go.Figure:
    """构建 Plotly 温度折线图：平滑温度为主线，原始读数/超温点可选叠加。"""
    # 先抽稀：点数太多会让前端重绘超时，页面卡在骨架屏（详见 downsample 的注释）
    df = downsample(df)
    smooth_max = df["celsius_smooth"].max() if not df.empty else alarm_high
    y_max = max(alarm_high + 1.5, float(smooth_max) + 1.0)
    y_min = float(min(df["celsius_smooth"].min(), alarm_high - 4.0))

    fig = go.Figure()

    # ① 超温区域：阈值以上的淡淡红色背景，一眼就能看出「危险区」
    fig.add_hrect(
        y0=alarm_high, y1=y_max,
        fillcolor="rgba(231, 76, 60, 0.07)",
        line_width=0, layer="below",
    )

    # ② 原始读数：细灰线 + 小散点，用来和中位数滤波后的曲线做对比
    if show_raw:
        fig.add_trace(go.Scatter(
            x=df["ts"], y=df["celsius_raw"],
            mode="lines+markers",
            name="原始读数",
            line=dict(color="rgba(150, 158, 170, 0.55)", width=1),
            marker=dict(size=3, color="rgba(150, 158, 170, 0.5)"),
            hovertemplate="原始 %{y:.2f} ℃<extra></extra>",
        ))

    # ③ 平滑温度：主线
    fig.add_trace(go.Scatter(
        x=df["ts"], y=df["celsius_smooth"],
        mode="lines",
        name="平滑温度",
        # 用直线连接而不是 spline 样条：上位机数据本身就是密的，
        # 样条插值只会让前端多做几千次贝塞尔计算，肉眼几乎看不出区别
        line=dict(color="#2f6fed", width=2.6),
        hovertemplate="平滑 %{y:.2f} ℃<extra></extra>",
    ))

    # ④ 超温点：红色大圆点，报警在图上也要看得见
    over = df[df["celsius_smooth"] > alarm_high]
    if not over.empty:
        fig.add_trace(go.Scatter(
            x=over["ts"], y=over["celsius_smooth"],
            mode="markers",
            name="超温点",
            marker=dict(color="#e74c3c", size=9, line=dict(color="#ffffff", width=1)),
            hovertemplate="超温 %{y:.2f} ℃<extra></extra>",
        ))

    # ⑤ 阈值线
    fig.add_hline(
        y=alarm_high,
        line=dict(color="#e74c3c", width=1.8, dash="dash"),
        annotation_text=f"报警阈值 {alarm_high:.1f} ℃",
        annotation_position="top left",
        annotation_font=dict(color="#e74c3c", size=12),
    )

    # ⑥ 当前值：最后一个点单独标出来
    if not df.empty:
        last = df.iloc[-1]
        fig.add_trace(go.Scatter(
            x=[last["ts"]], y=[last["celsius_smooth"]],
            mode="markers",
            name="当前",
            marker=dict(size=15, color="#2f6fed", opacity=0.25),
            hoverinfo="skip", showlegend=False,
        ))

    fig.update_layout(
        height=470,
        margin=dict(l=8, r=12, t=34, b=8),
        template="plotly_white",
        hovermode="x unified",
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0,
                    bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(title=None, showgrid=False, tickformat="%H:%M"),
        yaxis=dict(title="温度 (℃)", gridcolor="rgba(16,24,40,0.07)",
                   zeroline=False, range=[y_min, y_max]),
    )
    return fig


# ------------------------------------------------------------------ 主界面
def main() -> None:
    inject_css()

    # ---------------------------------------------------- 侧边栏
    with st.sidebar:
        st.subheader("⚙️ 监控设置")
        hours = st.selectbox(
            "时间范围", options=[1, 3, 6, 12, 24], index=0,
            format_func=lambda h: f"最近 {h} 小时",
        )
        alarm_high = st.number_input(
            "报警阈值（℃）", min_value=-30.0, max_value=30.0,
            value=ALARM_HIGH, step=0.5, format="%.1f",
        )
        show_raw = st.checkbox("叠加原始读数", value=False,
                               help="打开后可以看到「开门毛刺」被中位数滤波抹平的过程")
        auto_refresh = st.checkbox("自动刷新", value=True,
                                   help=f"每 {REFRESH_MS / 1000:.0f} 秒重新读取一次数据库")

        st.divider()
        st.caption("**数据来源**")
        st.caption(f"数据库：`{DB_PATH}`")
        st.caption(f"采集脚本：`2_sensor_reader.py`")
        if not HAS_AUTOREFRESH:
            st.warning("未安装 streamlit-autorefresh，自动刷新不可用。\n\n"
                       "安装命令：`pip install streamlit-autorefresh`")

    # ---------------------------------------------------- 自动刷新（每 3 秒）
    if HAS_AUTOREFRESH and auto_refresh:
        st_autorefresh(interval=REFRESH_MS, key="coldchain_autorefresh")

    # ---------------------------------------------------- 读数据
    df, fallback, error = load_temperature(int(hours))

    # =================================================== ① 顶部报警区（页面最顶端）
    if error:
        st.error(f"❌ **监控大屏无法启动**\n\n{error}")
        st.stop()

    if df is None or df.empty:
        st.warning("📭 **数据库里还没有温度记录**\n\n"
                   "请另开一个终端窗口运行采集脚本：\n\n"
                   "```bash\npython 2_sensor_reader.py --mock\n```\n\n"
                   "（`--mock` 表示用模拟数据；接了真实 USB 传感器就去掉它）")
        st.stop()

    latest = df.iloc[-1]
    latest_ts = latest["ts"]
    latest_smooth = float(latest["celsius_smooth"])
    latest_raw = float(latest["celsius_raw"])
    device = latest["device_id"]

    now = pd.Timestamp.now(tz=LOCAL_TZ)
    stale_sec = max(0.0, (now - latest_ts).total_seconds())
    is_offline = stale_sec > OFFLINE_TIMEOUT_SEC
    is_over = latest_smooth > alarm_high

    ts_text = latest_ts.strftime("%Y-%m-%d %H:%M:%S")

    # ---- 超温：最顶端的巨大红色报警 ----
    if is_over:
        st.error(
            f"🚨 **超温报警！** 当前温度 **{latest_smooth:.2f} ℃**　"
            f"已超过 **{alarm_high:.1f} ℃** 安全阈值　　"
            f"｜　报警时间：**{ts_text}**　｜　设备：**{device}**"
        )
    elif is_offline:
        st.warning(
            f"⚠️ **数据已停止更新**　最后一条记录来自 **{ts_text}**"
            f"（已经是 {stale_sec:.0f} 秒前）\n\n"
            f"请检查 `2_sensor_reader.py` 是否还在运行，或 USB 传感器是否被拔掉。"
        )

    # =================================================== ② 标题
    st.markdown("### 🧊 冷链温控实时监控大屏")
    st.caption(
        f"设备 **{device}** ｜ 展示区间 **最近 {hours} 小时** ｜ "
        f"每 {REFRESH_MS / 1000:.0f} 秒自动刷新 ｜ "
        f"最后更新 **{ts_text}**"
        + ("　·　当前为历史数据（该时段内无新记录）" if fallback else "")
    )

    # =================================================== ③ 指标卡
    hour_avg = float(df["celsius_smooth"].mean())
    hour_max = float(df["celsius_smooth"].max())
    hour_min = float(df["celsius_smooth"].min())
    over_count = int((df["celsius_smooth"] > alarm_high).sum())

    # 与上一个采样点相比的温差（判断趋势）
    if len(df) >= 2:
        delta = latest_smooth - float(df.iloc[-2]["celsius_smooth"])
    else:
        delta = 0.0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(
        "当前温度（平滑）",
        f"{latest_smooth:.2f} ℃",
        delta=f"{delta:+.2f} ℃ / 3s",
        delta_color="inverse",          # 升上来是坏事 → 显示红色
        help="移动中位数滤波后的温度，是判断超温的依据",
    )
    c2.metric(
        "当前原始读数",
        f"{latest_raw:.2f} ℃",
        help="传感器直接读到的值，可能包含开门造成的瞬时毛刺",
    )
    c3.metric(
        f"{hours} 小时最高 / 平均",
        f"{hour_max:.2f} / {hour_avg:.2f} ℃",
        help=f"区间最低 {hour_min:.2f} ℃",
    )
    c4.metric(
        "数据新鲜度",
        "离线 ⛔" if is_offline else f"{stale_sec:.0f} 秒前",
        delta=f"{over_count} 条超温" if over_count else "无超温",
        delta_color="off",
        help=f"统计口径：最近 {hours} 小时共 {len(df)} 条记录",
    )

    # =================================================== ④ 温度曲线
    st.markdown("#### 📈 温度曲线")
    st.plotly_chart(
        build_chart(df, alarm_high, show_raw),
        width="stretch",
        config={"displayModeBar": False, "scrollZoom": False},
    )

    # =================================================== ⑤ 最近记录明细
    with st.expander(f"📋 最近 20 条采集记录（共 {len(df)} 条）", expanded=False):
        tail = df.sort_values("ts", ascending=False).head(20).copy()
        tail["时间"] = tail["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
        tail["设备"] = tail["device_id"]
        tail["原始温度(℃)"] = tail["celsius_raw"].round(2)
        tail["平滑温度(℃)"] = tail["celsius_smooth"].round(2)
        tail["状态"] = tail["celsius_smooth"].apply(
            lambda v: "🚨 超温" if v > alarm_high else "✅ 正常")

        st.dataframe(
            tail[["时间", "设备", "原始温度(℃)", "平滑温度(℃)", "状态"]],
            width="stretch", hide_index=True, height=420,
            column_config={
                "原始温度(℃)": st.column_config.NumberColumn(format="%.2f"),
                "平滑温度(℃)": st.column_config.NumberColumn(format="%.2f"),
            },
        )


if __name__ == "__main__":
    main()

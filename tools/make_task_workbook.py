#!/usr/bin/env python3
"""生成《智慧食堂 · 全量任务分解》Excel 工作簿（v3：客流预测 + 冷链温控 + 营养联动）。"""

from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

OUT = "/Users/hefan/Desktop/食堂/智慧食堂_全量任务分解.xlsx"

NAVY = "1F3864"
BLUE = "2E5C8A"
LIGHT = "F2F6FB"
PRI_HI = "FCE4E4"
PRI_MID = "FFF3D6"
PRI_LO = "EEEEEE"
CODE_BG = "EDF2F8"
SEC_BG = "DCE6F1"

THIN = Side(style="thin", color="D0D7E2")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

FONT = "Microsoft YaHei"
HEAD_FONT = Font(name=FONT, size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name=FONT, size=9.5, color="1A1A1A")
TITLE_FONT = Font(name=FONT, size=16, bold=True, color=NAVY)
SUB_FONT = Font(name=FONT, size=10, color="404040")
SEC_FONT = Font(name=FONT, size=11.5, bold=True, color=NAVY)
MONO = Font(name="Menlo", size=9.5, color="1F3864")

COLS = ["编号", "任务", "具体做什么（落到动作）", "产出物 / 文件位置", "验收标准", "负责角色", "工时(h)", "前置依赖", "优先级", "状态"]
WIDTHS = [7, 20, 58, 30, 30, 11, 7.5, 11, 8.5, 9]

A_COLS = ["编号", "主题", "目标（为什么必须做）", "自由发挥（任选其一即可）", "硬约束（不许破的底线）", "验收标准", "建议落点", "负责", "工时(h)", "优先级", "状态"]
A_WIDTHS = [7, 19, 30, 42, 34, 30, 22, 9, 7.5, 8.5, 9]



def _visual_len(text: str) -> int:
    """按列宽单位估算显示长度：中文算 2，其它算 1。"""
    n = 0
    for ch in str(text):
        n += 2 if ord(ch) > 127 else 1
    return n

def sheet_title(ws, text, subtitle=None, span=10):
    ws["A1"] = text
    ws["A1"].font = TITLE_FONT
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
    ws.row_dimensions[1].height = 26
    if subtitle:
        ws["A2"] = subtitle
        ws["A2"].font = SUB_FONT
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span)
        ws.row_dimensions[2].height = 18


def write_table(ws, start_row, rows, cols=COLS, widths=WIDTHS, prio_idx=8, status_idx=9):
    ncol = len(cols)
    for c, (name, w) in enumerate(zip(cols, widths), start=1):
        cell = ws.cell(row=start_row, column=c, value=name)
        cell.font = HEAD_FONT
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.row_dimensions[start_row].height = 32

    for r, row in enumerate(rows, start=start_row + 1):
        for c, val in enumerate(row, start=1):
            cell = ws.cell(row=r, column=c, value=val)
            cell.font = BODY_FONT
            cell.border = BORDER
            if c in (3, 4, 5):
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            elif c == 1:
                cell.alignment = Alignment(horizontal="center", vertical="top")
            elif c in (ncol - 1, ncol, 6, 8):
                cell.alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
            else:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
            if (r - start_row) % 2 == 0:
                cell.fill = PatternFill("solid", fgColor=LIGHT)

        fill = {"高": PRI_HI, "中": PRI_MID, "低": PRI_LO}.get(row[prio_idx])
        if fill:
            ws.cell(row=r, column=prio_idx + 1).fill = PatternFill("solid", fgColor=fill)

        lines = 1
        for c, val in enumerate(row, start=1):
            if isinstance(val, str) and c in (3, 4, 5, 2):
                avail = max(widths[c - 1] - 1, 6)
                lines = max(lines, -(-_visual_len(val) // avail))
        ws.row_dimensions[r].height = min(max(30, lines * 14 + 6), 190)

    last = start_row + len(rows)
    ws.auto_filter.ref = f"A{start_row}:{get_column_letter(ncol)}{last}"
    ws.freeze_panes = f"B{start_row + 1}"

    dv = DataValidation(type="list", formula1='"未开始,进行中,已完成,阻塞"', allow_blank=True)
    dv.error = "请从下拉列表中选择状态"
    ws.add_data_validation(dv)
    st = get_column_letter(status_idx + 1)
    dv.add(f"{st}{start_row + 1}:{st}{last + 40}")
    return last


def build_area_sheet(wb, name, title, subtitle, rows, **kw):
    ws = wb.create_sheet(name)
    sheet_title(ws, title, subtitle, span=len(kw.get("cols", COLS)))
    write_table(ws, 4, rows, **kw)
    return ws


# ================= A · 网页制作 =================
A = [
    ["A01", "三屏投放（预测 / 冷链 / 营养）", "三个方向能「一块屏分栏」或「多块屏各投一屏」，答辩现场一键切换。",
     "①单屏三栏 ②三屏独立地址（#/screen/forecast、#/screen/coldchain、#/screen/nutrition）③九宫格 ④15 秒轮播 ⑤双屏对比「本周 vs 上周」。",
     "所有视图只读 data/*.json；单文件打包后离线可用；1920×1080 与 3840×1080 下都不得横向滚动或裁字。",
     "任选两种形态，各在 1920 与 3840 宽截图：内容完整、后排可读、切屏不闪白。",
     "web/assets/js/ 新建 layout 模块 + 路由", "网页组", 8, "高", "未开始"],

    ["A02", "每屏「一句话结论」", "观众 3 秒知道现在该干什么，不用读数字。",
     "横幅、字幕条、右下浮层、大字号卡片；也可以做成会变色的状态条。",
     "结论必须由数据算出（等待最短的窗口 / 最缺的营养维度），不许写死；无数据时整条隐藏。",
     "改 JSON 后结论跟着变；删数据后整条消失。",
     "各屏统一位置", "网页组", 2, "高", "未开始"],

    ["A03", "未来 30 分钟预测可视化", "把「预测」这件事画出来，而不是只给一个数字。",
     "折线+置信区间、6 根 5 分钟柱子、热力条、仪表盘、动效倒计时；也可以做成「未来半小时时间轴」。",
     "必须显示「预测」字样与时间范围；到达率接近服务上限时要显示「拥堵」而不是天文数字；置信区间画不出就注明「区间暂缺」。",
     "选一个窗口，能看到未来 6 个点的预测等待分钟数，且随刷新变化。",
     "预测屏主图", "网页组", 4, "高", "未开始"],

    ["A04", "联动推荐卡（核心创新）", "把「缺什么」和「去哪吃、要不要排队」连成一句话，这是本项目最有记忆点的画面。",
     "一张卡片、一条气泡、一个「营养师 + 导航」组合；也可以做「三步推理」动效：缺蛋白质 → 2 号窗口有肉 → 预计等 2 分钟。",
     "推荐必须同时引用营养缺口数据与预测等待数据；两条数据缺一时不得编造，改为只显示缺口或只显示等待。",
     "点开推荐卡能看到理由链；改 nutrition.json 的缺口，推荐窗口随之变化。",
     "营养屏顶部 + 总览页", "网页组", 6, "高", "未开始"],

    ["A05", "冷链实时曲线与告警", "让「温度」这件事一眼看懂：现在多少度、有没有超标、哪个柜子。",
     "温度折线+阈值带、当前温度大数字、设备卡片墙、告警时间线、超限闪烁。",
     "必须区分「冷藏 0–4℃」「冷冻 ≤-18℃」两类阈值；设备离线与超温要用不同颜色，不能都变红。",
     "能看到至少 2 个设备的温度曲线与 1 条超温告警。",
     "冷链屏", "网页组", 4, "高", "未开始"],

    ["A06", "答辩用参数面板", "现场能改参数看结论怎么变——最有说服力的一幕。",
     "滑杆（出餐速度、到场人数）、预设场景（午高峰/平峰/下雨）、「如果多开一个窗口」模拟。",
     "调参只影响前端计算，不写回 JSON；必须有重置；所有依赖图同步刷新。",
     "拖滑杆，等待时间与推荐结果同时变化；重置回初始。",
     "预测屏右侧抽屉", "网页组", 3, "中", "未开始"],

    ["A07", "Kiosk 紧凑屏", "挂食堂电视无人值守也能跑。",
     "全屏、隐藏导航、30 秒刷新、防烧屏位移、断线提示条。",
     "无键鼠可用；刷新失败必须有提示，不能白屏。",
     "断网 30 秒出提示，恢复后自动回正常。",
     "#/kiosk 视图", "网页组", 3, "中", "未开始"],

    ["A08", "缺数据降级", "某个 JSON 没送来时页面照常可用。",
     "卡片级灰块提示、上次成功时间、整块隐藏。",
     "控制台只 warn；一个文件缺失不影响其余两屏。",
     "删 forecast.json，其余页面全部正常。",
     "数据加载层", "网页组", 1, "高", "未开始"],

    ["A09", "试用反馈入口", "试用的人一分钟能把意见交回来。",
     "页脚按钮、二维码、角落常驻条，外链问卷。",
     "手机可点；不遮挡内容；三个问题（看得懂吗/有用吗/哪最别扭）。",
     "手机扫码能提交。",
     "页脚 + 外部问卷", "网页+运营", 1, "高", "未开始"],

    ["A10", "空槽位页降级", "「新分项目」没数据时也像个正经页面。",
     "占位说明、待认领文案、示例数据开关。",
     "不显示空表格；写清改哪个文件能上线。",
     "点进去有明确说明与下一步。",
     "通用页渲染", "网页组", 1, "中", "未开始"],

    ["A11", "投影放大模式", "教室投影后排能看清。",
     "字号 ×1.15、隐藏次要信息、专门的演讲模式。",
     "状态要记住；放大后不横向滚动。",
     "按一下变大，刷新保持。",
     "顶部工具条", "网页组", 2, "中", "未开始"],

    ["A12", "打印 / PDF 导出", "老师要材料能直接出 PDF。",
     "打印样式、一页一屏、页眉页脚。",
     "隐藏按钮与滚动条；面板不跨页；深色背景强制浅色打印。",
     "Ctrl+P 预览每页完整可读。",
     "打印样式表", "网页组", 1, "中", "未开始"],

    ["A13", "键盘可达性", "答辩时鼠标常抽风。",
     "Tab 顺序、焦点环、方向键切屏、数字键跳页。",
     "焦点可见；顺序与视觉一致。",
     "只用键盘走完三屏并触发刷新。",
     "全局样式 + 快捷键", "网页组", 0.5, "低", "未开始"],

    ["A14", "站点图标", "http 访问不再 404。",
     "内联 SVG favicon。",
     "不增加额外请求；单文件同样生效。",
     "控制台无 favicon 404。",
     "index.html head", "网页组", 0.3, "低", "未开始"],

    ["A15", "数据新鲜度提示", "避免「这数据是三天前的」尴尬。",
     "显示数据生成时间、超 7 天变灰、标注「演示样本」。",
     "文案不得暗示实时；跨天打开不显陈旧。",
     "把时间改成 10 天前，出现「数据未更新」。",
     "页脚 / 状态条", "网页组", 0.5, "中", "未开始"],

    ["A16", "首屏骨架", "慢机或断网先看到结构。",
     "KPI 骨架块、面板骨架线。",
     "骨架消失无残影；不阻塞交互。",
     "限速 3G 下先出骨架再出数字。",
     "数据加载层", "网页组", 0.5, "低", "未开始"],

    ["A17", "中文与数字排版", "数字不跳、标题层级清楚。",
     "等宽数字、字号阶梯、行高微调。",
     "同列数字右对齐；标题两档字重。",
     "肉眼无明显混乱。",
     "全局样式", "网页组", 0.5, "低", "未开始"],

    ["A18", "文档同步", "别人照着文档能接上。",
     "INTERFACE.md、README、截图三处同步。",
     "字段或页面 id 一改，文档同 PR 更新。",
     "新人按文档独立跑通一次。",
     "web/docs/INTERFACE.md", "网页组", 0.5, "高", "未开始"],

    ["A19", "截图与演示素材", "PPT、README、GitHub 都要图。",
     "三屏各一张、深色浅色各一套、含分屏形态图。",
     "与当前版本一致。",
     "screenshots/ 与线上版本对得上。",
     "screenshots/", "网页组", 0.5, "中", "未开始"],

    ["A20", "回归流程", "每次改完都保证还能演示。",
     "一条命令打包 + 三屏自测清单。",
     "打包失败要报错退出；自测覆盖分屏与单屏。",
     "改完任一处跑一遍全通过。",
     "tools/ + docs/自测清单", "网页组", 0.5, "高", "未开始"],
]

# ================= B · 客流预测 =================
B = [
    ["B01", "生成模拟刷卡流水", "按真实食堂节奏造数据：窗口 1–6、每天三餐、早 07:00–08:30 / 午 11:20–12:50 / 晚 17:00–18:30 双峰；字段 ts、card_hash、window_id、amount、items。至少 60 天。", "data/traffic_raw.csv（60 天，约 8–12 万行）", "字段齐全、时间连续、无明显空洞", "数据组", 3, "—", "高", "未开始"],
    ["B02", "清洗与聚合", "剔除重复刷卡与退费；按 5 分钟桶聚合，得到「窗口 × 日期 × 时段 → 人数/金额」；生成 5 分钟粒度宽表。", "data/traffic_5min.csv", "桶内人数之和 = 原始记录数", "数据组", 2, "B01", "高", "未开始"],
    ["B03", "探索性分析", "画出每个窗口的分时曲线、周内差异（周一二 vs 周五）、双峰形态；找出最挤的时段与最闲的窗口。", "docs/EDA.md + 3 张图", "能说清「什么时候最挤、哪个窗口最闲」", "数据组", 3, "B02", "高", "未开始"],
    ["B04", "特征工程", "构造：小时、分钟、星期、是否午高峰、过去 1/2/3 个桶人数、同窗口同星期同期均值、窗口类别（面/饭/小炒/汤）。", "data/features.csv", "每行特征可解释、无泄漏", "数据组", 3, "B02", "高", "未开始"],
    ["B05", "基线模型", "先做最简单的：同窗口、同星期、同时段的 4 周均值。这是后面所有模型的地板线。", "baseline.py", "跑通并输出 MAE", "数据组", 2, "B04", "高", "未开始"],
    ["B06", "进阶模型", "Ridge 回归（可解释）或 LightGBM（效果更好）；5 折时序交叉验证；必须与基线对比。", "forecast_model.py", "MAE 至少比基线低 15%", "数据组", 6, "B05", "高", "未开始"],
    ["B07", "误差评估", "算 MAE、MAPE，按窗口、按时段分别看；找出误差最大的场景并说明原因（新窗口冷启动、考试周）。", "docs/预测评估.md", "有分窗口误差表，最差场景有解释", "数据组", 3, "B06", "高", "未开始"],
    ["B08", "未来 30 分钟预测", "以当前时刻为起点，预测未来 6 个 5 分钟桶的到达人数；给出点预测 + 简单区间（±1 个 MAE 或分位数）。", "predict_upcoming.py", "输出 6 行 × 每窗口", "数据组", 3, "B06", "高", "未开始"],
    ["B09", "到达率 → 等待分钟", "λ = 预测每分钟到达人数；μ = 60 / 该窗口平均出餐秒数；ρ = λ/μ；M/M/1 的 Wq = ρ/(μ(1−ρ))；ρ>0.95 或等待 >30 分钟时截断并标「拥堵」。", "docs/等待时间公式.md + calc.py", "同一 λ 下，出餐慢的窗口等待更长", "数据组", 3, "B08", "高", "未开始"],
    ["B10", "输出 forecast.json", "按 web/docs/INTERFACE.md 生成：生成时间、时间粒度、每个窗口 6 个点的 {ts, people, wait_min, level, confidence}。", "web/data/forecast.json", "前端能直接渲染，字段无缺省", "数据组", 2, "B09", "高", "未开始"],
    ["B11", "冷启动与兜底", "新窗口/新档口没有历史时，用同类别窗口均值；数据缺失时退化到基线模型，并标注「低置信」。", "fallback.py", "删掉某窗口历史，仍能输出预测", "数据组", 2, "B10", "中", "未开始"],
    ["B12", "异常与脏数据", "处理重复刷卡、退费、跨零点、设备时钟偏移；写清丢弃规则，不许静默吞数据。", "docs/数据规则.md", "每条规则有数量统计", "数据组", 2, "B02", "中", "未开始"],
    ["B13", "出餐时长采集", "每个窗口测 t_avg：菜单标称 + 现场秒表测 20 单取中位数；一个窗口卖多菜时按占比加权。", "data/service_times.csv", "6 个窗口各有数值与来源", "数据组", 2, "—", "高", "未开始"],
    ["B14", "模型解释材料", "给答辩用的 3 张图：特征重要性、预测 vs 实际、误差分布；配 3 句话解释。", "docs/模型说明.md", "非技术听众能听懂", "数据组", 2, "B07", "中", "未开始"],
    ["B15", "预测自检脚本", "每次生成 forecast.json 后跑：点数=6、时间递增、人数非负、等待与人数单调一致。", "tools/check_forecast.py", "故意写错一处能报错", "数据组", 1, "B10", "高", "未开始"],
]

# ================= C · 营养 =================
C = [
    ["C01", "拿到食堂菜单", "向食堂经理要常供菜单 30–50 道；拍价目表；确认每份分量。", "菜单照片 + 清单", "≥30 道，含主食与汤", "数据组", 0.5, "外部（食堂）", "高", "未开始"],
    ["C02", "建菜品营养表", "按《中国食物成分表》填 6 项：热量、蛋白质、脂肪、碳水、膳食纤维、维生素矿物质；注明来源。", "data/dishes.csv", "30 道 × 6 字段无空值", "数据组", 4, "C01", "高", "未开始"],
    ["C03", "六维评分规则", "定达标线（蛋白 60g/日、纤维 25g/日等）与权重，输出 0–100 分；规则写成文档。", "docs/营养评分规则.md", "照文档能算出同一分数", "数据组", 2, "C02", "高", "未开始"],
    ["C04", "菜品 → 窗口映射", "每道菜属于哪个窗口（1 号盖饭、2 号肉食…）；这是联动推荐的前提，必须和 queue 的窗口 id 对齐。", "data/dish_window.csv", "每道菜有且只有一个窗口", "数据组", 1, "C02", "高", "未开始"],
    ["C05", "生成 nutrition.json", "按契约生成 students[]：kpis、radar、advice、trend、meals、records；先做 1 人跑通再批量。", "web/data/nutrition.json", "字段齐全、页面无报错", "数据组", 2, "C03", "高", "未开始"],
    ["C06", "营养缺口检测", "对每个学生算「达标线 − 实际摄入」，取缺口最大的 1–2 维，输出缺口量与单位（如 蛋白质 −22g）。", "gap.py", "每人输出结构化缺口", "数据组", 2, "C05", "高", "未开始"],
    ["C07", "联动推荐规则", "缺口维度 → 该维度含量高的候选菜 → 对应窗口 → 取预测等待最短者；并列时优先距离近/价格低；明确写出排序规则。", "docs/推荐规则.md", "规则可手算复现，含 3 个例子", "数据组", 3, "C04", "高", "未开始"],
    ["C08", "推荐文案生成", "模板句：「你本周蛋白质还差 22g，建议去 2 号肉食窗口（卤肉饭），预计等 2 分钟」。数字全部来自数据，禁止写死。", "recommend.py", "改缺口或预测，句子跟着变", "数据组", 2, "C07", "高", "未开始"],
    ["C09", "家长周报模板", "一页：本周得分、三个亮点、两条建议、一句提醒；不出现消费明细。", "docs/周报模板.md", "一页读完，无隐私字段", "数据组", 1, "C05", "中", "未开始"],
    ["C10", "推送模拟与接口", "按钮出「已推送（模拟）」；INTERFACE 写清真实推送需要什么（企业微信 Webhook / Server 酱）。", "INTERFACE.md 推送章节", "字段说明完整", "数据组", 0.5, "C05", "中", "未开始"],
    ["C11", "建议话术库", "每个维度 5–8 条可执行建议，避免「注意营养」这种空话。", "data/advice.json", "六维各 ≥5 条", "数据组", 2, "C03", "中", "未开始"],
    ["C12", "数据自检", "Σ菜品热量=日总热量；与周均值差<5%；缺口量与 radar 分值方向一致。", "check_nutrition.py", "三项全过", "数据组", 1, "C05", "高", "未开始"],
    ["C13", "隐私边界", "家长端只给结论与建议；学生用化名；温度与刷卡数据不做个人关联。", "docs/隐私说明.md", "页面与文档一致", "数据组", 0.5, "C09", "高", "未开始"],
]

# ================= D · 对接 =================
D = [
    ["D01", "冻结数据契约", "INTERFACE.md 定版：字段名、类型、单位、必填/可选；只增不改。", "web/docs/INTERFACE.md", "三方各写一次都能通过校验", "对接组", 0.5, "—", "高", "未开始"],
    ["D02", "目录与归属", "data/traffic_*.csv 归预测组、forecast.json 归预测组、coldchain.json 归硬件组、nutrition.json 归数据组；一人一文件。", "INTERFACE.md", "每个文件只有一人可写", "对接组", 0.3, "D01", "高", "未开始"],
    ["D03", "本地联调环境", "web/ 下 python3 -m http.server 8600；单文件版走内联数据，联调必须用多文件版。", "启动命令写进 README", "改 JSON 刷新即生效", "对接组", 0.3, "—", "高", "已完成"],
    ["D04", "JSON 校验脚本", "tools/validate_data.py：必填字段、类型、枚举（tone/level）、数值范围、时间格式。", "tools/validate_data.py", "写错一处能报出文件与字段", "对接组", 2, "D01", "高", "未开始"],
    ["D05", "历史快照回放", "每次演示前把 data/*.json 拷到 data/history/YYYY-MM-DD/，答辩可「上周 vs 本周」。", "data/history/", "能切回任意一天", "对接组", 1, "D01", "中", "未开始"],
    ["D06", "向后兼容", "新增字段可选；前端读不到用默认值；禁止删字段与改含义。", "INTERFACE.md 版本记录", "旧 JSON 在新前端仍能渲染", "对接组", 0.5, "D01", "中", "未开始"],
    ["D07", "GitHub 首次 push", "PAT 认证：清理钥匙串旧凭据（git credential-osxkeychain erase），用 Token 作密码推送。", "github.com/hjyemss/shitang", "仓库可见 web/、dist/、docs/", "对接组", 0.5, "—", "高", "阻塞"],
    ["D08", "分支与合并", "main 永远可运行；功能走 feature/xxx；合并前自测三屏。", "CONTRIBUTING.md", "main 永远可演示", "对接组", 0.3, "D07", "中", "未开始"],
    ["D09", "PR 模板", "三问：改了什么、怎么验证、影响哪屏/哪个字段。", ".github/pull_request_template.md", "每个 PR 都能填", "对接组", 0.3, "D07", "低", "未开始"],
    ["D10", "每周集成日", "固定每周一次合并 + 三屏自测 + 换截图。", "周会记录", "连续两周不断档", "对接组", 0.3, "D07", "中", "未开始"],
    ["D11", "接入自测清单", "JSON 能解析、字段齐、刷新后数字变、异常不白屏。", "docs/接入自测清单.md", "四项全过才合并", "对接组", 0.5, "D04", "高", "未开始"],
    ["D12", "演示/真实切换", "两套目录（data/ 与 data-demo/）或一个开关；答辩用演示数据。", "前端配置项", "切换不改代码", "对接组", 0.5, "D05", "中", "未开始"],
    ["D13", "静态托管（可选）", "GitHub Pages 或校内服务器放 dist 单文件。", "线上 URL", "手机能打开", "对接组", 2, "D07", "低", "未开始"],
    ["D14", "traffic.json 契约", "刷卡流水字段：ts（YYYY-MM-DD HH:MM:SS）、card_hash（脱敏）、window_id、amount、items[]；明确不得含明文卡号。", "INTERFACE.md + 示例文件", "示例能通过校验脚本", "对接组+预测组", 1, "D01", "高", "未开始"],
    ["D15", "forecast.json 契约", "字段：generated_at、granularity_min=5、horizon=6、windows[]{id,name,points[]{ts,people,wait_min,level,confidence}}。", "INTERFACE.md + 示例文件", "6 个点、时间递增、level 三值", "对接组+预测组", 1, "D01", "高", "未开始"],
    ["D16", "coldchain.json 契约", "字段：devices[]{id,name,type(冷藏/冷冻),min,max,online}、series[]{ts,celsius}、alerts[]{ts,device,level,value,text}。", "INTERFACE.md + 示例文件", "阈值带与告警字段齐全", "对接组+硬件组", 1, "D01", "高", "未开始"],
    ["D17", "recommend.json 契约", "字段：student、gap（维度/差额/单位）、target（窗口/菜品）、wait_min、reason（理由链数组）。", "INTERFACE.md + 示例文件", "reason 能拼成一句人话", "对接组+数据组", 1, "C08", "高", "未开始"],
    ["D18", "时间与时区约定", "全部时间字符串用 Asia/Shanghai、YYYY-MM-DD HH:MM:SS；禁止混用毫秒时间戳与本地时间。", "INTERFACE.md", "三个模块时间能直接比较", "对接组", 0.5, "D01", "中", "未开始"],
]

# ================= E · 运营调研 =================
E = [
    ["E01", "学生试用 5 人", "手机打开单文件，只观察不提示；三问：看得懂吗/有用吗/哪最别扭。", "试用记录", "5 份可用反馈（≥3 条具体）", "运营", 3, "A09", "高", "未开始"],
    ["E02", "食堂管理者访谈", "问：什么时候最挤、怎么决定备多少、最怕冷链出什么事。不要问「你想要什么功能」。", "访谈纪要", "≥3 条可落地痛点", "运营", 2, "—", "高", "未开始"],
    ["E03", "试用记录表", "表头：姓名、时间、做了什么、卡在哪、一句话建议。", "docs/试用记录.md", "能按日期回看", "运营", 1, "E01", "中", "未开始"],
    ["E04", "一页试用结论", "最常卡住的点、最想要的、下一步改什么。", "docs/试用结论.md", "一页读完有数字", "运营", 2, "E01", "中", "未开始"],
    ["E05", "一卡通数据申请", "向学校要脱敏刷卡统计（只到窗口/时段，不要个人明细）；说明用途与保留期限；问清是否需要书面申请。", "沟通记录 + 授权说明", "拿到数据或明确替代方案", "运营", 3, "—", "高", "未开始"],
    ["E06", "冷链点位与阈值调研", "确认冷库/保温柜/留样柜的位置、现有温度计、学校执行的温度标准（冷藏/冷冻各是多少度）。", "docs/冷链调研.md", "列清 3 个点位与阈值", "运营", 2, "—", "高", "未开始"],
    ["E07", "隐私与合规自查", "检查：无明文卡号、无个人温度关联、演示数据全标注；冷链记录是否需要留存备查。", "docs/隐私说明.md", "逐条对照通过", "运营", 1, "C13", "高", "未开始"],
    ["E08", "参考案例调研", "查 3–5 个食堂数字化/冷链监测案例（含失败），提炼「怎么落地、卡在哪」。", "docs/调研.md", "≥3 个案例各一句结论", "运营", 3, "—", "低", "未开始"],
    ["E09", "成本核算", "三档：纯软件（0 元）、单点位冷链（传感器+旧笔记本）、多点位+云（3 个传感器+云主机）。", "docs/成本清单.md", "各档总价与替代方案", "运营", 2, "—", "中", "未开始"],
    ["E10", "答辩材料", "PPT 10 页内 + 5 分钟讲稿 + 8 个预设问题的答案（预测准吗、硬件多少钱、隐私）。", "答辩/ 目录", "计时能 5 分钟讲完", "运营", 6, "E04", "高", "未开始"],
    ["E11", "招募说明", "一页：三个方向各要会什么、每周几小时、能得到什么。", "docs/招募.md", "≥3 人表示有兴趣", "运营", 1, "F03", "中", "未开始"],
]

# ================= F · 项目交付 =================
F = [
    ["F01", "仓库结构整理", "根目录只留 README/PROJECT_INTRO/dist/web/docs/tools/screenshots/archived；.gitignore 排除 .venv 与数据大文件。", "仓库根目录", "新同学 1 分钟找到入口", "项目组", 1, "D07", "高", "未开始"],
    ["F02", "版本与 Release", "v1.0 打 tag + release notes（新增什么、怎么打开、已知问题）。", "GitHub Releases", "有可下载的 dist", "项目组", 1, "D07", "中", "未开始"],
    ["F03", "三件套文档重写", "方向已改：README/PROJECT_INTRO/INTERFACE 全部按「预测+冷链+营养」重写，删除排队检测与楼层分流描述。", "README.md 等", "三份文档无旧方案残留", "项目组", 3, "D01", "高", "未开始"],
    ["F04", "证据归档", "预测误差表、温度曲线截图、推荐案例、试用记录统一进 docs/evidence/，文件名带日期。", "docs/evidence/", "答辩能随手翻出证据", "项目组", 1, "E03", "中", "未开始"],
    ["F05", "周报", "每周三行：做了什么、卡在哪、下周做什么。", "周报", "连续四周不断档", "项目组", 0.3, "—", "低", "未开始"],
    ["F06", "风险预案落地", "H 表每条风险写成一句话可执行预案，贴进 README。", "docs/风险预案.md", "每条都有替代路径", "项目组", 1, "—", "高", "未开始"],
    ["F07", "答辩演练", "计时 5 分钟走「问题→方案→现场演示→边界→下一步」；录像回看卡壳点。", "答辩/演练记录", "两次都在 5 分钟内", "项目组", 2, "E10", "高", "未开始"],
    ["F08", "交付物备份", "dist + data/*.json + 模型脚本 + 传感器配置打成 zip，U 盘与网盘各一份。", "backup/ 或网盘", "换电脑能直接演示", "项目组", 0.3, "A20", "高", "未开始"],
    ["F09", "交接文档", "假设你明天不在：怎么生成预测、怎么读温度、怎么重新打包。", "web/README.md 附录", "陌生人照文档跑通一次", "项目组", 2, "F01", "中", "未开始"],
    ["F10", "合规声明", "页面与文档统一声明：演示数据、不做人脸识别、不存明文卡号、不向学生收费。", "页脚 + README", "三处一致", "项目组", 0.5, "E07", "高", "已完成"],
    ["F11", "旧方案归档", "把 YOLO 训练手册、摄像头部署方案移到 archived/，README 注明「已废弃，原因：方案调整」。", "archived/", "新人不会被旧文档带偏", "项目组", 0.5, "F01", "高", "未开始"],
]

# ================= G · 冷链温控 =================
G = [
    ["G01", "传感器选型", "要求：USB 接口、Linux 免驱或被内核支持（DS18B20+USB 转串口 / TEMPer 类 / Arduino 方案）、量程 −20~60℃、精度 ±0.5℃、可长期通电。列出 3 个候选与价格。", "docs/选型对比.md", "3 个候选各有 Linux 支持证据", "硬件组", 3, "E06", "高", "未开始"],
    ["G02", "采购与到货验收", "下单 2 只（1 只备用）；到货先测：室温读数、开水/冰水两点，确认无坏点。", "采购记录", "两只都能读出合理温度", "硬件组", 1, "G01", "高", "未开始"],
    ["G03", "Linux 识别设备", "插上后看 lsusb、dmesg 末尾、ls /dev/ttyUSB* 或 /dev/hidraw*；记录厂商 ID 与稳定设备名。", "docs/设备识别.md", "能定位到唯一设备节点", "硬件组", 1, "G02", "高", "未开始"],
    ["G04", "权限与 udev 规则", "写 /etc/udev/rules.d/99-temp.rules 绑定固定名字（如 /dev/temp0），加 plugdev 组权限，避免每次 sudo。", "udev 规则文件", "拔插后设备名不变、无需 sudo", "硬件组", 1, "G03", "高", "未开始"],
    ["G05", "读温脚本", "pyserial 或 hidapi 按协议读原始值 → 校验 → 转摄氏度；10 秒一次；失败重试 3 次后记错误。", "coldchain/reader.py", "连续 30 分钟读数稳定、无异常值", "硬件组", 3, "G04", "高", "未开始"],
    ["G06", "数据平滑", "中位数滤波去除开门瞬间毛刺；EMA 平滑用于展示；原始值必须保留（不能只存平滑值）。", "coldchain/smooth.py", "开门 30 秒内不触发误报", "硬件组", 2, "G05", "高", "未开始"],
    ["G07", "本地存储", "SQLite 表 temperature(id, ts, device_id, celsius_raw, celsius_smooth)；按天分区或定期归档，避免无限增长。", "coldchain.db", "一天数据 < 2 MB", "硬件组", 2, "G05", "高", "未开始"],
    ["G08", "阈值与分级", "冷藏 0–4℃、冷冻 ≤−18℃（以学校实际标准为准）；分三级：正常 / 预警（连续 5 分钟越界）/ 严重（连续 15 分钟或 >8℃）。", "coldchain/rules.py", "造 5 分钟越界数据能准确报警", "硬件组", 2, "G06", "高", "未开始"],
    ["G09", "断线与离线检测", "60 秒无新数据判设备离线；记录离线起止；恢复后补一条「已恢复」。", "coldchain/health.py", "拔掉传感器 60 秒后状态变离线", "硬件组", 1.5, "G07", "高", "未开始"],
    ["G10", "告警通道", "先打通本地日志 + 控制台；再接入企业微信机器人 webhook（或邮件）；消息含设备、当前温度、持续时间、建议动作。", "coldchain/notify.py", "越界 5 分钟内收到一条消息", "硬件组", 3, "G08", "高", "未开始"],
    ["G11", "守护进程", "systemd 服务：开机自启、异常自动重启、日志走 journald、重启次数限制。", "coldchain.service", "kill -9 后 10 秒内自恢复", "硬件组", 2, "G07", "高", "未开始"],
    ["G12", "云端部署", "一台云主机（Ubuntu）：装 Python 依赖、复制代码、systemd 启动、防火墙只开必要端口、nginx 反代读接口。", "服务器 + 部署文档", "公网能拿到 /api/coldchain", "硬件组", 4, "G11", "中", "未开始"],
    ["G13", "数据回传与补传", "本地攒批 → HTTP POST 到云端；断网时本地队列缓存，恢复后按时间顺序补传，服务端按 ts 去重。", "coldchain/uploader.py", "断网 10 分钟数据不丢", "硬件组", 3, "G12", "中", "未开始"],
    ["G14", "传感器校准", "冰水混合物（0℃）与室温两点比对；偏差 >0.5℃ 记录补偿值；标定日期写进设备台账。", "docs/校准记录.md", "两点误差 ≤0.5℃", "硬件组", 2, "G02", "中", "未开始"],
    ["G15", "安装点位", "冷库内壁（避开风扇与门口）、保温柜中层、留样柜门侧；探头不贴金属壁、不被食材压住。", "点位照片", "三个点位温度合理、走线安全", "硬件组", 3, "G01", "中", "未开始"],
    ["G16", "运维与容量", "日志轮转、磁盘阈值告警、证书到期提醒、备份 coldchain.db 每周一次。", "docs/运维手册.md", "模拟磁盘将满能收到提醒", "硬件组", 2, "G12", "低", "未开始"],
]

# ================= H · 风险 =================
H = [
    ["H01", "风险：拿不到一卡通数据", "影响：预测模块没有真数据。预案：用「公开客流模式 + 食堂提供的粗略统计」构造模拟流水，页面标注「模拟数据」；同时提交数据申请。", "影响：只能用模拟数据", "30 分钟内可切换到模拟数据集", "预测组", 0.5, "E05", "高", "未开始"],
    ["H02", "风险：预测不准", "影响：结论不可信。预案：只给「相对排序 + 区间」而不是精确分钟；页面注明「预测值，仅供参考」；误差表主动放进答辩材料。", "影响：口径要改", "页面文案与误差表一致", "预测组", 1, "B07", "高", "未开始"],
    ["H03", "风险：传感器读数漂移", "影响：误报或漏报。预案：两点校准 + 每月复校 + 与食堂现有温度计比对；偏差超 1℃ 直接换探头。", "影响：数据不可用", "校准记录可查", "硬件组", 1, "G14", "高", "未开始"],
    ["H04", "风险：USB 掉线", "影响：曲线断点、告警失效。预案：udev 固定设备名 + 重连重试 + 60 秒离线判定 + systemd 自动重启。", "影响：冷链屏数据缺失", "拔插 3 次仍能自动恢复", "硬件组", 1, "G09", "高", "未开始"],
    ["H05", "风险：云端不可达", "影响：数据传不上去。预案：本地缓存队列 + 恢复后补传 + 服务端去重；演示时以本地为准。", "影响：云端看板空白", "断网 10 分钟不丢数据", "硬件组", 1, "G13", "中", "未开始"],
    ["H06", "风险：频繁开门导致误报", "影响：告警疲劳。预案：连续 5 分钟越界才预警、15 分钟才严重；开门时段标记「短时波动」不计入。", "影响：告警没人看", "模拟开门 30 秒不告警", "硬件组", 1, "G08", "高", "未开始"],
    ["H07", "风险：温度阈值与学校规范不一致", "影响：结论被质疑。预案：以学校食品安全管理员确认的数值为准，页面显示「阈值来源」。", "影响：判定标准争议", "阈值旁标注来源", "运营", 0.5, "E06", "高", "未开始"],
    ["H08", "风险：组员流失", "影响：模块停摆。预案：契约先行，一人一文件；关键脚本写进交接文档。", "影响：进度断档", "新人 1 小时能接手一个模块", "项目组", 0.5, "D02", "中", "未开始"],
    ["H09", "风险：时间不够", "影响：做不完。预案：最小闭环 = 三屏 + 一份预测 + 一条温度曲线 + 一句推荐；其余标「下一阶段」。", "影响：范围收缩", "48 小时内能交一版", "项目组", 0.5, "—", "高", "未开始"],
    ["H10", "风险：现场无网络", "影响：打不开页面。预案：单文件 + 内联数据 + 本地视频/截图；提前放桌面。", "影响：演示失败", "断网能完整演示", "项目组", 0.3, "F08", "高", "已完成"],
    ["H11", "风险：隐私质疑", "影响：项目被否。预案：无明文卡号、不做人脸、温度不与个人关联、演示数据标注。", "影响：答辩失分", "三处声明一致", "项目组", 0.3, "E07", "高", "已完成"],
]


# ================= 组装 =================
wb = Workbook()
wb.remove(wb.active)

# ---- 00_说明 ----
ws = wb.create_sheet("00_说明")
sheet_title(ws, "智慧食堂 · 全量任务分解（新方案）",
            "生成日期：2026-11-24　｜　项目：人大附中智慧食堂综合调度与健康分析系统　｜　负责人：贺嘉懿")

lines = [
    ("方案已变更（重要）", "旧的「摄像头排队检测」和「楼层分流」两个方案已废弃，代码与文档随后重写。新方案：任务1 客流预测（纯软件）、任务2 冷链温控（USB 温度传感器）、任务3 营养分析并与预测联动。"),
    ("这张表是干什么的", "把「网页 / 客流预测 / 营养 / 对接」四条主线，加上冷链硬件、运营调研、项目交付、风险预案四类事，拆成可以今天就开始做的动作。"),
    ("怎么用", "① 先看「01_总览」认领域和工时；② 到分表按「优先级=高」往下做；③ 做完把「状态」改成已完成（有下拉）。"),
    ("状态含义", "未开始 / 进行中 / 已完成 / 阻塞（卡在外部条件，如学校不给数据）。"),
    ("工时口径", "人·小时，按「一个高中生独立完成」估算，不含等待外部回复的时间。"),
    ("网页部分为何不同", "A 表只给「目标 / 自由发挥 / 硬约束 / 验收」，具体形态由网页负责人定；B–H 表是可执行动作。"),
    ("关键路径", "A01 分屏骨架 → B05–B10 预测跑通 → G05–G10 温度链路 → C06–C08 联动推荐 → F07 答辩演练。这条线断了，演示不成立。"),
    ("三条铁律", "1) 不装多余的依赖（会破坏现有环境）；2) 卡号/个人信息/密钥不进仓库；3) 每改一次就重新打包并自测三屏。"),
    ("与旧版的关系", "旧版的 YOLO 训练手册、摄像头部署方案全部作废，移到 archived/；新表里不再出现任何摄像头检测任务。"),
    ("配套设计稿", "「01A_分屏与联动」写清了三种分屏形态、预测等待时间怎么算、推荐怎么生成、答辩怎么演。"),
]
r = 4
for k, v in lines:
    a = ws.cell(row=r, column=1, value=k)
    a.font = Font(name=FONT, size=10, bold=True, color=NAVY)
    a.alignment = Alignment(vertical="top", wrap_text=True)
    a.border = BORDER
    c = ws.cell(row=r, column=2, value=v)
    c.font = BODY_FONT
    c.alignment = Alignment(wrap_text=True, vertical="top")
    c.border = BORDER
    ws.row_dimensions[r].height = 40
    r += 1
ws.column_dimensions["A"].width = 18
ws.column_dimensions["B"].width = 104

# ---- 分表 ----
build_area_sheet(wb, "01_网页制作", "A · 网页制作",
                 "负责：网页组　｜　三屏：客流预测 / 冷链温控 / 营养推荐　｜　★ 重点：A01 分屏、A03 预测可视化、A04 联动推荐",
                 A, cols=A_COLS, widths=A_WIDTHS, prio_idx=9, status_idx=10)

# ---- A0 设计稿（紧跟 A 表）----
d = wb.create_sheet("01A_分屏与联动", 2)
sheet_title(d, "A0 · 分屏投放 / 预测口径 / 联动推荐（设计说明）",
            "给网页组与数据组：怎么分屏、等待时间怎么从预测来、推荐怎么生成、答辩怎么演。都是备选，不是规定。", span=5)
for col, w in {"A": 18, "B": 46, "C": 30, "D": 32, "E": 10}.items():
    d.column_dimensions[col].width = w


def sec(row, text):
    c = d.cell(row=row, column=1, value=text)
    c.font = SEC_FONT
    c.alignment = Alignment(vertical="center")
    for cc in range(1, 6):
        cell = d.cell(row=row, column=cc)
        cell.fill = PatternFill("solid", fgColor=SEC_BG)
        cell.border = BORDER
    d.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
    d.row_dimensions[row].height = 26
    return row + 1


def para(row, text, height=32, mono=False):
    c = d.cell(row=row, column=1, value=text)
    c.font = MONO if mono else BODY_FONT
    c.alignment = Alignment(wrap_text=True, vertical="top")
    if mono:
        for cc in range(1, 6):
            d.cell(row=row, column=cc).fill = PatternFill("solid", fgColor=CODE_BG)
    for cc in range(1, 6):
        d.cell(row=row, column=cc).border = BORDER
    d.merge_cells(start_row=row, start_column=1, end_row=row, end_column=5)
    d.row_dimensions[row].height = height
    return row + 1


def table(row, headers, rows):
    for c, h in enumerate(headers, start=1):
        cell = d.cell(row=row, column=c, value=h)
        cell.font = HEAD_FONT
        cell.fill = PatternFill("solid", fgColor=BLUE)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    d.row_dimensions[row].height = 24
    row += 1
    for data in rows:
        for c, v in enumerate(data, start=1):
            cell = d.cell(row=row, column=c, value=v)
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(wrap_text=True, vertical="top",
                                       horizontal="center" if c == 1 else "left")
        d.row_dimensions[row].height = 40
        row += 1
    return row


row = 4
row = sec(row, "一、三个方向怎么摆到屏幕上")
row = table(row, ["形态", "怎么摆", "适合场景", "代价"],
            [
                ["① 单屏三栏", "1920 宽切三列：预测 / 冷链 / 营养，各自独立滚动", "答辩主用，一屏讲完三个方向", "每栏信息被压缩"],
                ["② 三屏独立", "#/screen/forecast、#/screen/coldchain、#/screen/nutrition，可拖到不同显示器", "多屏/拼接屏，食堂投放", "要有设备或分屏软件"],
                ["③ 一主两副", "左侧大头预测（最有技术含量），右上冷链，右下推荐", "只有一个屏幕时层次最清楚", "副区字会偏小"],
                ["④ 自动轮播", "15 秒切一屏，底部进度条", "走廊电视无人值守", "观众看不到想看的那屏"],
            ])
row = para(row, "建议：答辩用 ①，校内部署用 ②，时间紧只做 ①。③ 是加分项——它把「预测」放在视觉重心，正好对应本项目的技术含量。", 30)
row += 1

row = sec(row, "二、等待时间：从「预测人数」到「预计等几分钟」")
row = para(row, "不再数摄像头，改算：先预测每个窗口未来 6 个 5 分钟桶的到达人数，再用排队论换算成等待分钟。", 30)
row = para(row, "① 到达率：λ = 该窗口未来 5 分钟预测人数 ÷ 5　（人/分钟）", 22, mono=True)
row = para(row, "② 服务率：μ = 60 ÷ t_avg　（t_avg = 平均出餐秒数，按菜品占比加权，见 B13）", 22, mono=True)
row = para(row, "③ 利用率：ρ = λ ÷ μ", 20, mono=True)
row = para(row, "④ 等待：Wq = ρ ÷ (μ × (1 − ρ))　（M/M/1，单位分钟）", 22, mono=True)
row = para(row, "⑤ 兜底：ρ ≥ 0.95 或 Wq > 30 分钟 → 显示「拥堵（>30 分钟）」；ρ ≈ 0 → 显示「基本不用等」。", 24, mono=True)
row = para(row, "课代表版：人来得越快、窗口出餐越慢，等待就越长；分母趋近 0 时会爆炸，所以要截断。", 24)
row += 1

row = sec(row, "三、联动推荐：把「缺什么」和「去哪吃」接起来")
row = para(row, "输入：①营养缺口（维度 + 差额，如 蛋白质 −22g）②每个窗口的候选菜（含该维度含量）③每个窗口的预测等待。", 30)
row = para(row, "规则（按顺序）：缺口维度 → 该维度含量进入候选 → 转换为窗口 → 取预测等待最短 → 并列时取距离近/价格低。", 30)
row = para(row, "输出一句话：「你本周蛋白质还差 22g，建议去 2 号肉食窗口（卤肉饭），预计等 2 分钟。」", 24)
row = para(row, "反例（不要做）：不给理由只推一个窗口；只按等待最短推（会推给卖酸奶的）；数字写死在前端。", 24)
row += 1

row = sec(row, "四、要新增的数据文件（对接组配合）")
row = para(row, 'forecast.json   { generated_at, granularity_min:5, horizon:6, windows:[{id,name,points:[{ts,people,wait_min,level,confidence}]}] }', 26, mono=True)
row = para(row, 'coldchain.json  { devices:[{id,name,type,min,max,online}], series:[{ts,celsius}], alerts:[{ts,device,level,value,text}] }', 26, mono=True)
row = para(row, 'recommend.json  { student, gap:{dim,amount,unit}, target:{window_id,dish}, wait_min, reason:[...] }', 26, mono=True)
row = para(row, "老文件 nutrition.json 保留；overview.json 增加「今日客流 / 冷链状态 / 推荐」三个摘要字段。", 26)
row += 1

row = sec(row, "五、答辩现场怎么演（100 秒）")
row = table(row, ["步骤", "动作", "想让评委看到什么", "要点"],
            [
                ["1", "打开单屏三栏，先给全景 3 秒", "三个方向是一体的，不是三个玩具", "稳"],
                ["2", "点 1 号窗口的未来 30 分钟曲线", "我们不是数人头，是预测下一秒会发生什么", "技术"],
                ["3", "拖「出餐速度」滑杆，等待时间立刻变", "模型对参数敏感、讲得清", "亮点"],
                ["4", "切到冷链屏，拔一下温度探头", "实时、能告警、断线也有提示", "现场感"],
                ["5", "切到营养屏，点推荐卡看理由链", "缺蛋白质 → 肉食窗口 → 不用等，闭环", "闭环"],
            ])
row = para(row, "如果被问「预测准吗？」——回答：目前是 5 分钟粒度的区间预测，误差写在表里；答辩演示的是方法能不能跑通，不是精确预报。", 30)
row += 1

row = sec(row, "六、与旧方案的关系")
row = para(row, "旧方案（摄像头排队检测 + 楼层分流）已废弃：不再需要 YOLO 训练、不再需要摄像头、不再需要楼层聚合。", 26)
row = para(row, "保留的部分：数据契约思路、单文件可离线演示、三屏分栏布局、营养雷达图与推荐卡。", 26)

# ---- 其余分表 ----
build_area_sheet(wb, "02_客流预测", "B · 客流预测（原任务 1）", "负责：预测组　｜　纯软件：刷卡流水 → 5 分钟桶 → 预测未来 30 分钟 → 换算等待分钟", B)
build_area_sheet(wb, "03_营养", "C · 营养分析与推荐（原任务 3）", "负责：数据组　｜　雷达图保留，新增「缺口 → 窗口 → 等待」联动推荐", C)
build_area_sheet(wb, "04_对接", "D · 对接", "负责：对接组　｜　四份 JSON 各归其主，拼起来就能跑", D)
build_area_sheet(wb, "05_运营调研", "E · 运营与调研", "没有真实的「谁在用、卡在哪」，做出来的东西没人用；含数据申请与冷链调研", E)
build_area_sheet(wb, "06_项目交付", "F · 项目与交付", "仓库、文档重写、证据、演练、备份——答辩当天全靠这些", F)
build_area_sheet(wb, "07_冷链温控", "G · 冷链温控（原任务 2）", "负责：硬件组　｜　USB 温度传感器 → Linux 采集 → 云端部署 → 告警", G)
build_area_sheet(wb, "08_风险清单", "H · 风险与预案", "每一条都是「如果这件事发生，我们怎么办」", H)

# ---- 总览 ----
ws = wb.create_sheet("01_总览", 1)
sheet_title(ws, "总览 · 各领域任务量与进度", "数字由下方各分表自动统计；改完状态后回到这里刷新（或重新打开文件）")

head = ["领域", "表名", "任务数", "已完成", "进行中", "未开始", "阻塞", "总工时(h)", "完成率"]
for c, h in enumerate(head, start=1):
    cell = ws.cell(row=4, column=c, value=h)
    cell.font = HEAD_FONT
    cell.fill = PatternFill("solid", fgColor=NAVY)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    cell.border = BORDER
ws.row_dimensions[4].height = 26

areas = [
    ("A · 网页制作", "01_网页制作", "K", "I"),
    ("B · 客流预测", "02_客流预测", "J", "G"),
    ("C · 营养与推荐", "03_营养", "J", "G"),
    ("D · 对接", "04_对接", "J", "G"),
    ("E · 运营调研", "05_运营调研", "J", "G"),
    ("F · 项目交付", "06_项目交付", "J", "G"),
    ("G · 冷链温控", "07_冷链温控", "J", "G"),
    ("H · 风险清单", "08_风险清单", "J", "G"),
]
row = 5
for label, sheet, st, hr in areas:
    ws.cell(row=row, column=1, value=label).font = BODY_FONT
    ws.cell(row=row, column=2, value=sheet).font = BODY_FONT
    ws.cell(row=row, column=3, value=f"=COUNTA('{sheet}'!A5:A200)")
    ws.cell(row=row, column=4, value=f'=COUNTIF(\'{sheet}\'!{st}5:{st}200,"已完成")')
    ws.cell(row=row, column=5, value=f'=COUNTIF(\'{sheet}\'!{st}5:{st}200,"进行中")')
    ws.cell(row=row, column=6, value=f'=COUNTIF(\'{sheet}\'!{st}5:{st}200,"未开始")')
    ws.cell(row=row, column=7, value=f'=COUNTIF(\'{sheet}\'!{st}5:{st}200,"阻塞")')
    ws.cell(row=row, column=8, value=f"=SUM('{sheet}'!{hr}5:{hr}200)")
    ws.cell(row=row, column=9, value=f"=IF(C{row}=0,0,D{row}/C{row})")
    ws.cell(row=row, column=9).number_format = "0%"
    for c in range(1, 10):
        cell = ws.cell(row=row, column=c)
        cell.border = BORDER
        cell.font = BODY_FONT
        cell.alignment = Alignment(horizontal="center" if c > 2 else "left", vertical="center")
    row += 1

ws.cell(row=row, column=1, value="合计").font = Font(name=FONT, size=10, bold=True)
ws.cell(row=row, column=2, value="全部")
for c, col in [(3, "C"), (4, "D"), (5, "E"), (6, "F"), (7, "G"), (8, "H")]:
    ws.cell(row=row, column=c, value=f"=SUM({col}5:{col}{row-1})")
ws.cell(row=row, column=9, value=f"=IF(C{row}=0,0,D{row}/C{row})").number_format = "0%"
for c in range(1, 10):
    cell = ws.cell(row=row, column=c)
    cell.border = BORDER
    cell.fill = PatternFill("solid", fgColor="DCE6F1")
    cell.font = Font(name=FONT, size=10, bold=True)
    cell.alignment = Alignment(horizontal="center" if c > 2 else "left", vertical="center")

for k, v in {"A": 20, "B": 16, "C": 9, "D": 9, "E": 9, "F": 9, "G": 8, "H": 11, "I": 9}.items():
    ws.column_dimensions[k].width = v

mr = row + 3
ws.cell(row=mr, column=1, value="里程碑（按当前任务倒推）").font = Font(name=FONT, size=12, bold=True, color=NAVY)
ws.merge_cells(start_row=mr, start_column=1, end_row=mr, end_column=9)
mile = [
    ("第 1 周", "B01–B05 流水与基线跑通 + A01 三屏骨架", "能出 6 个点的预测"),
    ("第 2 周", "B06–B10 模型与等待换算 + G05–G10 温度链路", "预测进页面、温度能告警"),
    ("第 3 周", "C06–C08 联动推荐 + A04 推荐卡 + D14–D17 契约", "一句人话推荐能跑"),
    ("第 4 周", "E01–E04 试用 + F03 文档重写 + F07 演练", "5 人试用 + 5 分钟讲稿"),
    ("有云主机后", "G12–G13 云端部署与补传", "公网能看温度曲线"),
]
hr = mr + 1
for text, c1, c2 in [("时间", 1, 1), ("完成什么", 2, 5), ("交付物", 6, 9)]:
    cell = ws.cell(row=hr, column=c1, value=text)
    cell.font = HEAD_FONT
    cell.fill = PatternFill("solid", fgColor=BLUE)
    cell.alignment = Alignment(horizontal="center", vertical="center")
    if c2 > c1:
        ws.merge_cells(start_row=hr, start_column=c1, end_row=hr, end_column=c2)
    for c in range(c1, c2 + 1):
        ws.cell(row=hr, column=c).border = BORDER
ws.row_dimensions[hr].height = 24

r2 = hr + 1
for a, b, c3 in mile:
    ws.cell(row=r2, column=1, value=a)
    ws.cell(row=r2, column=2, value=b)
    ws.cell(row=r2, column=6, value=c3)
    ws.merge_cells(start_row=r2, start_column=2, end_row=r2, end_column=5)
    ws.merge_cells(start_row=r2, start_column=6, end_row=r2, end_column=9)
    for c in range(1, 10):
        cell = ws.cell(row=r2, column=c)
        cell.border = BORDER
        cell.font = BODY_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True,
                                   horizontal="center" if c == 1 else "left")
    ws.row_dimensions[r2].height = 34
    r2 += 1

wb.save(OUT)
print("生成：", OUT)

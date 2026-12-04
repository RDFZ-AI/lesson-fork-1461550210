# 人大附中智慧食堂综合管理与健康分析系统

科创项目 · **第一阶段交付：总控大屏（静态网页演示版）**

> 一句话：一个**双击就能打开、不需要装任何环境**的总控大屏，用来在答辩 / 招人时展示
> 「食堂要做什么」，同时把三个分模块的**接入位置和数据契约**全部留好。
>
> 三个分模块的业务代码（排队 CV、楼层汇总、营养分析）**不在本仓库内**，由合作方按
> `web/docs/INTERFACE.md` 分头开发，再以「写 JSON / 注册数据源 / 注册新页面」三种方式接入。

---

## 〇、课堂演示站点（Vite 多页工程）

课堂发布用的是根目录这套 Vite 工程，构建出三个入口：

```bash
pnpm install --frozen-lockfile     # 只需第一次；pnpm 由 corepack 提供
pnpm run build                     # 产物在 dist-web/
```

产物目录 `dist-web/`：

```
dist-web/
├── index.html            首页（两张卡片）
├── dashboard/index.html  总控大屏
├── nutrition/index.html  学生营养
├── data/*.json           随站发布的脱敏样例
└── legacy/               大屏与营养页的原生脚本（由 React 外壳按序加载）
```

- 首页两张卡片分别指向 `./dashboard/index.html` 与 `./nutrition/index.html`，两个子页左上/左下都有「返回首页」。
- `base: './'`，整个 `dist-web/` 扔到任意子目录路径下都能打开（相对路径，不依赖站点根）。
- 图表数据走 `data/*.json`；`file://` 打开时自动回落到内联数据，不会白屏。
- 六窗口预测样例是 `data/forecast_model6.json`（预测模型 `traffic/` 的输出），与首页的 56 窗口大屏样例 `data/forecast.json` **分开存放**。
- 串口采集（`coldchain/`）、SQLite 监控、Python 预测（`traffic/`）作为独立工具保留，不参与前端构建。

本地开发预览：

```bash
pnpm run dev       # 热更新
pnpm run preview   # 预览构建产物
```

---

## 一、从这里开始

> 想看这个项目**讲的是什么、为什么做、怎么招人**？→ 读 [**项目说明 PROJECT_INTRO.md**](PROJECT_INTRO.md)
> （也有 Word 版 `智慧食堂项目介绍.docx` 和网页版 `贺嘉懿的项目介绍.html`）

| 我想… | 打开这个 |
| --- | --- |
| 直接看效果（最推荐） | 双击 `dist/智慧食堂总控大屏.html` |
| 改数据 / 看源码 | 双击 `web/index.html`，改 `web/data/*.json` 后点右上角「刷新」 |
| 看接口怎么接 | [`web/docs/INTERFACE.md`](web/docs/INTERFACE.md) |
| 看详细说明 | [`web/README.md`](web/README.md) |

不需要 Python、Node、数据库或任何服务：**纯 HTML + CSS + JS + JSON**。

想用本地服务跑（可选）：

```bash
cd web && python3 -m http.server 8600   # → http://localhost:8600
```

改了数据 / 改完代码重新打包单文件：

```bash
python3 tools/build_single_file.py      # → dist/智慧食堂总控大屏.html
```

---

## 二、页面一览

| 页面 | 展示什么 | 谁来供数 |
| --- | --- | --- |
| **系统总览** | 4 个核心 KPI、今日分时人流、模块接入状态、楼层承载、实时告警、系统资源 | `data/overview.json` |
| **窗口等待预测** | 按 M/M/1 模型预测 56 个窗口未来 30 分钟等待、拥堵分档、最慢 14 个窗口、明细快照 | `data/forecast.json` ← 数据组 |
| **楼层分流建议** | AI 分流建议、三层座位使用率、人数占比环形图、楼层状态、三层人流堆叠图 | `data/floors.json` ← 硬件组 |
| **营养健康分析** | 学生选择、六维雷达、热量/蛋白质趋势、餐次构成、营养师建议、点餐流水、周报推送 | `data/nutrition.json` ← 数据组 |
| **扩展与接入** | 模块槽位、零代码通用模块示例、三种接入方式、合作规则 | `data/extensions.json` |
| **新分项目 A / B** | 预留的空槽位页（零代码生成，演示「以后可以加新分项目」） | 同上 |

右上角：**主题**（深 / 浅，记住选择）、**刷新**（重新读 JSON）。

> 注：`traffic/` 是独立的 **6 窗口客流预测链路**（当前为合成数据 + demo 参数），输出 `traffic/output/forecast.json` 与 `summary.json`；`web/data/forecast.json` 仍是页面在用的 **56 窗口旧契约**，两者尚未对接，不要互相覆盖。

---

## 三、目录

```
dist/智慧食堂总控大屏.html      单文件成品（交作业 / 发人用这个）
web/                            可维护的多文件版本
├── index.html
├── data/                       ★ 每个板块一个"数据表"（JSON）
│   ├── manifest.json           品牌 / 导航 / 模块状态
│   ├── overview.json  forecast.json  floors.json  nutrition.json  extensions.json
│   └── recommend.json（缺口与推荐）
├── assets/css/app.css
├── assets/js/{data,icons,charts,platform,pages,app}.js
└── docs/INTERFACE.md           ★ 给合作方的字段契约
traffic/                        ★ 6 窗口客流预测链路（v2；合成数据/demo 参数）
├── 1_generate_data.py … 4_generate_forecast.py
├── config/                     窗口服务时长、年级错峰、损失加权
├── output/                     traffic_5min.csv / model.pkl / forecast.json / summary.json
└── README.md                   依赖、运行顺序、验收与旧契约差异
tools/
├── export_web_data.py          从旧演示库导出 JSON + data.js
└── build_single_file.py        打包成 dist 单文件
screenshots/                    各页面截图
archived/streamlit/             第一阶段旧版（Streamlit，需 Python 环境，仅存档）
.venv/                          仅供 archived/streamlit 旧版使用；静态版完全不需要
```

---

## 四、给合作方的三个入口

1. **只交数据**：把结果写成 `web/data/<模块>.json`（字段见 INTERFACE.md）→ 页面自动更新。
2. **实时推送**：`Platform.registerDataSource('queue', fn)`，适合已有后端 / WebSocket / 行空板。
3. **新分项目**：在 `data/extensions.json` 填槽位（零代码），或写 `assets/js/modules/*.js`
   调 `Platform.registerPage({id,label,icon,render})` 注册新导航页 —— 各写各的文件，互不冲突。

---

## 五、数据说明

- 页面上的数字都是**演示数据**（仿真种子，日期 2026-11-17），不是真实食堂数据。
- 营养页的 12 名学生、点餐记录均为**虚构**，不涉及任何真实学生信息。
- 「生成并推送家长微信」只做前端模拟，**不会真的发送**、不上传任何数据。
- 换数据：直接改 `web/data/*.json`；或改 `tools/export_web_data.py` 后重跑。

---

## 六、已知边界

- 演示数据全部是本地 JSON，不需要任何后端服务；换成真实数据源时只需替换同名 JSON。
- 微信推送、权限登录需要后端，当前仅保留按钮与结果位。
- 移动端可用但未精修，演示以大屏（1920×1080）为主。

---

版本 v1.0.0 · 2026-11-17 · 第一阶段交付


223433333

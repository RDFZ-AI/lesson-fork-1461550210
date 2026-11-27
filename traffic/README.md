# 任务一：客流预测（校园一卡通 → 排队等待）

这套脚本把「模拟刷卡流水 → 5 分钟聚合 → 基线/Hurdle-Ridge → M/M/1 排队换算 → 标准 JSON」
串成一条可复现的链路。

本次增量改造新增了两类权重：

1. **窗口级出餐时长**：每个窗口有自己的 `avg_service_seconds`，只影响「人数 → 等待」；
2. **年级错峰午餐**：午餐从单个 12:00 高斯峰改成 11:40 / 12:05 / 12:30 三个年级组脉冲的混合，
   只影响「每个 5 分钟桶来多少人」。

另外按用户确认实现了可选的**损失加权**（训练样本权重）和**汇总加权等待**（单独的 `summary.json`）。
两部分不会互相乘：服务时长绝不进入人数预测，年级权重也绝不进入排队公式。

> **数据是合成数据**，卡号是 SHA-256 截断后的假名，不含真实学生信息。
> 当前模型指标只对这份合成数据成立，不能对外宣称「真实食堂预测误差 0.13 人」。
> 生产环境请把脚本 1 里的演示盐值换成环境变量/密钥，不要把密钥提交到仓库。

> 2026-11-27 的接收审查、复跑结果与下一步清单见
> [`REVIEW_AND_NEXT_STEPS.md`](REVIEW_AND_NEXT_STEPS.md)。

---

## 1. 四个脚本分别做什么

| 脚本 | 作用 | 主要输出 |
|---|---|---|
| `1_generate_data.py` | 生成 ≥60 天刷卡流水；午餐按三个年级组脉冲叠加；清洗重复刷卡/退费；按窗口×5 分钟聚合 | `traffic_raw.csv`、`traffic_5min.csv`、`data_quality.json` |
| `2_train_model.py` | 构造日历/滞后/滚动/4 周均值特征；训练基线 + 纯 Ridge + 加权/无权 Hurdle-Ridge；前 50 天训练、后 10 天验证；消融 | `model.pkl`、`model_unweighted.pkl`、`metrics.json`、`feature_importance.csv`、`val_predictions.csv` |
| `3_calc_wait.py` | 用 M/M/1 把「5 分钟人数」换算成「等待分钟」，含 30 分钟封顶；支持按窗口传不同服务秒数 | 终端公式明细；可被脚本 4 调用 |
| `4_generate_forecast.py` | 递归预测未来 6 个 5 分钟桶 × 6 个窗口；按窗口取服务时长；调用脚本 3；严格 schema 输出 | `forecast.json`、`forecast_debug.csv`、`summary.json` |

辅助文件：

| 文件 | 作用 |
|---|---|
| `config/windows.json` | 6 个窗口的类别、`avg_service_seconds`、`servers`、`grade_affinity` |
| `config/grades.json` | 午餐时段/总需求、3 个年级组的 `release_time/weight/delay_*`、周末、损失加权 |
| `config/README.md` | 配置字段、demo 表、校验规则、待确认假设 |
| `config_loader.py` | 纯标准库加载/校验/配置哈希/`release_phase`/延迟桶概率；`--self-test` |

---

## 2. 依赖与环境

流水线只依赖 **pandas + numpy**，不需要 scikit-learn / LightGBM；`config_loader.py` 只用标准库。
读需求 xlsx 可以另用 openpyxl，但它不是流水线运行时依赖。

```bash
cd /Users/hefan/Desktop/食堂
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r traffic/requirements.txt
```

Windows PowerShell 如果不想激活，也可以直接用：

```powershell
.\.venv\Scripts\python.exe traffic\1_generate_data.py --days 60 --end-date 2026-11-27 --seed 20261127
```

> Windows GBK 控制台打印 emoji 可能报 `UnicodeEncodeError`，运行时加 `$env:PYTHONUTF8=1`
> （或在支持 UTF-8 的终端里跑）。这不影响输出文件。

---

## 3. 配置：窗口 + 年级错峰

### 3.1 窗口服务时长（当前 demo）

| id | name | category | avg_service_seconds | servers | capacity/5min (ρ=1) |
|---:|---|---|---:|---:|---:|
| 1 | 1号窗口 | fast | 50 | 1 | 6.00 |
| 2 | 2号窗口 | noodle | 110 | 1 | 2.73 |
| 3 | 3号窗口 | set_meal | 80 | 1 | 3.75 |
| 4 | 4号窗口 | fast | 45 | 1 | 6.67 |
| 5 | 5号窗口 | snack | 40 | 1 | 7.50 |
| 6 | 6号窗口 | noodle | 100 | 1 | 3.00 |

- 2/6 号是 demo 的慢窗口，1/4/5 是快窗口；同一 `people` 下慢窗口 `wait_min` 一定 ≥ 快窗口。
- `servers=1` 表示当前按单窗口单服务台 M/M/1；如果实际是多服务台，必须改 M/M/c。
- 服务秒数是 **demo 占位值**，不是实测值；换真实值时只改 `config/windows.json`。

### 3.2 年级错峰（权重/时间已确认，延迟仍是 demo）

| 时段 | 年级组 | 权重 | delay_mean | delay_sigma |
|---|---|---:|---:|---:|
| 11:40 | 初一、初二 | 0.30 | 4 | 7 |
| 12:05 | 初三、高三 | 0.34 | 5 | 7 |
| 12:30 | 高一、高二 | 0.36 | 6 | 7 |

- 11:40/12:05/12:30 是**学生放学时刻**，到窗口还要加步行/排队延迟；delay 是 demo，不是实测。
- 午餐结束时间已确认延长到 **13:10**，`overflow_policy=extend`；1/2/4 的午餐边界已同步。
- 周末已确认**不供餐**（早/中/晚全关）；错峰只在周一到周五执行。
- 每个 5 分钟桶、每个窗口的期望人数：
  `午餐总需求 × Σ_g(组权重 × 该组对该窗口的亲和度 × 延迟分布在该桶的概率) × 日因子 × 窗口抖动`，
  再按 Poisson 抽样。三个组的泊松过程独立，叠加后仍服从 Poisson(Σλ)，所以代码里先求和再抽样。

### 3.3 配置哈希

`config_loader.py` 会算两个哈希：

- `model_config_hash`：窗口类别、午餐时段、release/weight/delay/亲和度、总需求、周末、损失加权；
- `service_config_hash`：`avg_service_seconds/servers`。

脚本 2 把 `model_config_hash` 写进 `model.pkl`，脚本 4 校验它；
**改服务时长只需重跑 4，改年级权重/放饭时间/窗口类别必须重训**。

---

## 4. 运行顺序（推荐直接复制）

```bash
cd /Users/hefan/Desktop/食堂

# ① 先校验配置（权重和=1、亲和度和=1、release_phase 口径、延迟归一）
.venv/bin/python traffic/config_loader.py --self-test

# ② 造数 + 清洗 + 5 分钟聚合（默认 60 天，末一天 2026-11-27）
.venv/bin/python traffic/1_generate_data.py \
  --days 60 --end-date 2026-11-27 --seed 20261127

# ③ 训练基线 + 加权/无权 Hurdle-Ridge，输出 model.pkl / metrics.json
.venv/bin/python traffic/2_train_model.py

# ④ 先自检排队公式（不读写数据，几秒钟）
.venv/bin/python traffic/3_calc_wait.py --self-test

# ⑤ 生成未来 30 分钟预测 + 汇总加权等待
#    不传 --at 时用“当前时间向上取整到 5 分钟”；演示建议固定一个时间，便于复现
.venv/bin/python traffic/4_generate_forecast.py --at "2026-11-27 12:00"
```

Windows 用 `.venv\Scripts\python.exe` 替换 `.venv/bin/python`。

---

## 5. 输出文件

| 文件 | 说明 |
|---|---|
| `traffic/output/traffic_raw.csv` | 原始流水：`ts, card_hash, window_id, amount`，含少量重复刷卡/退费 |
| `traffic/output/traffic_5min.csv` | 清洗后按「窗口 × 5 分钟」聚合：`window_id, ts, people, unique_cards, amount_sum` |
| `traffic/output/data_quality.json` | 原始/有效条数、重复/退费、日期范围、午餐 5 分钟曲线、局部峰 |
| `traffic/output/model.pkl` | 最终加权 Hurdle-Ridge（纯 numpy，不依赖 sklearn） |
| `traffic/output/model_unweighted.pkl` | 无权 Hurdle 对照模型 |
| `traffic/output/metrics.json` | 基线/纯 Ridge/加权/无权 Hurdle 的普通与加权指标、分窗口/餐次/release_phase、消融 |
| `traffic/output/feature_importance.csv` | 最终模型两阶段标准化系数 |
| `traffic/output/val_predictions.csv` | 后 10 天验证集逐条预测，含 `sample_weight/release_phase` |
| `traffic/output/forecast.json` | **给前端的正式 JSON**（严格 schema，无调试字段） |
| `traffic/output/forecast_debug.csv` | 调试明细：`service_sec/rho/capacity_per_5min/release_phase/...` |
| `traffic/output/summary.json` | 按到达人数加权的全校平均等待（单独文件，不改 forecast 契约） |

---

## 6. forecast.json 的字段口径

```json
{
  "generated_at": "2026-11-27 12:00:00",
  "granularity_min": 5,
  "horizon": 6,
  "windows": [
    {
      "id": "1",
      "name": "1号窗口",
      "points": [
        {
          "ts": "12:05",
          "people": 2,
          "wait_min": 2.2,
          "level": "normal",
          "confidence": 0.9
        }
      ]
    }
  ]
}
```

- `generated_at`：预测起点 `origin`（不是脚本运行完成的时刻）。
- `granularity_min`：固定 5；`horizon`：固定 6，即未来 30 分钟。
- `windows`：固定 6 个窗口，`id` 是字符串 `"1"`~`"6"`；`points`：每个窗口固定 6 个点。
- `ts`：**桶结束时刻**。12:00 生成 → `12:05, 12:10, ..., 12:30`；
  `people` 是这 5 分钟内的到达人数，不是瞬时人数。
  所以 12:05 这个点代表 **12:00–12:05** 的桶；12:05 放学的第二批会体现在 12:10 这个点。
- `wait_min`：M/M/1 的排队等待时间（不含服务时间），用**该窗口自己的** `service_sec` 算，保留 1 位小数；
  触发兜底时为 `30.0`。
- `level`：`normal`（<10 分钟）、`busy`（10~20 分钟）、`congested`（≥20 分钟或封顶）。
- `confidence`：**启发式**置信度，随预测步长从 0.90 递减到 0.80 左右；
  不是统计校准后的概率，只用于前端弱化远端点。

正式 JSON 里**只有**上面这些键；`service_sec/rho/release_phase` 等全部放在
`forecast_debug.csv`，避免前端契约被调试字段污染。

### 6.1 summary.json（新增，单独文件）

```json
{
  "generated_at": "2026-11-27 12:00:00",
  "granularity_min": 5,
  "horizon": 6,
  "method": "people_weighted_mean_wait",
  "points": [
    {
      "ts": "12:10",
      "people_total": 20,
      "weighted_wait_min": 11.7,
      "max_wait_min": 30.0,
      "congested_windows": 2
    }
  ],
  "overall": {
    "people_total": 52,
    "weighted_wait_min": 8.7,
    "max_wait_min": 30.0
  }
}
```

- `weighted_wait_min(t) = Σ_w people_w(t) × wait_w(t) / Σ_w people_w(t)`；
  只新增汇总口径，不改每个窗口的 `wait`。
- `people_total` 是**到达人次**（同一个人跨桶可能重复计数），不是去重人数；
  `overall.people_total` 是 6 个桶的到达人次合计。
- 单独写文件是为了保持 `forecast.json` 的严格 5 字段契约；前端可选读 summary。

---

## 7. 模型结果（本机实测，合成数据）

数据：2026-09-29 ~ 2026-11-27，60 天；工作日供餐，周末停供；
原始 17,090 条，剔除重复 67、退费 42，有效 16,981 条；5 分钟网格 103,680 行。
划分：前 50 天训练（09-29 ~ 11-17），后 10 天验证（11-18 ~ 11-27）。

| 模型 | 普通 MAE | 加权 MAE | RMSE | R² | 相对基线（普通） |
|---|---:|---:|---:|---:|---:|
| 基线：同窗口/同星期/同时段 4 周均值 | 0.1389 | 0.1805 | 0.5191 | 0.5776 | — |
| 纯 Ridge（无权对照） | 0.1578 | 0.1993 | 0.4969 | 0.6130 | -13.6% |
| Hurdle-Ridge（无权） | 0.1270 | 0.1649 | 0.4685 | 0.6559 | +8.57% |
| **Hurdle-Ridge（加权，最终）** | **0.1270** | **0.1649** | **0.4685** | **0.6559** | **+8.57%** |

- 最终模型 378 维；正样本占比 7.46%；
  `alpha_logistic=3`、`alpha_positive=10`、`alpha_ridge=0.3`（加权/无权选参相同）。
- 最终 `model.pkl` 是加权模型；`model_unweighted.pkl` 是无权对照。
- 加权/无权的验证 MAE 目前只差 0.0000：demo 权重只覆盖 4.5% 的样本（1.5×864 行、2×3,888 行），
  Ridge 解几乎不变。实现和指标都保留；不要为了「看起来有差异」去调大权重。

### 7.1 分窗口 MAE（普通 / 加权）

| 窗口 | 模型 | 基线 | 改善 |
|---|---:|---:|---:|
| 1号 | 0.139 / 0.181 | 0.148 / 0.192 | +6.1% |
| 2号 | 0.125 / 0.156 | 0.133 / 0.164 | +6.0% |
| 3号 | 0.116 / 0.151 | 0.132 / 0.172 | +12.1% |
| 4号 | 0.138 / 0.179 | 0.150 / 0.194 | +8.0% |
| 5号 | 0.109 / 0.146 | 0.118 / 0.160 | +7.6% |
| 6号 | 0.136 / 0.178 | 0.152 / 0.201 | +10.5% |

### 7.2 分 release_phase MAE（普通 / 加权）

| release_phase | 模型 | 基线 | 说明 |
|---|---:|---:|---|
| none | 0.084 / 0.084 | 0.092 / 0.091 | 早餐/晚餐/其他/周末 |
| 11:40 | 1.022 / 1.022 | 1.116 / 1.116 | 初一+初二脉冲 |
| 12:05 | 1.152 / 1.152 | 1.256 / 1.256 | 初三+高三脉冲，最难 |
| 12:30 | 0.758 / 0.758 | 0.844 / 0.844 | 高一+高二脉冲 |

脉冲边界的误差明显高于平峰：5 分钟桶内的 Poisson 噪声 + 从 0 跳到 20 人的陡坡，
单点期望很难完全贴合。这是这份数据/这个粒度的限制，不是靠调低预测能解决的。

### 7.3 新增特征消融

新增 `release_phase`、`minutes_since_release`、`window_category` 后做了消融（固定加权 Hurdle alpha）：

| 特征组 | 维数 | 普通 MAE | 加权 MAE |
|---|---:|---:|---:|
| base（旧 378 维） | 378 | 0.1270 | 0.1649 |
| +release | 383 | 0.1270 | 0.1649 |
| +category | 382 | 0.1270 | 0.1649 |
| all | 387 | 0.1270 | 0.1649 |

四个变体 MAE 完全一致，原因是：

- `release_phase` 是 `slot` 的粗化，`window_category` 是 `window_id` 的粗化；
- `minutes_since_release` 是 `slot` 的确定性函数；
- 现有 `slot`（288 维 one-hot）和 `window_id` 已经张成这些信息，新增列完全共线，
  Ridge/Hurdle 只能把系数在共线列之间重新分配，预测函数不变。

因此**最终模型不纳入这三个特征**（避免 387 维冗余和误导性的特征重要性）；
`release_phase` 仍用于生成、分时段评估和 `forecast_debug.csv`。
如果以后去掉 `slot` 或换更粗的时间基，可以再评估它们是否能替代 `slot`。

---

## 8. 排队公式与窗口容量

`3_calc_wait.py` 实现（公式未改）：

```text
λ = people_count / 5                 # 人/分钟
μ = 60 / avg_service_seconds         # 人/分钟
ρ = λ / μ
Wq = ρ / (μ × (1 - ρ))               # 分钟
```

兜底：`ρ >= 0.95` 或 `Wq > 30` → 返回 `30.0`，`level="congested"`，`capped=True`。

**关键容量事实**：一个窗口 5 分钟的理论容量 = `300 / avg_service_seconds` 人（ρ=1）。

| 窗口 | demo 服务秒数 | 容量/5min | 3 人时的 Wq |
|---|---:|---:|---:|
| 1号 fast | 50 | 6.00 | 0.83 |
| 2号 noodle | 110 | 2.73 | 30.00（封顶） |
| 3号 set_meal | 80 | 3.75 | 5.33 |
| 4号 fast | 45 | 6.67 | 0.61 |
| 5号 snack | 40 | 7.50 | 0.44 |
| 6号 noodle | 100 | 3.00 | 30.00（封顶） |

所以「相同 3 人」在 5 号窗口只等 0.44 分钟，在 2 号窗口直接封顶 30 分钟；
这不是 bug，是服务时长差异。服务时长只改「人数 → 等待」，不会改模型预测的 `people`。

---

## 9. 验证方法

### 9.1 先验证配置

```bash
.venv/bin/python traffic/config_loader.py --self-test
```

应看到：午餐 11:20–13:10、三组权重 0.30/0.34/0.36、权重和=1、亲和度和=1、
release_phase 口径、延迟分布归一、周末三餐关闭。

### 9.2 验证三个午餐峰

```bash
.venv/bin/python - <<'PY'
import pandas as pd
df = pd.read_csv("traffic/output/traffic_5min.csv", parse_dates=["ts"])
m = df.ts.dt.hour * 60 + df.ts.dt.minute
lunch = df[(m >= 11*60+20) & (m < 13*60+10) & (df.ts.dt.dayofweek < 5)].copy()
lunch["date"] = lunch.ts.dt.normalize()
lunch["tod"] = lunch.ts.dt.strftime("%H:%M")
curve = lunch.groupby(["date", "tod"]).people.sum().groupby("tod").mean()
print(curve.round(2).to_string())
PY
```

本机结果（6 窗口合计、工作日平均）：

| 时段 | 人数/5min | 说明 |
|---|---:|---|
| 11:40 | 20.36 | 初一+初二峰 |
| 12:05 | 21.84 | 初三+高三峰 |
| 12:35 | 21.20 | 高一+高二峰（release 12:30 + 延迟） |

脉冲面积（按 11:40–12:00、12:05–12:25、12:30–12:55 积分）：
55.82 / 61.09 / 65.80，占比 **30.55% / 33.44% / 36.01%**，
与权重 **0.30 / 0.34 / 0.36** 对齐（误差 <0.6 个百分点）。

另外检查：

- `data_quality.json` 的 `people_sum` 必须等于 `clean_rows`（脚本内已有断言）；
- 午餐日总量（全期 134.0 人/天）> 晚餐（88.3）> 早餐（60.7）；
- `data_quality.json` 的 `lunch_local_peaks` 应包含 11:40 / 12:05 / 12:35 三个局部峰。

### 9.3 验证慢窗口等待更长

```bash
.venv/bin/python traffic/3_calc_wait.py --people 3 --service-sec 40
.venv/bin/python traffic/3_calc_wait.py --people 3 --service-sec 110
```

应看到 40 秒 → 0.44 分钟 / normal；110 秒 → 30.0 分钟 / congested（ρ=1.1 封顶）。

`--self-test` 还会检查：

- 同一 `people` 下，40→150 秒的 Wq 单调不减；
- `capacity_per_5min`：90→3.333、40→7.5、110→2.727；
- ρ≥0.95 或 Wq>30 仍然封顶 30。

### 9.4 验证 forecast.json

```bash
.venv/bin/python - <<'PY'
import json, importlib.util
spec = importlib.util.spec_from_file_location("w", "traffic/3_calc_wait.py")
wm = importlib.util.module_from_spec(spec); spec.loader.exec_module(wm)
data = json.load(open("traffic/output/forecast.json", encoding="utf-8"))
services = {"1": 50, "2": 110, "3": 80, "4": 45, "5": 40, "6": 100}  # 从 config/windows.json 取
for w in data["windows"]:
    for p in w["points"]:
        r = wm.calculate_wait(p["people"], services[w["id"]])
        assert abs(r.wait_min - p["wait_min"]) <= 0.06, (w["id"], p)
        assert r.level == p["level"], (w["id"], p, r)
print("36 个点全部与「该窗口 service_sec」一致 ✅")
PY
```

脚本 4 内置自检还会检查：

- 6 窗口 × 6 桶、`ts` 严格递增、`people` 非负整数、`level` 匹配；
- 同窗口内 people↑ 时 wait 不↓；
- 同一时刻、相同 people 下，慢窗口 wait ≥ 快窗口；
- `summary.json` 的 `people_total/weighted_wait_min/max_wait_min` 可复算。

### 9.5 关键回归：服务时长不进入 people

只改服务配置、不改模型/数据，重跑 4，36 个点的 `people` 必须完全不变：

```bash
# 默认窗口服务
.venv/bin/python traffic/4_generate_forecast.py --at "2026-11-27 12:00" \
  --out traffic/output/_a/forecast.json
# 全部覆盖成 90 秒
.venv/bin/python traffic/4_generate_forecast.py --at "2026-11-27 12:00" \
  --service-sec 90 --out traffic/output/_b/forecast.json
# 对比 people
.venv/bin/python - <<'PY'
import json
a = json.load(open("traffic/output/_a/forecast.json", encoding="utf-8"))
b = json.load(open("traffic/output/_b/forecast.json", encoding="utf-8"))
pa = [[p["people"] for p in w["points"]] for w in a["windows"]]
pb = [[p["people"] for p in w["points"]] for w in b["windows"]]
print("people identical:", pa == pb)
PY
```

本机已验证 `people identical: True`，同时 wait 从 1.1 分钟变成 30 分钟（4 号窗口）。

### 9.6 单时刻回放（11-27 12:00）

拿 `traffic_5min.csv` 里同一时刻的真实值回放 36 个点：

- 预测总到达 52 人，实际 51 人；
- 36 点 MAE = 0.8611；
- 尖峰窗口仍有个别 1~5 人的分配误差（例如 6 号 12:10 预测 4、实际 9；
  4 号 12:15 预测 4、实际 1）。

这不是「未来预测」的准确率，而是历史回放；点预测是期望值，遇到泊松尾部尖峰会偏低/偏高，
要「最坏情况」应另做高分位数预测。

### 9.7 旧前端契约

`web/data/forecast.json` 是旧的 56 窗口契约，**没有覆盖**。
本机校验哈希：

```text
2D0C776F17A73CDA84233981A289AE948E3D23DBBBF4F6DA097EB698F8CA8B6D
```

---

## 10. 假设与限制（必须读）

1. **所有数据是合成的**，指标不能当真实食堂误差；真实上线前要用真实脱敏流水重训。
2. 服务秒数（50/110/80/45/40/100）、延迟分布（mean 4/5/6、sigma 7）、窗口亲和度、
   午餐总需求 185.4 **都是 demo/placeholder**，不是实测值。
3. 三组权重 0.30/0.34/0.36、三个放饭时间、午餐延长到 13:10、周末停供是用户确认的口径。
4. 当前只支持**单窗口单服务台 M/M/1**；如果实际一个窗口多个服务员，要改 M/M/c。
5. 11:20–11:40 没有到达，因为第一批 11:40 才放学；如果要模拟教职工/提前下课，
   需要另加 early-arrival 分量，当前没有。
6. 周末三餐全停；节假日/考试周暂未建模，按普通工作日处理。
7. 损失加权是 demo 超参数（2.0/1.5/1.0），当前对 MAE 几乎无影响；不是「加权一定更好」的证据。
8. `release_phase/minutes_since_release/window_category` 经消融无改善，最终模型不纳入；
   它们只用于生成、评估和 debug。
9. `confidence` 是启发式，不是统计校准概率；需要区间时应另做分位数回归。
10. 不为了 MAE 好看做零截断/调低预测：需求低估会让排队时间偏乐观。

---

## 11. 常见问题

**Q1：`ModuleNotFoundError: No module named 'pandas'`**
用项目 venv：`.venv/bin/python traffic/...`（Windows `.venv\Scripts\python.exe`），
或先 `pip install -r traffic/requirements.txt`。

**Q2：`--at` 报「超出历史数据范围」**
数据默认到 2026-11-27 23:55；把 `--at` 改到这一天之内，或重新跑脚本 1。

**Q3：`配置的 model_config_hash 与 model.pkl 不一致`**
说明改了年级权重/放饭时间/窗口类别/周末/损失加权但没重训；先跑 `2_train_model.py`。
只改服务时长不会触发这个错误（服务哈希单独算）。

**Q4：`特征顺序与 model.pkl 不一致`**
用当前 `2_train_model.py` 重新训练；脚本 4 会按模型里保存的
`categorical_specs/numeric_features` 拼特征，并逐名比对。

**Q5：为什么 12:00 生成的 12:05 点是 0 人？**
`ts` 是**桶结束时刻**：12:05 点代表 12:00–12:05 的桶，而 12:05 才放学，
所以这一桶为 0；12:05 放学的第二批体现在 12:10 点。这不是漏预测。

**Q6：为什么 2/6 号窗口 3 人就 30 分钟？**
demo 服务时长 110/100 秒 → 5 分钟容量 2.73/3.00 人；3 人时 ρ≥1，必然封顶。
真实服务时长如果更短，改 `config/windows.json`，不要改公式。

**Q7：为什么特征数是 378，不是 387？**
新增的三个特征与 `slot/window_id` 完全共线，消融 MAE 无改善，最终模型不硬塞；
详见 §7.3 和 `metrics.json` 的 `feature_selection`。

**Q8：CSV 用 Excel 打开中文乱码？**
输出用 UTF-8-SIG，Excel 可直接打开；如果仍乱码，用「数据 → 从文本/CSV」选 UTF-8。

---

## 12. 与旧 `web/data/forecast.json` 的契约差异

旧文件是 **56 窗口**（id 如 `1F-L-01`，level 为「通畅/一般/拥堵/极拥堵」，
字段含 `floor/meal/service_sec/rho`）。新链路是 **6 窗口**、
id `"1"`~`"6"`、level `normal/busy/congested`，默认写 `traffic/output/forecast.json`，
**不覆盖旧文件**。

对接方式二选一：

1. 新页面/新接口直接读 `traffic/output/forecast.json` + 可选的 `summary.json`；
2. 复用旧页面时加 adapter，把 6 个窗口映射成旧结构（需要补 floor/meal 等字段），
   确认三屏自测通过后再替换 `web/data/forecast.json`。

---

## 13. 文件清单

```text
traffic/
├── 1_generate_data.py
├── 2_train_model.py
├── 3_calc_wait.py
├── 4_generate_forecast.py
├── config_loader.py
├── README.md
├── requirements.txt
├── config/
│   ├── windows.json
│   ├── grades.json
│   └── README.md
└── output/
    ├── traffic_raw.csv
    ├── traffic_5min.csv
    ├── data_quality.json
    ├── model.pkl
    ├── model_unweighted.pkl
    ├── metrics.json
    ├── feature_importance.csv
    ├── val_predictions.csv
    ├── forecast.json
    ├── forecast_debug.csv
    └── summary.json
```

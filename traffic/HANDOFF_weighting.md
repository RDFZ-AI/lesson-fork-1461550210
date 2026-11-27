# 交接说明：窗口出餐时长 + 年级错峰加权

> **历史任务书（v1，改造前）**：这份说明是 2026-11-27 交给另一台 DSH 的增量改造任务书。
> 改造已经完成并整合，当前代码、指标、验收结果见 `traffic/README.md` 与
> `traffic/REVIEW_AND_NEXT_STEPS.md`。下文的“现状/待改造”是历史状态，
> 其中的 0.1525 等是改造前指标，不是当前模型指标；不要再按本文从零改造一遍。

> 给另一台电脑上的 DSH：先读这份说明和现有代码，再动手。
> 这是一次**增量改造**，不要重写整条链路，也不要覆盖旧的前端契约。

---

## 0. 一句话任务

现有「造数 → 5 分钟聚合 → 基线/Hurdle-Ridge → M/M/1 → forecast.json」链路已经跑通。
现在要在两个地方加入权重：

1. **窗口级出餐时长**：面条类窗口比快速窗口慢，同样人数等待更久；
2. **年级错峰到达**：午餐 11:40 初一/初二、12:05 初三/高三、12:30 高一/高二，
   三个时段的需求要按年级人数/到达延迟加权。

**注意：这两件事影响的是不同环节。**
出餐时长影响「人数 → 等待分钟」，不直接改变到达人数；
年级错峰影响「每个 5 分钟桶的到达人数」。
不要把服务时长乘到需求人数上，否则会重复计算。

---

## 1. 项目现状（接手前必须知道）

- 项目根目录：`/Users/hefan/Desktop/食堂`（换电脑后按实际路径调整）。
- 依赖：只有 `pandas`、`numpy`，见 `traffic/requirements.txt`。
- 数据：**目前全是合成数据**，不是真实刷卡流水。
  - `traffic/1_generate_data.py` 生成 60 天、6 窗口、早/中/晚三高峰；
  - 中午目前是**单个 12:00 左右的高斯峰**，没有年级错峰；
  - 卡号是假学生 ID 的 SHA-256 截断，不含真实信息。
- 已完成并跑通：
  - `1_generate_data.py`：`traffic_raw.csv`、`traffic_5min.csv`（103,680 行）、`data_quality.json`；
  - `2_train_model.py`：4 周均值基线 + 纯 Ridge 对照 + Hurdle-Ridge；
    - 基线 MAE 0.1653，Hurdle MAE 0.1525（+7.76%），RMSE 0.4827，R² 0.5838；
    - 378 维特征，前 50 天训练、后 10 天验证；`model.pkl` 已保存；
  - `3_calc_wait.py`：M/M/1，默认 90 秒/人，ρ≥0.95 或 Wq>30 封顶 30；
  - `4_generate_forecast.py`：6 窗口×6 桶，严格 schema 输出 `traffic/output/forecast.json`。
- 现有前端契约：`web/data/forecast.json` 是 **56 窗口旧结构**
  （id 如 `1F-L-01`，level 为通畅/一般/拥堵/极拥堵）。
  新链路默认写 `traffic/output/forecast.json`，**没有覆盖旧文件**。
  改 schema 或覆盖旧文件前，必须先和用户确认。

### 先读这些文件

1. `traffic/README.md`：依赖、运行顺序、schema、验证方法、90 秒容量说明；
2. `traffic/1_generate_data.py`：重点看 `MEALS`、`WINDOW_SHARES`、日因子、Poisson 抽样；
3. `traffic/2_train_model.py`：重点看 `NUMERIC_FEATURES`、`CATEGORICAL_SPECS`、
   `add_lags`、`add_baseline_4w`、`build_matrix`、训练/验证切分；
4. `traffic/3_calc_wait.py`：重点看 `calculate_wait` 和封顶逻辑；
5. `traffic/4_generate_forecast.py`：重点看逐窗口递归、`lag_288/lag_2016` 的时间戳取法、
   特征顺序校验、严格 JSON 输出；
6. `traffic/output/metrics.json`、`forecast.json`、`traffic_5min.csv`：当前结果和数据形态；
7. `web/data/forecast.json`：旧 56 窗口契约，只读，不要改。

---

## 2. 新需求的准确表述

### 2.1 窗口级出餐时长

- 每个窗口有自己的 `avg_service_seconds`，例如面条窗口 150 秒/人、快速窗口 60 秒/人。
- 当前 `calculate_wait(people_count, avg_service_seconds=90)` 已经支持传入服务时长，
  缺的是“按窗口取不同值”的配置和调用。
- 改造点：
  - 新增窗口配置（建议 `traffic/config/windows.json` 或脚本内常量）：
    `id, name, category, avg_service_seconds, grade_affinity`；
  - `4_generate_forecast.py` 遍历窗口时，用该窗口的 `avg_service_seconds` 调 `calculate_wait`；
  - `forecast_debug.csv` 增加 `service_sec/rho/capacity_per_5min`，方便复核；
  - 增加测试：相同 `people`，慢窗口的 `wait_min` 必须 ≥ 快窗口；封顶仍是 30。
- **不要**把 `service_sec` 直接加进需求模型的特征。它不决定有多少人来；
  如果慢窗口确实“劝退”了一部分学生，那属于窗口偏好，应放在 `grade_affinity` / 窗口份额里，
  不要和排队公式混在一起。

### 2.2 年级错峰到达

已知三个放/出餐时段：

| 时段 | 年级 |
|---|---|
| 11:40 | 初一、初二 |
| 12:05 | 初三、高三 |
| 12:30 | 高一、高二 |

需要把现在中午的**单峰**改成**三个脉冲的混合**：

- 每个年级（或每个年级组）有：
  - `release_time`（11:40 / 12:05 / 12:30）；
  - `weight`（该年级/组占午餐总需求的比例，按真实人数或用户给定权重）；
  - `delay_mean`、`delay_sigma`（从放学到窗口的步行/排队延迟分布）；
  - `window_affinity`（该年级更偏好的窗口，比如面窗口在某个年级更受欢迎）。
- 每个 5 分钟桶的期望到达人数 =
  `午餐总需求 × 年级权重 × 窗口偏好 × 延迟分布在该桶的概率 × 日因子`，
  再按 Poisson 抽样；三个年级组叠加。
- 保留早餐/晚餐现有形状；确保午餐总量仍明显高于早/晚。
- 如果 12:30 组 + 延迟会超过现有午餐结束时间 12:50，需要：
  - 把午餐窗口延长到 13:10 左右，或
  - 明确截断策略（截断会低估需求，必须在 README 写明）。
  先问用户，不要自己悄悄截断。

### 2.3 “加权”到底指什么？先确认

用户说“这个时间段也要加权”，可能指三种不同东西，动手前必须确认：

1. **需求加权**（推荐，必做）：年级/时段的到达人数权重；
2. **损失加权**（可选）：训练时给午高峰/错峰时段更高样本权重，
   评估时同时报告普通 MAE 和加权 MAE；
3. **汇总加权**（可选）：给前端一个“按到达人数加权的全校平均等待”，
   这不是改每个窗口的 wait，而是新增汇总指标，涉及 schema 变更。

默认只做 1 + 窗口服务时长；2、3 如果用户没明确要求，不要擅自加。

---

## 3. 建议的改造顺序

1. **先做配置，不写死业务参数**：窗口服务时长、年级权重、延迟分布、窗口亲和度全部配置化；
   所有示例值标注 `demo/placeholder`，等用户给真实值再替换。
2. **改造 `1_generate_data.py` 的午餐生成**：单峰 → 三个年级脉冲混合；
   保持 60 天、6 窗口、5 分钟粒度、重复刷卡/退费注入逻辑不变。
3. **重跑脚本 1**，检查：
   - 午餐 5 分钟聚合在 11:40、12:05、12:30 附近出现三个局部峰；
   - 三个组的相对高度符合权重；
   - 午餐总量仍高于早餐/晚餐；
   - 数据质量校验 `people_sum` 与有效流水一致。
4. **改造 `2_train_model.py` 特征**：
   - 新增 `release_phase`（none/11:40/12:05/12:30）one-hot；
   - 新增 `minutes_since_release`（当前桶距离最近一次放学的分钟数，非负）；
   - 新增 `window_category`（fast/noodle/set_meal 等）one-hot；
   - 保留 lag/roll/baseline_4w/meal_progress；
   - 重新训练，仍然前 50 天训练、后 10 天验证；
   - 报告总体 MAE，以及按 `release_phase`、按窗口的 MAE；
   - 基线仍是同窗口/同星期/同时段 4 周均值，不能偷看验证集。
5. **改造 `3_calc_wait.py` / `4_generate_forecast.py`**：
   - `calculate_wait` 公式不变，只是按窗口传不同 `avg_service_seconds`；
   - 脚本 4 的特征拼装要同步新增 `release_phase/minutes_since_release/window_category`，
     顺序必须和 `model.pkl` 的 `feature_names` 完全一致；
   - 保留现有的 `lag_288/lag_2016` 按时间戳精确取值，不要改成 `iloc[-288]`；
   - 保留严格 schema 自检。
6. **更新 README**：新增配置说明、年级时段表、服务时长表、假设与限制、验证方法。
7. **回归测试**：脚本 1→2→3→4 全跑一遍；旧 `web/data/forecast.json` 不动。

---

## 4. 验收标准

- [ ] 午餐 5 分钟曲线在 11:40、12:05、12:30 附近有三个可解释的局部峰；
- [ ] 三个年级组的权重可配置，且总和为 1（或明确说明不是归一化权重）；
- [ ] 每个窗口有独立 `avg_service_seconds`，面条窗口 > 快速窗口；
- [ ] 相同 `people` 下，慢窗口 `wait_min` ≥ 快窗口；ρ≥0.95 或 Wq>30 仍封顶 30；
- [ ] 重训后模型 MAE **低于** 4 周均值基线；报告总体和分 release_phase 的 MAE；
- [ ] `forecast.json` 仍是 6 窗口×6 桶，`ts` 递增，`people` 非负整数，
      `wait_min` 可由公式复算，`level` 匹配；
- [ ] `4_generate_forecast.py` 的内置自检全部通过；
- [ ] 不覆盖 `web/data/forecast.json`；如要改 schema，先让用户确认；
- [ ] 不引入真实学生 PII；合成数据明确标注；不把猜测的服务时长写成“真实值”；
- [ ] 不用“零截断/调低预测”去硬凑 15% MAE。

---

## 5. 必须先问用户的问题

1. 11:40 / 12:05 / 12:30 是**放学到窗口**的时间，还是**窗口开始出餐**的时间？
   两者对应的到达延迟分布不同。
2. 每个年级的**真实人数/权重**是多少？现在只有六个年级名，没有人数。
3. 每个窗口的**实测平均服务秒数**是多少？哪些窗口属于面条/慢餐？
   一个窗口是一个服务员还是多个（多个的话 M/M/1 不适用，要 M/M/c）？
4. 各年级对窗口的偏好是什么？有没有“某个年级只去某几个窗口”的约束？
5. 12:30 组吃完可能超过 12:50，午餐结束时间是否延长到 13:10？
6. 这些错峰时间是否每天固定？周末/节假日/考试周是否不同？
7. 是否要在 `forecast.json` 里暴露 `service_sec` / `release_phase` / 年级？
   当前 schema 是严格的，新增字段需要前端同步改。
8. “加权”是只指需求曲线，还是也要加权损失/汇总等待？

---

## 6. 运行与验证命令（换电脑后按实际 Python 调整）

```bash
# 建环境
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r traffic/requirements.txt

# 全链路
python traffic/1_generate_data.py --days 60 --end-date 2026-11-27 --seed 20261127
python traffic/2_train_model.py
python traffic/3_calc_wait.py --self-test
python traffic/4_generate_forecast.py --at "2026-11-27 12:00"
```

重点检查：

```bash
# 三个午餐峰：按 5 分钟汇总六窗口总人数，看 11:40/12:05/12:30 附近
python - <<'PY'
import pandas as pd
df = pd.read_csv("traffic/output/traffic_5min.csv", parse_dates=["ts"])
lunch = df[(df.ts.dt.hour == 12) | ((df.ts.dt.hour == 11) & (df.ts.dt.minute >= 20))]
print(lunch.groupby("ts")["people"].sum().to_string())
PY

# 同一人数、不同服务时长的等待差异
python traffic/3_calc_wait.py --people 3 --service-sec 60
python traffic/3_calc_wait.py --people 3 --service-sec 150
```

---

## 7. 不要做的事

- 不要重写 1→4 的整条链路；在现有脚本上增量改。
- 不要把 `service_sec` 乘进 `people` 预测；它是等待换算参数，不是需求因子。
- 不要用未来数据做特征；`lag`/`baseline` 必须只看当前桶之前。
- 不要改 `lag_288/lag_2016` 的按时间戳取值逻辑。
- 不要覆盖 `web/data/forecast.json` 或改旧 56 窗口契约而不确认。
- 不要把合成数据当真实数据汇报；不要把示例服务时长写成实测值。
- 不要为了 MAE 好看做零截断；需求低估会让排队时间偏乐观。

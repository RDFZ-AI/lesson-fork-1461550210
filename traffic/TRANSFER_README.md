# 食堂项目 · 最终交接包说明

这个包是给「另一台有总控网页的电脑」的完整交接包：**数据 + 代码 + 配置 + 模型 + 结果 + 说明**都在里面。
总控网页本身不在包里（它在目标电脑上，保持原样，不要被本包覆盖）。

---

## 1. 包里有什么

```text
traffic/
├── 1_generate_data.py
├── 2_train_model.py
├── 3_calc_wait.py
├── 4_generate_forecast.py
├── config_loader.py
├── requirements.txt
├── README.md
├── HANDOFF_weighting.md
├── TRANSFER_README.md
├── REVIEW_AND_NEXT_STEPS.md
├── reference/
│   └── web_data_forecast_56.json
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

> 需求任务清单见项目根目录 `任务清单.md`（原 xlsx 已移除），不重复打包。
```

**没有放进去的**：`.venv`（跨操作系统不可移植，到新电脑重建）、`.tmp`、网页文件（已按你的要求删除）、
旧 `web/data/forecast.json` 的原始路径（只以 `traffic/reference/web_data_forecast_56.json` 保留一份参考）。

---

## 2. 目标电脑怎么用

### 2.1 只让总控页显示

只需要把这两个文件放到总控页读取的位置：

- `traffic/output/forecast.json`（必须）
- `traffic/output/summary.json`（如果总控页有“按人数加权平均等待”卡片）

如果总控页要显示每个窗口的服务秒数/类别，再读 `traffic/config/windows.json`。

**注意**：新 `forecast.json` 是 **6 窗口、id "1"~"6"、level normal/busy/congested、ts 为 HH:MM 桶结束时刻**。
如果总控页还是旧 **56 窗口**契约（`1F-L-01`、中文 level、floor/meal/service_sec），
不要直接覆盖它的数据文件；需要先做 adapter，或改总控页的读取/渲染逻辑。

### 2.2 要在这台电脑上继续生成预测

需要 Python 3.10+，然后：

```bash
cd traffic
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

跑通顺序：

```bash
python config_loader.py --self-test
python 3_calc_wait.py --self-test
python 4_generate_forecast.py --at "2026-11-27 12:00"
```

`4_generate_forecast.py` 需要 `output/model.pkl` 和 `output/traffic_5min.csv`；
包里有，可以直接跑。如果改了年级权重/放饭时间/窗口类别/周末/损失加权，必须重跑
`2_train_model.py`；只改 `avg_service_seconds` 不需要重训，重跑 4 即可。

### 2.3 要在这台电脑上重新训练

先确认 `output/traffic_5min.csv` 存在（包里有），然后：

```bash
python 2_train_model.py
python 4_generate_forecast.py --at "2026-11-27 12:00"
```

如果要连原始流水一起重造，再跑 `1_generate_data.py`（包里有 `traffic_raw.csv` 可对照）。

---

## 3. 漏传会有什么后果

| 漏传 | 直接后果 |
|---|---|
| `traffic/output/forecast.json` | 总控页没有当前预测数据；4 可以重新生成 |
| `traffic/output/summary.json` | 总控页的“加权平均等待”卡片缺数据；4 可以重新生成 |
| `traffic/output/model.pkl` | 4 无法预测；若有 `traffic_5min.csv`，跑 2 可重建 |
| `traffic/output/traffic_5min.csv` | 4 没有历史序列，无法构造 lag/baseline；需先跑 1→2 |
| `traffic/output/traffic_raw.csv` | 不影响 4/2（它们用 5min 表）；只是不能复核原始清洗，1 可重造 |
| `traffic/config/windows.json` 或 `grades.json` | 1/2/4 配置校验失败，整条链路跑不了 |
| `traffic/config_loader.py` | 1/2/4 `import config_loader` 直接失败 |
| `traffic/3_calc_wait.py` | 4 无法加载等待公式；3 的自检也没有 |
| `traffic/1_generate_data.py` | 已有输出仍可用；但不能重新造数/改周末或权重后重跑 |
| `traffic/2_train_model.py` | 已有 model 仍可用；但不能重训，改配置后会卡住 |
| `traffic/4_generate_forecast.py` | 只能看静态 JSON；不能生成新的 30 分钟预测 |
| `traffic/output/metrics.json` | 答辩/报告里的 MAE、分时段指标缺失；2 可重建 |
| `traffic/output/data_quality.json` | 数据质量、午餐三峰诊断缺失；1 可重建 |
| `traffic/output/feature_importance.csv` / `val_predictions.csv` | 特征重要性/验证集逐点预测缺失；2 可重建 |
| `traffic/output/forecast_debug.csv` | 调试明细缺失；4 可重建；正式前端本来就不该读它 |
| `traffic/README.md` / `config/README.md` | 代码仍能跑，但交接知识、demo 标注和验证方法丢失 |
| `traffic/reference/web_data_forecast_56.json` | 不影响新链路；只是少了旧契约对照 |
| 项目根目录的需求任务清单 | 不影响运行；见根目录 `任务清单.md` |
| `.venv` | **不应该传**；跨系统会坏，目标电脑重建即可 |

---

## 4. 最重要的一条

**不要用本包里的任何 `forecast.json` 去覆盖总控页自己的 `web/data/forecast.json`，除非你已经确认它读的是同一套 6 窗口契约。**
总控页在另一台电脑上，它的页面/数据文件是它的“主场”；本包只提供新的 `traffic/output/forecast.json` 和
`summary.json`，是否接入、怎么接入，由总控页的读取逻辑决定。

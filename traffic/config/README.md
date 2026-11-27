# traffic/config —— 窗口服务时长 + 年级错峰午餐配置

> 三组权重、放饭时间、午餐结束时间、周末停供、损失加权方案已按用户确认写入；
> **服务秒数、延迟分布、窗口亲和度、午餐总需求仍是 demo/placeholder，不是实测值**，
> 换真实值之前不得写进答辩材料或对外文档。

---

## 1. 文件与消费方

| 文件 | 内容 | 谁用 |
|---|---|---|
| `windows.json` | 6 个窗口的 `id/name/category/avg_service_seconds/servers/grade_affinity` | 脚本 1（午餐窗口份额）、2（消融/评估）、4（按窗口取服务时长） |
| `grades.json` | 午餐时段、总需求、3 个年级组的 `release_time/weight/delay_*`、周末、损失加权 | 脚本 1（午餐到达曲线）、2（样本权重/分时段评估）、4（debug） |

年级对窗口的偏好矩阵只存一份，放在 `windows.json` 的 `grade_affinity` 里（按窗口存行），
加载器会转置成「年级 -> 窗口份额」，并校验每个年级组在 6 个窗口上的和是否为 1。

---

## 2. 窗口服务时长（DEMO）

| id | name | category | avg_service_seconds | servers | capacity/5min (ρ=1) |
|---:|---|---|---:|---:|---:|
| 1 | 1号窗口 | fast | 50 | 1 | 6.00 |
| 2 | 2号窗口 | noodle | 110 | 1 | 2.73 |
| 3 | 3号窗口 | set_meal | 80 | 1 | 3.75 |
| 4 | 4号窗口 | fast | 45 | 1 | 6.67 |
| 5 | 5号窗口 | snack | 40 | 1 | 7.50 |
| 6 | 6号窗口 | noodle | 100 | 1 | 3.00 |

- `avg_service_seconds` 只进入 `3_calc_wait.py` 的 `μ = 60 / t_avg`，**绝不能乘进 `people` 预测**。
- `servers=1` 表示当前 M/M/1；如果实际一个窗口有多个服务员，必须改成 M/M/c，不能直接复用。
- `category` 只用于评估/消融和 debug；最终模型 378 维里**没有** `window_category` one-hot，
  因为它和 `window_id` one-hot 完全共线（见 README 的消融表）。
- 2/6 号是 demo 的慢窗口，1/4/5 是快窗口；相同 `people` 下慢窗口 `wait_min` 一定 ≥ 快窗口。

---

## 3. 年级错峰（权重已确认，延迟仍是 DEMO）

| id | grades | release_time | weight | delay_mean_min | delay_sigma_min |
|---|---|---|---:|---:|---:|
| g1 | 初一、初二 | 11:40 | 0.30 | 4 | 7 |
| g2 | 初三、高三 | 12:05 | 0.34 | 5 | 7 |
| g3 | 高一、高二 | 12:30 | 0.36 | 6 | 7 |

- `weight` 三组之和 = 1（容差 1e-6），已确认 0.30/0.34/0.36。
  如果三组都提供 `student_count`，加载器会按人数算权重，并要求与 `weight` 一致；
  `student_count` 目前是 `null`。
- `delay_*` 是「从放学到窗口」的步行 + 排队前延迟；**11:40/12:05/12:30 是放学时刻**，
  峰值会出现在三个时刻附近/之后。当前 delay 是 demo，不是实测分布。
- 当前按 0 处截断的正态分布；概率按 5 分钟桶积分（CDF 差），三组叠加后再做 Poisson 抽样。
- 因为 0 处截断，11:20–11:40 没有到达（第一批 11:40 才放学）；这是当前口径的限制，
  如果以后要模拟教职工/提前下课，需要另加一个 early-arrival 分量。

### 午餐结束时间

`lunch.end = 13:10`，`overflow_policy = extend`。12:30 组 + 延迟的尾部不再截断在 12:50；
1/2/4 的午餐边界（含 `meal_progress` 分母）已经同步。

### 周末

`weekend.breakfast/lunch/dinner = false`：周六周日三餐全部停供，网格保留为 0。
错峰时间表只在周一到周五执行。节假日/考试周暂未建模，按普通工作日处理。

---

## 4. 总需求（DEMO）

`lunch.total_demand_per_day = 185.4` 是 demo 标定值：
现有合成生成器 `base=16.5`、`sigma=24`、峰值 12:00、18 个 5 分钟桶的日积分
`11.2386 × 16.5 ≈ 185.4`（`day_factor=1` 口径），不是真实午餐人次。
换成真实数据时，应改成「真实午餐总人次/天」或「学生数 × 午餐参与率」。

---

## 5. 损失加权（DEMO 超参数）

`grades.json` 的 `loss_weighting`：

| 时段 | 权重 |
|---|---:|
| 午餐 `release_phase` 内（11:40–13:10） | 2.0 |
| 午餐其他（11:20–11:40） | 1.5 |
| 早餐/晚餐/其他 | 1.0 |

- 权重只用于训练/评估，不进入预测特征；评估时同时报普通 MAE 和加权 MAE。
- `final_model = weighted`：最终 `model.pkl` 是加权 Hurdle；`model_unweighted.pkl` 是对照。
- 当前 demo 权重下，加权/无权验证 MAE 只差 0.0000（权重只覆盖 4.5% 的样本），
  但实现和指标都已保留；改大权重会改变结果，属于超参数选择，不要为了好看去调。

---

## 6. 校验规则（加载器会强制）

1. 窗口 id 必须正好是字符串 `"1"`~`"6"`，不重复；`avg_service_seconds > 0`，`servers >= 1`。
2. 年级组 id 唯一；`release_time` 必须落在午餐时段内且互不重复。
3. `weight` 之和 = 1（或由 `student_count` 推导）；`delay_mean_min >= 0`，`delay_sigma_min > 0`。
4. 每个年级组在 6 个窗口上的 `grade_affinity` 之和 = 1，且不能有负值。
5. `lunch.end >` 最晚 `release_time`；`overflow_policy` 只能是 `unset/extend/truncate`。
6. `weekend.lunch` 当前必须为 `false`（周末单峰形状还没实现）。
7. 配置会算两个哈希：
   - `model_config_hash`：只覆盖影响特征/训练数据的字段（窗口类别、午餐时段、release/weight/delay/亲和度、总需求、周末、损失加权）；
   - `service_config_hash`：只覆盖 `avg_service_seconds/servers`。
   脚本 2 把 `model_config_hash` 写进 `model.pkl`，脚本 4 校验它；改服务时长不需要重训，改年级权重/放饭时间/窗口类别必须重训。

---

## 7. 怎么换真实值

1. 改 `windows.json` 的 `avg_service_seconds/category/servers` 和 `grades.json` 的
   `delay_*`/`total_demand_per_day`/亲和度；如果拿到真实人数，把 `student_count` 填上，
   让加载器按人数重算权重。所有 `meta.status` 改成 `confirmed`，并在 `meta.source` 写数据来源。
2. 跑 `python traffic/config_loader.py --self-test`，确认权重、亲和度、服务时长、尾部概率都合理。
3. 再重跑 1→2→3→4；模型必须重训，不能拿旧 `model.pkl` 直接配新配置。

---

## 8. 仍未确认的假设

- 1~6 号窗口的实测服务秒数、哪些是面条/慢餐、每个窗口几个服务员（当前 demo 表，均 1 人）；
- 各年级对窗口的真实偏好/硬约束（当前“无特殊偏好”的 demo 亲和度）；
- delay_mean/delay_sigma 的真实分布（当前 demo，正态截断）；
- 午餐总需求 185.4 是沿用旧合成参数的标定值，不是真实人次；
- 节假日/考试周暂不建模，按普通工作日处理。

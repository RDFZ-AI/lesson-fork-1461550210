# 接口契约 · INTERFACE

> 这份文档是「总控平台」和「三个分模块开发者」之间的约定。
> 只要按这里的字段写数据，前端不用改一行代码，页面会自动更新。

---

## 0. 三种接入方式（按难度从低到高）

| 方式 | 适合谁 | 要做什么 | 前端改动 |
| --- | --- | --- | --- |
| ① 写 JSON | 跑脚本、跑算法的同学 | 把结果写进 `web/data/<模块>.json` | 无 |
| ② 注册数据源 | 已有后端 / WebSocket / 串口 | 调 `Platform.registerDataSource(key, fn)` | 无 |
| ③ 注册新页面 | 要做一个全新分项目的同学 | 调 `Platform.registerPage({...})` | 无（自己写自己的文件） |

方式 ① 是默认路径，也是答辩现场最稳的路径：**网页是纯静态的，不依赖任何服务**。

---

## 1. 通用约定

| 约定 | 说明 |
| --- | --- |
| 编码 | UTF-8（无 BOM） |
| 时间 | 字符串 `YYYY-MM-DD HH:MM`（如 `2026-11-17 22:18`） |
| 数字 | 用 `number`，**不要**写 `"23 人"` 这种带单位的字符串 |
| 单位 | 单独放 `unit` 字段，前端负责拼接 |
| 颜色语义 | `tone` 取 `ok` / `warn` / `danger` / `accent` 四选一 |
| 缺字段 | 允许缺省，前端会跳过对应元素；但**不要**改已有字段名 |
| 文件位置 | 一律放在 `web/data/`，文件名不要改 |

改完 JSON 后：本地双击打开 → 点右上角「刷新」；用 `http.server` 打开则刷新浏览器即可。

---

## 2. 窗口等待预测 · `forecast.json`

负责人：数据组 · 数据源：历史客流 + 出餐速度 + M/M/1 排队模型（不依赖任何现场计数硬件）

```json
{
  "generated_at": "2026-11-27T11:40:00+08:00",
  "granularity_min": 5,
  "horizon": 6,
  "windows": [
    {
      "id": "1F-L-11", "name": "档口9", "floor": "一层", "meal": "午餐", "service_sec": 42,
      "points": [
        { "ts": "2026-11-27T11:40:00+08:00", "people": 9, "wait_min": 2.1,
          "level": "一般", "confidence": 0.78, "rho": 0.51 }
      ]
    }
  ]
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `generated_at` | string | 是 | 生成时刻，ISO 8601 |
| `granularity_min` | number | 是 | 预测点间隔（分钟），当前 5 |
| `horizon` | number | 是 | 每个窗口往后预测几个点，当前 6（= 30 分钟） |
| `windows[].id` | string | 是 | **必须是 `data/window_master.csv` 里的 `window_id`**，形如 `1F-L-11`（楼层-餐次-序号） |
| `windows[].meal` / `.floor` | string | 是 | 餐次（早餐/午餐/晚餐）/ 楼层（一层/二层/三层） |
| `windows[].service_sec` | number | 是 | 单份出餐秒数，由该窗口菜品类别均值估计 |
| `points[].people` | number | 是 | 该时刻的排队人数 |
| `points[].wait_min` | number | 是 | 预计等待（分钟）；ρ ≥ 0.95 时按 30 封顶 |
| `points[].level` | string | 是 | 只认 `通畅`(<3) / `一般`(3–8) / `拥堵`(8–15) / `极拥堵`(≥15) |
| `points[].confidence` | number | 否 | 0–1，越靠后的预测点越低 |
| `points[].rho` | number | 否 | 服务水平，λ/μ，调试用 |

**换成真实数据时**：只要产出同结构的 `forecast.json`，页面与推荐引擎都不用改；推荐取 `ts` 最接近「现在」的那个点。

---

## 3. 楼层模块 · `floors.json`

负责人：硬件组 · 数据源：窗口等待预测 + 座位占用模型

```json
{
  "advice": { "title": "现在请前往「三楼」就餐", "reason": "原因说明",
              "badges": ["数据完整性校验通过", "建议前往耗时约 2 分钟"] },
  "floors": [
    { "name": "一楼", "seats": 480, "occupied": 402, "usage": 83.8, "wait": "约 10 分钟", "tone": "danger" }
  ],
  "share":  [{ "name": "一楼", "value": 479, "tone": "accent" }],
  "flow":   { "categories": ["07:00"], "series": [{ "name": "一楼", "values": [12], "tone": "accent" }] }
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `floors[].usage` | number | 是 | 座位使用率（0–100），**直接给百分比数值**，不要带 `%` |
| `floors[].occupied` / `seats` | number | 是 | 在座 / 座位数 |
| `share[].value` | number | 否 | 各楼层就餐人数（环形图用），建议等于 `occupied` |
| `flow.series[].values` | number[] | 否 | 分时人流，长度与 `categories` 一致 |

分流算法可以完全由你们重写，只要最终输出 `advice.title` + `advice.reason` 两句话即可。

---

## 4. 营养模块 · `nutrition.json`

负责人：数据组 · 建议数据源：餐卡消费流水 + 菜品营养库

```json
{
  "students": [
    {
      "label": "高二(3)班 · 王小明", "id": "S2023001", "name": "王小明",
      "class_name": "高二(3)班", "card_no": "6221 0034", "week": "2026-W46",
      "kpis": [
        { "icon": "nutrition", "label": "日均热量", "value": "1819", "unit": "kcal",
          "tone": "ok", "delta": "推荐 2000 kcal", "source": "点餐记录" }
      ],
      "radar": { "axes": ["蛋白质", "碳水化合物", "膳食纤维", "维生素", "钙铁锌", "脂肪控制"],
                 "actual": [100, 65.5, 45.1, 84.4, 60.8, 87.5],
                 "standard": [100, 100, 100, 100, 100, 100] },
      "advice": [{ "name": "膳食纤维", "score": 45.1, "tip": "每天一份深色蔬菜" }],
      "trend": { "categories": ["11/10"], "kcal": [1170], "protein": [66.7] },
      "meals": [{ "name": "晚餐", "value": 56.2, "tone": "accent" }],
      "records": [{ "time": "11-17 17:24", "meal": "晚餐", "dish": "香菇青菜", "kcal": "110", "amount": "¥4.9" }],
      "pushes": [{ "day": "11-11", "channel": "微信服务号", "status": "成功" }]
    }
  ]
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `students` | array | 是 | 每个学生一条，页面左上角下拉框由此生成 |
| `radar.actual` | number[6] | 是 | 顺序必须和 `axes` 一致，0–100 |
| `radar.standard` | number[6] | 否 | 推荐基线（虚线多边形），默认全 100 |
| `trend.kcal` / `protein` | number[] | 否 | 长度与 `categories` 一致 |
| `meals[].value` | number | 否 | 各餐次热量占比（合计 100） |
| `records[]` | array | 否 | 展示最近 10 条即可 |

`kpis` 建议固定 4 个（日均热量 / 蛋白质达标率 / 本周餐费 / 综合得分），顺序不要变，右上角得分取第 4 个。

---

## 4A. 缺口与推荐 · `recommend.json`（数据组 → 前端）

浏览器只读这一个文件就能画出「缺口与推荐」页；它依赖 `nutrition.json` 提供雷达图与缺口明细。

```json
{
  "generated_at": "2026-11-26 13:02",
  "day": "2026-11-27",
  "meal": "午餐",
  "now": "11:50",
  "students": [
    {
      "student": { "id": "S2023001", "name": "王小明", "class_name": "高二(3)班", "card_no": "S2023001" },
      "gap":    { "dim": "维生素A", "amount": 691.5, "unit": "μgRAE" },
      "target": { "window_id": "1F-L-06", "window_name": "档口4", "floor": "一层", "dish": "清炒西蓝花" },
      "wait_min": 2.0,
      "reason": ["缺口事实", "菜品效果", "等待现状", "与最慢窗口的对比", "新鲜度"],
      "score": 0.911
    }
  ]
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `student` | object | 是 | 与 `nutrition.json` 的 `students[].id` 一致，前端据此关联雷达图 |
| `gap.dim` | string | 是 | 缺口维度名，取值同雷达轴（能量/蛋白质/脂肪/碳水化合物/膳食纤维/维生素矿物质）或细分维度（维生素A/维生素C/钙/铁/锌） |
| `gap.amount` / `unit` | number / string | 是 | 差额与单位，前端直接拼接展示 |
| `target.window_id` | string | 是 | **必须**是 `data/window_master.csv` 里的 `window_id`（如 `1F-L-06`），不是菜谱印刷的「档口4」 |
| `target.dish` | string | 是 | 该窗口当天在售的菜名，必须能在 `data/dishes.csv` 查到 |
| `wait_min` | number | 是 | 该窗口当前预测等待分钟数，来自 `forecast.json` |
| `reason` | string[] | 是 | 理由链，前端按顺序逐条展示，至少 3 条 |

`score` 为综合匹配度（0–1），仅用于排序与展示，不参与业务判断。

---

## 4B. 家长周报推送 · 模拟接口

当前前端只做本地模拟：拼文案 → 弹提示 → 在 `nutrition.json` 的 `pushes` 里追加一条。真实接入建议的请求体：

```json
{
  "card_no": "S2023001",
  "week": "2026-W48",
  "channel": "wechat_mp",
  "template_id": "weekly_nutrition_v1",
  "data": {
    "score": "71", "grade": "B", "kcal": "1737",
    "gap1": "维生素A 84%", "gap2": "膳食纤维 84%",
    "suggest1": "每天一个水果，选当季的最便宜",
    "suggest2": "每天至少一份深色蔬菜（西兰花、菠菜、油菜）"
  },
  "unsubscribe_url": "https://example.edu/unsub?token=..."
}
```

| 约定 | 说明 |
| --- | --- |
| 幂等 | 同一 `card_no` + `week` 重复提交时返回第一次的结果，不重复推送 |
| 限流 | 每名学生每周最多 1 条周报 + 1 条提醒 |
| 失败重试 | 服务号返回 45009（接口调用超限）时退避 10 分钟重试，最多 3 次 |
| 退订 | `unsubscribe_url` 必须带；退订后 24 小时内生效，且不再收到提醒类消息 |
| 隐私 | 推送内容只包含该生本人的聚合结果，不出现他人姓名与排名（见 `docs/隐私说明.md`） |

模板文案与字段取值规则见 `docs/家长周报模板.md`。

---

## 5. 总览与导航 · `overview.json` / `manifest.json`

- `overview.json`：首页四张 KPI、分时人流 `hourly`、模块状态 `modules`、楼层占用 `floors`、告警 `alerts`、系统资源 `resources`。
- `manifest.json`：`brand`（标题 / 副标题）、`nav`（导航项，`id` 必须和注册的页面 id 一致）、`modules`（状态列表）、`extensionSlots`（预留槽位）、`updated`（页脚时间）。

`modules[].status` 只认三个值：`running`（运行中）、`mock`（模拟数据）、`planned`（待接入）。
`alerts[].level` 只认：`info` / `warn` / `critical`（决定徽标文案与颜色）。

---

## 6. 新增一个分项目（方式 ③）

### 6.1 零代码：只加配置

编辑 `web/data/extensions.json` 的 `slots`，把某个空槽位改掉：

```json
{ "id": "waste", "name": "剩菜监测", "owner": "你的名字", "status": "已接入",
  "type": "模块", "hint": "按餐次统计剩菜重量，写入 data/waste.json" }
```

刷新页面 → 左侧导航出现「剩菜监测」→ 自动生成一个通用页（KPI 卡片 + 说明）。
再把数据写进 `extensions.json` 的 `genericDemo`（或提供 `data/waste.json`）即可展示真实数字。

> 当前版本：`slot-a` / `slot-b` 两个空槽位就是给后续新分项目留的。

### 6.2 写代码：注册一个自己的页面

新建 `web/assets/js/modules/waste.js`，在 `index.html` 里把它加在 `pages.js` 之后：

```js
Platform.registerPage({
  id: 'waste',              // 必须和 manifest.nav 里的 id 一致
  label: '剩菜监测',
  icon: 'leaf',             // 图标名见 icons.js
  render: function (ctx) {
    const d = ctx.data.extensions || {};
    return Platform.ui.hero({
      eyebrow: 'CONTROL CENTER / WASTE', title: '剩菜监测',
      subtitle: '按餐次统计剩菜重量', stats: []
    }) + Platform.ui.panel({ title: '今日剩菜', body: '...' });
  }
});
```

平台提供的工具（都在 `window.Platform` / `window.Charts` 上）：

| API | 作用 |
| --- | --- |
| `Platform.registerPage({id,label,icon,render,mount})` | 注册导航页；`mount(root, ctx)` 里绑事件 |
| `Platform.registerDataSource('queue', fn)` | 用函数覆盖某个数据文件（实时推送用） |
| `Platform.ui.hero/kpi/panel/table/badge/alert/timeline` | 统一风格组件 |
| `Charts.line/bars/donut/radar/stacked/combo` | 纯 SVG 图表，自动跟随主题 |
| `ctx.toast(msg)` / `ctx.rerender()` | 轻提示 / 重绘当前页 |

---

## 7. 常见坑

1. **JSON 里多了逗号**（最后一个元素后面）→ 页面白屏。改完先在浏览器控制台 / `python -m json.tool` 检查。
2. **把数字写成字符串**（`"people": "23"`）→ 排序和阈值判断会出错。
3. **`series` 长度和 `categories` 不一致** → 曲线会错位。
4. **`level` / `tone` 自创词**（比如「比较挤」）→ 取不到颜色，退化为默认色。
5. **直接改 `data.js`** → 下次跑 `tools/export_web_data.py` 会被覆盖；要改就改 `data/*.json`。
6. **改完没刷新** → 页面右上角「刷新」按钮会重新读 JSON。

---

## 8. 冷链温控模块（`coldchain`）

这一块由「边缘计算组」独立开发，通过**方式 ③ 注册新页面**接入，没有改动任何已有页面的代码，
只做了四处登记：

| 位置 | 改动 |
| --- | --- |
| `web/index.html` | 加一行 `<script src="assets/js/modules/coldchain.js"></script>` |
| `web/assets/js/platform.js:12` | `DATA_FILES` 追加 `'coldchain'` |
| `tools/sync_data_js.py:21` | `FILES` 追加 `"coldchain"` |
| `web/data/manifest.json` | `nav` 加一条 `{id:'coldchain', label:'冷链温控预警', icon:'flame'}`，`modules` 加一条状态记录 |

页面脚本：`web/assets/js/modules/coldchain.js`
数据文件：`web/data/coldchain.json`（由 `tools/export_coldchain.py` 从 `coldchain/coldchain.db` 导出）

### 数据契约

```jsonc
{
  "generated_at": "2026-11-27 12:09:24",   // 导出时间
  "window_hours": 1,                        // 曲线覆盖的时间窗口
  "threshold": 8.0,                         // 超温阈值 ℃
  "device":  { "name": "冷库1号", "port": "/dev/ttyUSB0", "baud": 9600, "interval_sec": 3, "db": "..." },
  "status":  { "online": true, "stale_sec": 1, "last_ts": "2026-11-27 12:09:23", "degraded": false },

  "current": { "celsius_raw": 4.35, "celsius_smooth": 4.47, "alarm": false },

  "kpis": [ { "icon", "label", "value", "unit", "tone", "delta", "source" } ],   // 固定 4 个

  "series": {
    "categories": ["11:09", "11:18"],       // 只用 HH:MM，带日期会把 8 个刻度挤成一坨
    "smooth":     [4.31, 4.47],
    "raw":        [4.35, 4.20],
    "markers":    [ { "index": 62, "value": 8.9, "label": "8.9℃" } ]   // 每段超温只标峰值
  },

  "alerts": [ { "time": "12:06:52", "level": "critical", "text": "..." } ],
  "recent": [ { "time": "2026-11-27 12:09:23", "raw": 4.35, "smooth": 4.47, "status": "正常" } ]
}
```

注意事项：

- `series` 里三个数组长度必须和 `categories` 一致；`raw` 允许出现 `null`。
- `markers[].index` 是 `categories` 的下标。
- `alerts[].level` 只认 `critical` / `warn` / `info`。
- 页面在 http(s) 下每 3 秒 `fetch('data/coldchain.json')` 局部刷新；`file://` 下不轮询，只用内联兜底数据。

### 数据是怎么来的

```bash
python coldchain/1_db_setup.py --with-demo-data     # 建库 + 演示数据
python coldchain/2_sensor_reader.py --mock          # 采集（真硬件就把 USE_MOCK 改 False）
python3 tools/export_coldchain.py                   # 导出一次
python3 tools/export_coldchain.py --watch -i 3      # 或：每 3 秒自动重新导出
python3 tools/sync_data_js.py && python3 tools/build_single_file.py   # 打包单文件版
```

---

版本：v1.0.0 · 维护：平台组 · 更新时间：2026-11-17

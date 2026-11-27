# 冷链温控预警系统（任务二）

> USB 温度传感器 → SQLite → Streamlit 实时大屏
>
> 一条数据链路：**采集 → 入库 → 可视化 → 报警**，三个脚本各管一段，互不依赖，任何一段挂了另外两段照常工作。

---

## 一、目录结构

```
coldchain/
├── 1_db_setup.py        # 建库建表（一次性执行，可重复执行）
├── 2_sensor_reader.py   # 读串口 → 中位数滤波 → 写 SQLite（常驻进程）
├── 3_coldchain_view.py  # Streamlit 监控大屏（常驻进程）
├── requirements.txt     # Python 依赖
├── coldchain.db         # 运行后自动生成
└── sensor_reader.log    # 运行后自动生成（采集日志，带轮转）
```

数据表 `temperature_logs`：

| 字段 | 类型 | 说明 |
|------|------|------|
| `id` | INTEGER | 主键，自增 |
| `ts` | TEXT | ISO8601 时间戳，带时区，如 `2026-11-27T11:41:54+08:00` |
| `device_id` | TEXT | 设备名，默认 `冷库1号` |
| `celsius_raw` | REAL | 传感器原始温度（没滤波，能看见开门毛刺） |
| `celsius_smooth` | REAL | 中位数滤波后的温度（大屏画的就是它） |

---

## 二、快速开始（macOS / 无硬件，用模拟数据）

```bash
cd coldchain

# 1. 建虚拟环境并装依赖
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. 建库（--with-demo-data 顺便灌 1 小时演示数据，含结尾一次超温事件）
python 1_db_setup.py --with-demo-data

# 3. 终端 A：启动模拟采集（每 3 秒一条）
python 2_sensor_reader.py --mock

# 4. 终端 B：启动监控大屏
streamlit run 3_coldchain_view.py
```

浏览器打开 <http://localhost:8501> 即可。

> 也可以不改命令行参数，直接把 `2_sensor_reader.py` 顶部的 `USE_MOCK` 改成 `True`，效果一样。

---

## 三、部署到 Linux 真机（接 USB 传感器）

```bash
# 1. 依赖
sudo apt update
sudo apt install -y python3 python3-pip python3-venv
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. 建库（真实硬件不要带 --with-demo-data）
python 1_db_setup.py

# 3. 确认串口号（见下一节），把 3_coldchain_view.py 的 SERIAL_PORT 改成实际值
python 2_sensor_reader.py          # USE_MOCK 保持 False

# 4. 大屏
streamlit run 3_coldchain_view.py --server.address 0.0.0.0 --server.port 8501
```

---

## 四、Linux 下怎么确认串口号

USB 转串口芯片不同，设备名也不同：

- **CH340 / CP2102 / FT232**（大多数廉价 USB 温度传感器 + Arduino）→ `/dev/ttyUSB0`
- **原生 CDC-ACM**（STM32、部分 ESP32、树莓派 Pico）→ `/dev/ttyACM0`

三种查法，从简单到详细：

```bash
# ① 直接列设备节点（最直观）
ls -l /dev/ttyUSB* /dev/ttyACM*

# ② 用 pyserial 列出所有串口及描述（强烈推荐，能看清是哪家的芯片）
python -m serial.tools.list_ports -v

# ③ 插拔前后看内核日志（能确认到底认没认出来）
dmesg | tail -20            # 插上传感器后立刻执行，会看到 ch341-uart / cp210x 之类
```

`dmesg` 里出现 `ch341-uart converter now attached to ttyUSB0` 就说明是 `ttyUSB0`。

**插上没反应怎么办**：换根数据线（很多线只能充电不能传数据），换个 USB 口，`lsusb` 看看设备在不在。

---

## 五、Linux 下串口权限（最常见的坑：`Permission denied`）

Ubuntu 默认只有 `root` 和 `dialout` 组成员能读写串口。普通用户直接读会报：

```
serial.serialutil.SerialException: [Errno 13] could not open port /dev/ttyUSB0: [Errno 13] Permission denied
```

**正确做法 —— 把当前用户加进 `dialout` 组**（不要用 `sudo` 跑采集脚本，那会让数据库文件变成 root 所有，后面 Streamlit 又读不了）：

```bash
# 加入 dialout 组
sudo usermod -aG dialout $USER

# 让组权限立刻生效（三选一）
newgrp dialout                 # 当前终端立即生效
# 或者：注销重新登录
# 或者：重启

# 验证
groups | grep dialout         # 能看到 dialout 就成功了

# 应急临时方案（重启失效，仅用于调试）
sudo chmod 666 /dev/ttyUSB0
```

> 注意：`usermod` 之后**必须重新登录**（或 `newgrp`），否则当前会话的组信息还是旧的，照样 Permission denied。这是 90% 的人踩的坑。

---

## 六、脚本参数速查

### 1_db_setup.py

```bash
python 1_db_setup.py                      # 建库建表（已存在则跳过，幂等）
python 1_db_setup.py --force              # 删掉旧库重建（数据全丢！）
python 1_db_setup.py --with-demo-data     # 顺带灌 1 小时演示数据
python 1_db_setup.py --db /path/xx.db     # 指定数据库路径
```

### 2_sensor_reader.py

```bash
python 2_sensor_reader.py                 # 按文件顶部配置运行
python 2_sensor_reader.py --mock          # 强制模拟数据
python 2_sensor_reader.py --real          # 强制真实串口
python 2_sensor_reader.py --port /dev/ttyACM0 --interval 2   # 临时改串口/采集间隔
python 2_sensor_reader.py -v              # 打开调试日志
```

Ctrl+C 优雅退出，会打印本次共写入多少条。

### 3_coldchain_view.py

```bash
streamlit run 3_coldchain_view.py
streamlit run 3_coldchain_view.py --server.port 8503 --server.address 0.0.0.0
```

侧边栏可以调：展示时间范围、报警阈值、是否叠加原始读数、是否自动刷新。

---

## 七、容错设计说明（为什么拔了 USB 也不崩）

| 场景 | 处理方式 |
|------|----------|
| 串口打不开（没插 / 没权限 / 口写错） | 不退出，打印原因；开着 `AUTO_FALLBACK_TO_MOCK` 时自动降级成模拟数据继续跑 |
| 采集中途拔掉 USB | `try/except` 捕获 `SerialException`/`OSError`，打印警告 → **等 5 秒 → 自动重连** → 恢复采集 |
| 传感器吐回乱码 / 半行 | `parse_temperature()` 正则逐行解析，解析不出来就跳过这一行，不影响下一条 |
| 温度超出 -50~80℃ 物理合理区间 | 判定为噪声丢弃，不写库 |
| 数据库被大屏占着写不进去 | WAL 模式 + `busy_timeout=10000`，写操作最多重试 10 秒 |
| 数据库文件不存在 | 采集脚本自动补建表结构；大屏给出友好提示而不是白屏 |
| 磁盘写满 | 日志轮转（5MB × 3 份），数据库默认保留 `RETENTION_DAYS` 天 |
| 大屏没有数据 | 展示空状态提示，不报错；窗口内无数据时自动退化成「最近 60 条」 |
| 大屏数据过期 | 超过 20 秒没新数据 → 顶部指标卡显示「离线」，避免拿旧温度当真 |

---

## 八、开机自启（systemd，可选）

真实部署时通常用 systemd 托管两个常驻进程。

`/etc/systemd/system/coldchain-reader.service`：

```ini
[Unit]
Description=Coldchain sensor reader
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/coldchain
ExecStart=/home/pi/coldchain/.venv/bin/python 2_sensor_reader.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/coldchain-view.service`：

```ini
[Unit]
Description=Coldchain dashboard
After=network.target coldchain-reader.service

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/coldchain
ExecStart=/home/pi/coldchain/.venv/bin/streamlit run 3_coldchain_view.py --server.address 0.0.0.0 --server.port 8501
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

启用：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now coldchain-reader coldchain-view
sudo systemctl status coldchain-reader          # 看状态
journalctl -u coldchain-reader -f               # 看实时日志
```

> `Restart=always` + 脚本自身的重连逻辑是双保险：脚本自己会扛住拔线，万一真退出了 systemd 10 秒后拉起来。

---

## 九、常见问题

**Q：大屏一直是「离线」？**
采集脚本没在跑。检查 `2_sensor_reader.py` 是否还在运行，或者 `tail -f sensor_reader.log` 看有没有在写。

**Q：图表加载慢/空白？**
Plotly 的 JS 库走 CDN，网络不好时需要等几秒。首次打开尤其慢，之后就缓存了。

**Q：模拟数据温度一直在 4℃ 附近，怎么才能看到报警？**
`MockSensor` 每 60 个采样点（约 3 分钟）会模拟一次「制冷机故障」，温度爬到 9℃ 以上持续约 1 分钟，正好用来演示报警。等不及的话直接跑 `python 1_db_setup.py --force --with-demo-data`，演示数据结尾就是超温的。

**Q：改了 `SERIAL_PORT` 还是连不上？**
先 `ls -l /dev/ttyUSB0` 确认设备存在，再 `python -m serial.tools.list_ports -v` 看 pyserial 能不能看到。看到设备但报 Permission denied → 回去看第五节。

**Q：数据库会无限增长吗？**
采集脚本每轮会清理 `RETENTION_DAYS`（默认 7 天）之前的记录，同时日志文件按 5MB 轮转。

---

## 十、改造成生产级可以再加什么

- MQTT / HTTP 上报到云端，本地只做缓存
- 报警除了页面红色横幅，再加邮件 / 企业微信 / 钉钉推送
- 多冷库：`device_id` 字段已经预留，把表按设备分区查询即可
- 传感器校准：加一个 `offset` 配置项做零点偏移

---

## 十一、接入「智慧食堂总控大屏」

本模块已作为独立的第 7 个页面挂进总控大屏（`web/index.html`），导航名「冷链温控预警」。
**没有改动任何已有页面的代码**，只做了四处登记，全部是「加一行」级别的改动：

| 文件 | 改了什么 |
| --- | --- |
| `web/index.html` | 加一行引入 `assets/js/modules/coldchain.js` |
| `web/assets/js/platform.js:12` | `DATA_FILES` 数组追加 `'coldchain'` |
| `tools/sync_data_js.py:21` | `FILES` 数组追加 `"coldchain"` |
| `web/data/manifest.json` | `nav` 加导航项、`modules` 加模块状态 |

新增的两个文件：

- `tools/export_coldchain.py` —— 把 `coldchain.db` 导出成 `web/data/coldchain.json`
- `web/assets/js/modules/coldchain.js` —— 总控大屏上的「冷链温控预警」页

### 数据链路

```
USB 传感器 ──串口──> 2_sensor_reader.py ──写──> coldchain.db
                                                   │
                                    tools/export_coldchain.py（可 --watch 常驻）
                                                   │
                                                   ▼
                                        web/data/coldchain.json
                                                   │
                                    每 3 秒 fetch │ 局部刷新，不重载整页
                                                   ▼
                                        总控大屏「冷链温控预警」
```

### 启动顺序（三个终端）

```bash
# 终端 1：采集（没有硬件就 --mock）
python coldchain/2_sensor_reader.py --mock

# 终端 2：把数据库导出成网页能读的 JSON，并持续刷新
python3 tools/export_coldchain.py --watch -i 3

# 终端 3：起一个静态服务器（file:// 下浏览器不允许 fetch）
cd web && python3 -m http.server 8600
# 浏览器打开 http://127.0.0.1:8600/
```

> 如果只是交作业演示、不需要实时刷新，可以不起终端 2/3：
> 跑一次 `python3 tools/export_coldchain.py`，然后直接双击 `dist/智慧食堂总控大屏.html`
> （单文件版把 JSON 内联进了 `data.js`，`file://` 下也能看，只是不会自动更新）。

### 真接硬件时要改什么

只改 `coldchain/2_sensor_reader.py` 顶部两行：

```python
USE_MOCK  = False              # 关掉模拟
SERIAL_PORT = "/dev/ttyUSB0"   # 换成你自己的串口
```

总控大屏那一侧**一个字都不用改**，因为数据契约里 `device.mode` 只是展示用。
接上硬件后可以顺手把 `web/assets/js/modules/coldchain.js` 末尾 `registerModule` 里的
`status: 'mock'` 改成 `'running'`，侧边栏的「模拟数据」标签就变成「运行中」。

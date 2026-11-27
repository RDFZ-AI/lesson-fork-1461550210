/* ============================================================
   分模块 04 · 冷链温控预警（COLD CHAIN）
   ------------------------------------------------------------
   数据来源：web/data/coldchain.json
             该文件由 tools/export_coldchain.py 从 coldchain/coldchain.db 导出
   实时刷新：在 http(s) 下每 3 秒重新 fetch 一次 JSON，只替换本页内容，不动整页路由

   接入方式属于「方式 ③ 注册新页面」——本文件独立，不改别人的代码。
   ============================================================ */
(function (global) {
  const P = global.Platform;
  const ui = P.ui;
  const C = global.Charts;
  const esc = P.esc;

  const REFRESH_MS = 3000;        // 与采集脚本的 3 秒采样保持同频
  const ROOT_ID = 'cc-root';

  /* ---------------------------------------------------------- 小工具 */
  function toneOf(v, th) {
    if (v === null || v === undefined) return 'accent';
    if (v > th) return 'danger';
    if (v > th - 3) return 'warn';
    return 'ok';
  }

  function num(v, digits) {
    if (v === null || v === undefined || isNaN(v)) return '--';
    return Number(v).toFixed(digits === undefined ? 2 : digits);
  }

  /* app.css 里现成的两端对齐行样式：.status-row */
  function row(label, valueHtml) {
    return '<div class="status-row"><span>' + label + '</span><b>' + valueHtml + '</b></div>';
  }

  function stateText(d) {
    if (d.current && d.current.alarm) return '超温报警';
    if (d.status && d.status.online === false) return '数据中断';
    return '运行正常';
  }

  /* ---------------------------------------------------------- 页面主体 */
  function buildBody(d) {
    if (!d || !d.series) {
      return ui.alert(
        '还没有冷链数据。请先在项目根目录运行：\n' +
        '① python coldchain/1_db_setup.py --with-demo-data   建库并灌演示数据\n' +
        '② python coldchain/2_sensor_reader.py --mock        启动（模拟）采集\n' +
        '③ python tools/export_coldchain.py                  导出到 web/data/coldchain.json',
        { tone: 'warn' });
    }

    const th = Number(d.threshold || 8);
    const cur = d.current || {};
    const st = d.status || {};
    const series = d.series || { categories: [], smooth: [], raw: [], markers: [] };
    const dev = d.device || {};
    const alarm = !!cur.alarm;
    const online = st.online !== false;

    /* ---- 顶部横幅 ---- */
    const hero = ui.hero({
      eyebrow: 'CONTROL CENTER / COLD CHAIN',
      title: '冷链温控预警',
      subtitle: 'USB 温度传感器 → 串口采集 → 移动中位数滤波 → SQLite → 本页实时监控。' +
                '任一冷库温度超过 ' + th.toFixed(1) + '℃ 立即报警。',
      stats: [
        { label: '当前温度', value: num(cur.celsius_smooth) + ' ℃', sub: '中位数滤波后' },
        { label: '设备', value: dev.name || '冷库1号', sub: '采样间隔 ' + (dev.interval_sec || 3) + ' 秒' },
        { label: '系统状态', value: stateText(d), sub: '最后更新 ' + (st.last_ts || '--') }
      ]
    });

    /* ---- 报警条：超温时置顶且醒目 ---- */
    let alarmHtml = '';
    if (alarm) {
      alarmHtml = '<div class="cc-alarm">' + ui.alert(
        '🚨 超温报警！当前温度 ' + num(cur.celsius_smooth) + '℃，' +
        '已超过 ' + th.toFixed(1) + '℃ 安全阈值　｜　报警时间：' + (st.last_ts || '--') +
        '　｜　设备：' + (dev.name || '冷库1号') + '　｜　请立即检查制冷机组与库门',
        { tone: 'danger' }) + '</div>';
    } else if (!online) {
      alarmHtml = ui.alert(
        '⚠️ 采集已中断：最后一条记录来自 ' + (st.last_ts || '--') +
        '（' + (st.stale_sec === null || st.stale_sec === undefined ? '--' : st.stale_sec) +
        ' 秒前）。请检查 2_sensor_reader.py 是否在运行、USB 传感器是否被拔掉。',
        { tone: 'warn' });
    } else {
      alarmHtml = ui.alert(
        '✅ 冷链运行正常：当前 ' + num(cur.celsius_smooth) + '℃，' +
        '距离 ' + th.toFixed(1) + '℃ 报警线还有 ' + num(th - (cur.celsius_smooth || th), 2) + '℃。',
        { tone: 'ok' });
    }

    /* ---- 四个 KPI ---- */
    const kpis = ui.kpis(d.kpis || []);

    /* ---- 温度曲线 ---- */
    const hasRaw = (series.raw || []).some(v => v !== null && v !== undefined);
    const chartSeries = [
      {
        name: '平滑温度',
        values: series.smooth || [],
        color: 'var(--accent)'
      }
    ];
    if (hasRaw) {
      chartSeries.unshift({
        name: '原始读数',
        values: series.raw || [],
        color: 'rgba(150,158,170,0.75)',
        area: false
      });
    }

    const chartPanel = ui.panel({
      title: '温度曲线',
      sub: '原始读数（细灰线）叠加中位数滤波结果；红色虚线为 ' + th.toFixed(1) + '℃ 报警阈值，红点为超温时刻',
      tag: 'TEMPERATURE / LAST ' + (d.window_hours || 1) + 'H',
      icon: 'trend',
      body: C.line({
        labels: series.categories || [],
        series: chartSeries,
        height: 300,
        threshold: { value: th, label: '报警阈值 ' + th.toFixed(1) + '℃' },
        markers: series.markers || []
      }) + ui.legend([
        { name: '原始读数', color: 'rgba(150,158,170,0.75)' },
        { name: '平滑温度', color: 'var(--accent)' },
        { name: '超温点', color: 'var(--danger)' }
      ])
    });

    /* ---- 设备与链路 ---- */
    const staleText = (st.stale_sec === null || st.stale_sec === undefined)
      ? '--' : st.stale_sec + ' 秒前';
    const devPanel = ui.panel({
      title: '设备与链路',
      sub: '从 USB 传感器到本页的完整数据链路',
      tag: 'DEVICE',
      icon: 'server',
      body:
        row('设备名', esc(dev.name || '冷库1号')) +
        row('串口', esc(dev.port || '/dev/ttyUSB0') + ' @ ' + esc(dev.baud || 9600)) +
        row('采样间隔', esc(dev.interval_sec || 3) + ' 秒') +
        row('滤波方式', '移动中位数（窗口 5 点）') +
        row('数据表', 'temperature_logs') +
        row('最后更新', esc(st.last_ts || '--')) +
        row('数据新鲜度', ui.badge(online ? staleText : '离线', online ? 'ok' : 'danger')) +
        '<div class="panel-sub" style="margin-top:10px">导出时间 ' + esc(d.generated_at || '--') +
        ' · 导出脚本 tools/export_coldchain.py</div>'
    });

    /* ---- 超温事件 ---- */
    const alerts = d.alerts || [];
    const alertPanel = ui.panel({
      title: '超温事件记录',
      sub: '最近 24 小时，按时间倒序',
      tag: 'ALERTS',
      icon: 'bell',
      body: alerts.length
        ? ui.timeline(alerts)
        : '<div class="panel-sub">最近 24 小时没有发生超温事件 👍</div>'
    });

    /* ---- 最近记录 ---- */
    const rows = (d.recent || []).map(r => [
      r.time,
      r.raw === '--' ? '--' : num(r.raw) + ' ℃',
      r.smooth === '--' ? '--' : num(r.smooth) + ' ℃',
      ui.badge(r.status, r.status === '超温' ? 'danger' : 'ok')
    ]);
    const tablePanel = ui.panel({
      title: '最近采集记录',
      sub: '每 3 秒一条，原始值与平滑值同时入库',
      tag: 'RECENT',
      icon: 'database',
      body: rows.length
        ? ui.table(['时间', '原始温度', '平滑温度', '状态'], rows, { raw: true, numFrom: 1 })
        : '<div class="panel-sub">暂无记录</div>'
    });

    /* ---- 底部说明 ---- */
    const note = ui.alert(
      '接入说明：本页数据来自 coldchain/coldchain.db，由 tools/export_coldchain.py 每 3 秒导出一次；' +
      '页面自身每 3 秒重新读取 data/coldchain.json。想换成真实传感器，只需把 ' +
      'coldchain/2_sensor_reader.py 顶部的 USE_MOCK 改成 False 并填好串口号，本页无需任何改动。',
      { tone: 'ok' });

    const style = '<style>' +
      '#cc-root .cc-alarm .alert{font-size:15px;font-weight:700;line-height:1.6;' +
      'padding:15px 20px;border-left-width:5px;animation:cc-pulse 1.8s ease-in-out infinite}' +
      '@keyframes cc-pulse{0%,100%{box-shadow:0 0 0 0 rgba(231,76,60,.42)}' +
      '50%{box-shadow:0 0 0 11px rgba(231,76,60,0)}}' +
      '</style>';

    return style + hero + alarmHtml + kpis + chartPanel +
      '<div class="grid-3">' + devPanel + alertPanel + tablePanel + '</div>' + note;
  }

  /* ---------------------------------------------------------- 注册页面 */
  P.registerPage({
    id: 'coldchain',
    label: '冷链温控预警',
    icon: 'flame',
    render: function (ctx) {
      const d = ctx.data.coldchain || {};
      return '<div id="' + ROOT_ID + '">' + buildBody(d) + '</div>';
    },
    mount: function (root, ctx) {
      // 只在 http(s) 下轮询：file:// 协议浏览器会拦截 fetch
      const isHttp = location.protocol === 'http:' || location.protocol === 'https:';
      if (global.__ccTimer) {
        clearInterval(global.__ccTimer);
        global.__ccTimer = null;
      }
      if (!isHttp) return;

      global.__ccTimer = setInterval(async function () {
        // 已经切到别的页面了就停掉，别白白消耗
        if (P.currentId !== 'coldchain') {
          clearInterval(global.__ccTimer);
          global.__ccTimer = null;
          return;
        }
        try {
          const res = await fetch('data/coldchain.json?t=' + Date.now(), { cache: 'no-store' });
          if (!res.ok) return;
          const fresh = await res.json();
          P.data.coldchain = fresh;
          // 只换内容，不重跑路由 —— 避免每 3 秒把页面滚回顶部
          const box = document.getElementById(ROOT_ID);
          if (box) box.innerHTML = buildBody(fresh);
        } catch (e) {
          /* 网络抖动忽略，下一轮再试 */
        }
      }, REFRESH_MS);
    }
  });

  /* ---------------------------------------------------------- 声明模块状态 */
  P.registerModule({
    id: 'coldchain',
    name: '冷链温控预警',
    owner: '边缘计算组',
    status: 'mock',                 // 现在是模拟数据；接真实传感器后改成 'running'
    detail: 'USB 串口 · 3 秒采样 · SQLite',
    dataFile: 'data/coldchain.json'
  });
})(window);

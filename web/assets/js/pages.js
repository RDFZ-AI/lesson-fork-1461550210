/* ============================================================
   五个页面
   ------------------------------------------------------------
   每个页面都是「一个 render 函数 + 可选 mount（绑定交互）」，
   想加新板块的人只要照抄一个 registerPage，不用碰别人代码。
   ============================================================ */
(function (global) {
  const P = global.Platform;
  const ui = P.ui;
  const C = global.Charts;
  const esc = P.esc;

  // 03 营养已独立成站，总控里这两个页面只做摘要，完整分析跳过去看
  const extLink = function (text) {
    return '<a class="ext-banner ext-slim" href="nutrition/index.html?role=admin">' +
      '<span class="eb-code">03</span><span class="eb-body"><b>' + text + '</b>' +
      '<i>完整分析在独立站点：菜品营养库 / 六维评分明细 / 缺口联动推荐 / 窗口等待</i></span>' +
      '<span class="eb-go">前往营养模块（管理视图）→</span></a>';
  };

  const PALETTE = ['var(--accent)', 'var(--ok)', 'var(--warn)', 'var(--accent2)', 'var(--danger)', '#a78bfa'];

  /* ======================================================= 1. 系统总览 */
  P.registerPage({
    id: 'overview',
    label: '系统总览',
    icon: 'grid',
    render: function (ctx) {
      const d = ctx.data.overview || {};
      const hourly = d.hourly || { categories: [], values: [] };
      const peak = hourly.values.indexOf(Math.max.apply(null, hourly.values || [0]));

      const hero = ui.hero(d.hero);
      const extBanner =
        '<a class="ext-banner" href="nutrition/index.html?role=admin">' +
          '<span class="eb-code">03</span>' +
          '<span class="eb-body">' +
            '<b>学生营养 · 已拆分为独立站点</b>' +
            '<i>菜单营养库 · 六维评分 · 缺口检测 · 窗口联动推荐 —— 12 名学生 / 408 道菜品</i>' +
          '</span>' +
          '<span class="eb-go">进入营养模块（管理视图）→</span>' +
        '</a>';
      const kpis = ui.kpis(d.kpis);

      const hourlyPanel = ui.panel({
        title: '今日就餐人次分布', sub: '按小时统计的进出场人流，用于预判拥堵时段', tag: 'TODAY / HOURLY', icon: 'trend',
        body: C.line({
          labels: hourly.categories, height: 250, width: 620,
          series: [{ name: '就餐人次', values: hourly.values, color: 'var(--accent)' }],
          markers: peak >= 0 ? [{ index: peak, value: hourly.values[peak], label: '峰值 ' + hourly.values[peak] }] : []
        }) + ui.legend([{ name: '就餐人次', color: 'var(--accent)' }, { name: '午高峰', color: 'var(--warn)' }])
      });

      const modulesPanel = ui.panel({
        title: '模块接入状态', sub: '三个业务板块与基础服务的连通情况', tag: 'MODULES', icon: 'plug',
        body: '<div class="modules">' + (d.modules || []).map(ui.moduleRow).join('') + '</div>'
      });

      const fl = (ctx.data.floors && ctx.data.floors.floors) || [];
      const seatTotal = fl.reduce((a, b) => a + b.seats, 0);
      const seatUsed = fl.reduce((a, b) => a + b.occupied, 0);

      const floorBars = (d.floors || []).map(f => {
        const tone = f.usage >= 80 ? 'danger' : f.usage >= 65 ? 'warn' : 'accent';
        return ui.barRow(f.name + ' · 座位占用', f.usage, tone);
      }).join('');

      const floorsPanel = ui.panel({
        title: '楼层承载', sub: '实时座位占用', tag: 'FLOORS', icon: 'layers',
        body: floorBars +
          '<div class="panel-sub" style="margin-top:10px">座位合计 ' + C.fmtInt(seatTotal) + ' · 在座 ' + C.fmtInt(seatUsed) +
          ' · 空余 ' + C.fmtInt(seatTotal - seatUsed) + '<br>占用超过 80% 时建议分流，等待时间会明显上升</div>'
      });

      const alertsPanel = ui.panel({
        title: '实时告警', sub: '按时间倒序，红色为需要立即处理', tag: 'ALERTS', icon: 'bell',
        body: ui.timeline(d.alerts)
      });

      const resPanel = ui.panel({
        title: '系统资源', sub: '采集自本地数据中台', tag: 'SYSTEM', icon: 'cpu',
        body: (d.resources || []).map(r =>
          ui.barRow(r.name, r.value, r.value >= 95 ? 'ok' : r.value >= 65 ? 'warn' : 'danger')).join('')
      });

      const notice = ui.alert(
        '集成说明：三个板块目前均由 data/*.json 提供演示数据。合作方接入真实硬件 / 算法后，' +
        '只需把结果写进对应 JSON（或注册一个数据源函数），本页所有指标、图表、告警会自动更新。',
        { tone: 'ok' });

      return hero + extBanner + kpis +
        '<div class="grid-2">' + hourlyPanel + modulesPanel + '</div>' +
        '<div class="grid-3">' + floorsPanel + alertsPanel + resPanel + '</div>' +
        notice;
    }
  });

  /* ======================================================= 2. 窗口排队参考 */
  P.registerPage({
    id: 'queue',
    label: '窗口排队参考',
    icon: 'users',
    render: function (ctx) {
      const fc = ctx.data.forecast || null;
      const wins = (fc && fc.windows) || [];
      if (!wins.length) {
        return ui.hero({
          eyebrow: 'CONTROL CENTER / QUEUE ESTIMATE',
          title: '窗口排队参考',
          subtitle: '还没有估算数据，先运行 python3 tools/simulate_forecast.py'
        }) + '<div class="empty">data/forecast.json 缺失</div>';
      }

      const SLOT = 2;                       // 11:50 这一格当作「现在」
      const at = function (i) {
        return wins.map(function (w) { return w.points[Math.min(i, w.points.length - 1)]; });
      };
      const cur = at(SLOT);
      const waits = cur.map(function (x) { return x.wait_min; }).sort(function (a, b) { return a - b; });
      const median = waits[Math.floor(waits.length / 2)];
      const fast = waits.filter(function (v) { return v < 3; }).length;
      const mid = waits.filter(function (v) { return v >= 3 && v < 8; }).length;
      const slow = waits.filter(function (v) { return v >= 8; }).length;
      const toneOf = function (lv) {
        return lv === '极拥堵' || lv === '拥堵' ? 'var(--danger)'
          : lv === '一般' ? 'var(--warn)' : 'var(--ok)';
      };
      const fmtWait = function (v) { return v >= 29.9 ? '≥30' : C.fmt(v, 1); };

      const hero = ui.hero({
        eyebrow: 'CONTROL CENTER / QUEUE ESTIMATE',
        title: '窗口排队参考',
        subtitle: '本项目不部署任何现场检测设备，也没有实时排队数据。本页给的是按「窗口菜品结构 + 出餐速度 + 历史点餐量」估算的参考等待，误差较大，只用于分流建议。',
        stats: [
          { label: 'WINDOWS', value: String(wins.length), sub: '营业窗口' },
          { label: 'FASTEST', value: fmtWait(waits[0]) + ' 分', sub: '最快窗口（估算）' },
          { label: 'SLOWEST', value: fmtWait(waits[waits.length - 1]) + ' 分', sub: '最慢窗口（估算）' },
          { label: 'MEDIAN', value: fmtWait(median) + ' 分', sub: '中位数（估算）' }
        ]
      });

      const caveat = ui.alert(
        '⚠ 这不是排队实况。没有摄像头、没有闸机、没有传感器，系统无从知道此刻某个窗口前面站了几个人。' +
        '下面的分钟数是「按这周的点餐记录 + 这个窗口卖什么菜（汤面慢、套餐快）」推出来的参考值：' +
        '用来回答「哪个窗口大概率要等」，不能用来回答「现在几点了要等几分钟」。', { tone: 'warn' });

      const kpis = ui.kpis([
        { icon: 'shield', label: '可直接去', value: String(fast), unit: '个', tone: 'ok', source: '估算 < 3 分钟' },
        { icon: 'clock', label: '要等一会儿', value: String(mid), unit: '个', tone: 'warn', source: '估算 3–8 分钟' },
        { icon: 'alert', label: '明显要等', value: String(slow), unit: '个', tone: 'danger', source: '估算 8 分钟以上' },
        { icon: 'target', label: '中位参考等待', value: fmtWait(median), unit: '分', tone: 'accent', source: '56 个窗口' }
      ]);

      const top = wins.map(function (w, i) { return { w: w, p: cur[i] }; })
        .sort(function (a, b) { return b.p.wait_min - a.p.wait_min; }).slice(0, 14);
      const barsPanel = ui.panel({
        title: '估算等待最久的 14 个窗口', sub: '柱高为参考等待分钟数，颜色只是分档提示', tag: 'SLOWEST', icon: 'trend',
        body: C.bars({
          width: 1180, height: 300,
          items: top.map(function (x) {
            return { label: x.w.id.slice(0, 2) + (x.w.id.split('-')[2] || ''), value: x.p.wait_min, unit: '′', tone: toneOf(x.p.level) };
          })
        }) + ui.legend([
          { name: '快 <3′', color: 'var(--ok)' },
          { name: '中 3–8′', color: 'var(--warn)' },
          { name: '慢 ≥8′', color: 'var(--danger)' }
        ])
      });

      const rows = wins.map(function (w, i) { return { w: w, p: cur[i] }; })
        .sort(function (a, b) { return b.p.wait_min - a.p.wait_min; }).slice(0, 18)
        .map(function (x) {
          const tone = x.p.wait_min >= 8 ? 'danger' : x.p.wait_min >= 3 ? 'warn' : 'ok';
          const lvl = x.p.wait_min >= 8 ? '偏慢' : x.p.wait_min >= 3 ? '一般' : '偏快';
          return [x.w.id, x.w.floor, x.w.name, x.w.meal,
            (x.w.service_sec ? x.w.service_sec.toFixed(1) : '—') + ' 秒/份',
            fmtWait(x.p.wait_min) + ' 分',
            ui.badge(lvl, tone)];
        });
      const tablePanel = ui.panel({
        title: '窗口估算明细', sub: '按参考等待从长到短，只列前 18 个；「出餐速度」由该窗口菜品结构决定，是本页唯一的真实锚点',
        tag: 'ESTIMATE', icon: 'database',
        body: ui.table(['窗口ID', '楼层', '窗口', '餐次', '出餐速度', '参考等待', '分档'], rows, { numFrom: 4, raw: true })
      });

      const slots = wins[0].points.map(function (p) { return p.ts.slice(11, 16); });
      const avgSeries = slots.map(function (_, i) {
        const ps = at(i);
        return ps.reduce(function (a, b) { return a + b.wait_min; }, 0) / ps.length;
      });
      const trendPanel = ui.panel({
        title: '高峰时段参考等待走向', sub: '每 5 分钟一个估算点，取全部窗口平均值 —— 峰值出现在午间 11:50 前后',
        tag: 'ESTIMATE / 30MIN', icon: 'trend',
        body: C.line({
          labels: slots, height: 230, width: 1180,
          series: [{ name: '平均参考等待（分钟）', values: avgSeries, color: 'var(--accent)', area: true }]
        }) + ui.legend([{ name: '平均参考等待（分钟）', color: 'var(--accent)' }])
      });

      const notice = ui.alert(
        '怎么来的：出餐速度取自每个窗口卖什么菜（面档慢、套餐快、水果最快），点餐量取自一卡通流水的高峰分布，' +
        '两者代入 M/M/1 排队公式算出参考等待。换成真实的排队数据时，只要把实测结果写进 data/forecast.json，本页和推荐页都不用改代码。', { tone: 'info' });

      return hero + caveat + kpis + barsPanel + tablePanel + trendPanel + notice;
    }
  });

  /* ======================================================= 3. 楼层分流建议 */
  P.registerPage({
    id: 'floors',
    label: '楼层分流建议',
    icon: 'layers',
    render: function (ctx) {
      const d = ctx.data.floors || {};
      const adv = d.advice || {};

      const advice = '<section class="advice">' +
        '<div class="a-eyebrow">' + icon('target', 12) + ' AI 分流建议 · 实时计算</div>' +
        '<h2>' + esc(adv.title || '') + '</h2>' +
        '<p>' + esc(adv.reason || '') + '</p>' +
        '<div class="a-badges">' + (adv.badges || []).map(b => ui.badge(b, 'ok')).join('') + '</div>' +
        '</section>';

      const share = d.share || [];
      const donutPanel = ui.panel({
        title: '各楼层就餐人数占比', sub: '按最后一次楼层快照统计', tag: 'SHARE', icon: 'pie',
        body: C.donut({
          items: share.map((s, i) => ({ label: s.name, value: s.value, color: PALETTE[i % PALETTE.length] })),
          centerValue: C.fmtInt(share.reduce((a, b) => a + b.value, 0)),
          centerLabel: '在餐总人数', size: 250
        })
      });

      const rows = (d.floors || []).map(f => [
        f.name, f.seats + ' 座', f.occupied, ui.badge(f.usage.toFixed(1) + '%', f.usage >= 80 ? 'danger' : f.usage >= 65 ? 'warn' : 'ok'), f.wait
      ]);
      const statePanel = ui.panel({
        title: '楼层实时状态', sub: '座位使用率 = 在座人数 ÷ 座位数', tag: 'FLOOR STATUS', icon: 'seat',
        body: ui.table(['楼层', '座位数', '在座', '使用率', '等待'], rows, { numFrom: 1, raw: true }) +
          '<div style="margin-top:8px">' + (d.floors || []).map(f =>
            ui.barRow(f.name, f.usage, f.usage >= 80 ? 'danger' : f.usage >= 65 ? 'warn' : 'accent')).join('') + '</div>'
      });

      const flow = d.flow || { categories: [], series: [] };
      const flowPanel = ui.panel({
        title: '三层人流分布（今日）', sub: '堆叠面积图展示各楼层分时就餐人数', tag: 'FLOW / TODAY', icon: 'layers',
        body: C.stacked({
          labels: flow.categories, height: 230, width: 1180,
          series: flow.series.map((s, i) => ({ name: s.name, values: s.values, color: PALETTE[i % PALETTE.length] }))
        }) + ui.legend(flow.series.map((s, i) => ({ name: s.name, color: PALETTE[i % PALETTE.length] })))
      });

      const notice = ui.alert(
        '接口说明：楼层人数由「窗口排队参考 + 座位占用模型」推算，结果写进 data/floors.json，' +
        '建议卡、环形图、状态表会按同一份数据重算，推荐算法也可以换成你们自己的实现。', { tone: 'info' });

      return ui.hero(d.hero) + advice + ui.kpis(d.kpis) +
        '<div class="grid-2">' + donutPanel + statePanel + '</div>' +
        flowPanel + notice;
    }
  });

  /* ======================================================= 4. 营养健康分析 */
  P.registerPage({
    id: 'nutrition',
    label: '营养健康分析',
    icon: 'leaf',
    render: function (ctx) {
      const all = (ctx.data.nutrition && ctx.data.nutrition.students) || [];
      if (!all.length) return ui.hero(null) + '<div class="empty">暂无营养数据</div>';

      const idx = Math.min(P.state.studentIndex || 0, all.length - 1);
      const s = all[idx];

      const hero = ui.hero({
        eyebrow: 'CONTROL CENTER / NUTRITION',
        title: '营养健康分析',
        subtitle: '读取学生餐卡点餐记录，生成六维营养雷达图与家长周报',
        stats: [
          { label: 'STUDENT', value: s.name, sub: s.class_name },
          { label: 'WEEK', value: s.week, sub: '统计周期' },
          { label: 'SCORE', value: s.kpis[3] ? s.kpis[3].value : '--', sub: '综合营养得分' }
        ]
      });

      const picker = '<div class="field">' +
        '<label for="stu">' + icon('user', 13) + ' 选择学生（按学号查询餐卡记录）</label>' +
        '<select id="stu">' + all.map((x, i) =>
          '<option value="' + i + '"' + (i === idx ? ' selected' : '') + '>' + esc(x.label) + '</option>').join('') +
        '</select>' +
        '<span class="kpi-src">卡号 ' + esc(s.card_no) + ' · 学号 ' + esc(s.id) + '</span></div>';

      const radar = s.radar || { axes: [], actual: [] };
      const radarPanel = ui.panel({
        title: '本周营养摄入雷达图', sub: '虚线为推荐标准，实线为本周实际摄入', tag: 'RADAR / WEEK', icon: 'target',
        body: C.radar({
          axes: radar.axes.map((name, i) => ({ label: name, value: radar.actual[i] })),
          baseline: radar.standard || radar.axes.map(() => 100),
          max: 100, size: 300
        })
      });

      const t = s.trend || { categories: [], kcal: [], protein: [] };
      const trendPanel = ui.panel({
        title: '每日热量与蛋白质趋势', sub: '柱为热量，线为蛋白质（已放大 10 倍便于同图比较）', tag: 'TREND / 8D', icon: 'trend',
        body: C.combo({ labels: t.categories, bars: { values: t.kcal }, line: { values: t.protein }, height: 230, width: 620 }) +
          ui.legend([{ name: '热量 kcal', color: 'var(--accent)' }, { name: '蛋白质 ×10 g', color: 'var(--ok)' }])
      });

      const meals = s.meals || [];
      const mealPanel = ui.panel({
        title: '餐次热量构成', sub: '早 / 中 / 晚三餐占比', tag: 'MEAL MIX', icon: 'pie',
        body: C.donut({
          items: meals.map((m, i) => ({ label: m.name, value: m.value, color: PALETTE[i % PALETTE.length] })),
          centerValue: meals.length + ' 餐', centerLabel: '餐次构成', size: 210
        })
      });

      const advicePanel = ui.panel({
        title: '营养师建议', sub: '按六维得分自动生成', tag: 'ADVICE', icon: 'shield',
        body: (s.advice || []).map(a =>
          '<div style="padding:8px 0;border-bottom:1px dashed var(--line)">' +
          '<div style="font-size:13px;color:var(--warn)">' + esc(a.name) + ' · ' + C.fmt(a.score, 1) + ' 分</div>' +
          '<div style="font-size:12px;color:var(--muted);margin-top:3px">' + esc(a.tip) + '</div></div>').join('')
      });

      const recPanel = ui.panel({
        title: '最近点餐记录', sub: '来自餐卡消费流水', tag: 'RECORDS', icon: 'database',
        body: ui.table(['时间', '餐次', '菜品', '热量', '金额'],
          (s.records || []).map(r => [r.time, r.meal, r.dish, r.kcal + ' kcal', r.amount]), { numFrom: 3 })
      });

      const pushPanel = ui.panel({
        title: '家长周报推送', sub: '推送到微信服务号（当前为模拟发送）', tag: 'PUSH', icon: 'send',
        body: '<div class="field">' +
          '<button class="btn primary" data-action="push">' + icon('send', 14) + ' 生成并推送家长微信</button>' +
          '<span class="kpi-src">将生成《' + esc(s.class_name) + ' ' + esc(s.name) + ' · ' + esc(s.week) + ' 营养周报》</span></div>' +
          '<div id="push-result"></div>' +
          '<div style="margin-top:10px;font-size:11.5px;color:var(--dim)">历史推送：' +
          ((s.pushes || []).map(p => esc(p.day) + ' · ' + esc(p.channel) + ' · ' + esc(p.status)).join('　|　') || '暂无') +
          '</div>'
      });

      const notice = ui.alert(
        '接口说明：数据组把每人每日的餐卡明细写进 data/nutrition.json，前端负责聚合与可视化。' +
        '真实推送由后端的微信服务号 / 企业机器人完成，页面只保留按钮与结果位。', { tone: 'info' });

      return hero + extLink('这里是总控里的营养摘要卡，不是完整分析') + picker + ui.kpis(s.kpis) +
        '<div class="grid-2">' + radarPanel + trendPanel + '</div>' +
        '<div class="grid-3">' + mealPanel + advicePanel + pushPanel + '</div>' +
        recPanel + notice;
    },
    mount: function (root, ctx) {
      const sel = root.querySelector('#stu');
      if (sel) sel.addEventListener('change', () => {
        P.state.studentIndex = Number(sel.value);
        ctx.rerender();
      });
      const btn = root.querySelector('[data-action="push"]');
      if (btn) btn.addEventListener('click', () => {
        const all = ctx.data.nutrition.students;
        const s = all[Math.min(P.state.studentIndex || 0, all.length - 1)];
        const box = root.querySelector('#push-result');
        if (box) {
          box.style.marginTop = '12px';
          box.innerHTML = ui.alert('已为「' + s.class_name + ' · ' + s.name + '」生成 ' + s.week +
            ' 营养周报，并推送到家长微信（模拟，不会真的发送）', { ok: true });
        }
        ctx.toast('周报已生成（模拟推送）');
      });
    }
  });

  /* ======================================================= 5. 缺口与推荐 */
  P.registerPage({
    id: 'advice',
    label: '缺口与推荐',
    icon: 'target',
    render: function (ctx) {
      const recDoc = ctx.data.recommend || {};
      const recs = recDoc.students || [];
      const nut = (ctx.data.nutrition && ctx.data.nutrition.students) || [];
      if (!recs.length) {
        return ui.hero({
          eyebrow: 'CONTROL CENTER / NUTRITION → RECOMMEND',
          title: '缺口与推荐',
          subtitle: '把「缺什么」翻译成「去哪吃、等多久」'
        }) + '<div class="empty">暂无推荐数据，先运行 python3 tools/recommend.py</div>';
      }

      const idx = Math.min(P.state.adviceIndex || 0, recs.length - 1);
      const r = recs[idx];
      const s = nut.filter(function (x) { return x.id === r.student.id; })[0] || {};
      const color = function (w) {
        return w <= 3 ? 'var(--ok)' : (w <= 8 ? 'var(--warn)' : 'var(--danger)');
      };
      const lv = function (w) { return w <= 3 ? '通畅' : (w <= 8 ? '一般' : (w <= 15 ? '拥堵' : '极拥堵')); };

      const hero = ui.hero({
        eyebrow: 'CONTROL CENTER / NUTRITION → RECOMMEND',
        title: '缺口与推荐',
        subtitle: '缺口来自一卡通点餐记录，目标窗口来自实时排队预测，中间由营养表连通',
        stats: [
          { label: 'STUDENT', value: r.student.name, sub: r.student.class_name },
          { label: 'MISSING', value: r.gap.dim, sub: '缺 ' + C.fmt(r.gap.amount, 1) + ' ' + r.gap.unit },
          { label: 'GO TO', value: r.target.window_name, sub: r.target.floor + ' · ' + r.target.dish },
          { label: 'WAIT', value: C.fmt(r.wait_min, 1) + ' 分', sub: lv(r.wait_min) }
        ]
      });

      const picker = '<div class="field">' +
        '<label for="rec-stu">' + icon('user', 13) + ' 选择学生（每个人缺的不一样，推荐也不一样）</label>' +
        '<select id="rec-stu">' + recs.map(function (x, i) {
          return '<option value="' + i + '"' + (i === idx ? ' selected' : '') + '>' +
            esc(x.student.class_name + ' · ' + x.student.name) + ' — 缺' + esc(x.gap.dim) + '</option>';
        }).join('') + '</select>' +
        '<span class="kpi-src">餐次 ' + esc(recDoc.meal || '午餐') + ' · 时刻 ' +
        esc(recDoc.now || '--') + ' · 菜单日期 ' + esc(recDoc.day || '--') + '</span></div>';

      const radar = s.radar || { axes: [], actual: [], standard: [] };
      const radarPanel = ui.panel({
        title: '六维营养雷达', sub: '虚线为标准，实线为本周实际', tag: 'RADAR', icon: 'target',
        body: C.radar({
          axes: radar.axes.map(function (name, i) { return { label: name, value: radar.actual[i] }; }),
          baseline: radar.standard || radar.axes.map(function () { return 90; }),
          max: 100, size: 300
        })
      });

      const reasonHtml = (r.reason || []).map(function (t, i) {
        return '<div style="display:flex;gap:10px;padding:9px 0;border-bottom:1px dashed var(--line)">' +
          '<span style="flex:0 0 18px;height:18px;line-height:18px;text-align:center;border-radius:50%;' +
          'background:var(--accent);color:#fff;font-size:11px">' + (i + 1) + '</span>' +
          '<span style="font-size:12.5px;color:var(--text);line-height:1.6">' + esc(t) + '</span></div>';
      }).join('');

      const card = ui.panel({
        title: '这一顿吃什么', sub: '理由链由数据自动生成，不是话术模板', tag: 'RECOMMEND', icon: 'send',
        body: '<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:16px;padding:4px 0 12px">' +
          '<div>' +
          '<div style="font-size:11px;letter-spacing:.14em;color:var(--dim)">GO TO</div>' +
          '<div style="font-size:23px;font-weight:600;margin:4px 0">' + esc(r.target.floor + ' ' + r.target.window_name) + '</div>' +
          '<div style="font-size:15px;color:var(--accent)">' + esc(r.target.dish) + '</div>' +
          '<div style="font-size:11.5px;color:var(--dim);margin-top:6px">窗口编号 ' + esc(r.target.window_id) + '</div>' +
          '</div>' +
          '<div style="text-align:right">' +
          '<div style="font-size:11px;letter-spacing:.14em;color:var(--dim)">预计等待</div>' +
          '<div style="font-size:30px;font-weight:600;color:' + color(r.wait_min) + ';line-height:1.15">' +
          C.fmt(r.wait_min, 1) + '</div>' +
          '<div style="font-size:11px;color:var(--dim)">分钟 · ' + lv(r.wait_min) + '</div>' +
          '</div></div>' + reasonHtml,
        foot: '<span class="kpi-src">综合匹配度 ' + C.fmt((r.score || 0) * 100, 0) + ' 分 · 缺 ' +
          esc(r.gap.dim) + ' ' + C.fmt(r.gap.amount, 1) + ' ' + esc(r.gap.unit) + '</span>'
      });

      const gapRows = (s.gaps || []).slice(0, 6).map(function (g) {
        return [g.dim, C.fmt(g.amount, 1) + ' ' + g.unit,
          C.fmt((g.relative || 0) * 100, 1) + '%',
          (g.over ? '超标' : (g.amount > 0 ? '缺口' : '达标'))];
      });
      const gapPanel = ui.panel({
        title: '缺口明细', sub: '只列没达标的维度，按相对缺口排序，第一项就是推荐依据', tag: 'GAP', icon: 'trend',
        body: ui.table(['维度', '差额', '相对缺口', '状态'], gapRows, { numFrom: 1 })
      });

      const allRows = recs.map(function (x, i) {
        return [x.student.name, x.student.class_name, x.gap.dim,
          x.target.floor + ' ' + x.target.window_name, x.target.dish,
          C.fmt(x.wait_min, 1) + ' 分',
          C.fmt((x.score || 0) * 100, 0)];
      });
      const allPanel = ui.panel({
        title: '全员推荐一览', sub: '12 名学生同一时刻的推荐结果，缺口不同则去处不同', tag: 'ALL STUDENTS', icon: 'grid',
        body: ui.table(['学生', '班级', '首要缺口', '目标窗口', '对应菜品', '等待', '匹配度'], allRows, { numFrom: 5 })
      });

      const notice = ui.alert(
        '数据来源：菜品营养值来自 data/dishes.csv（食谱计算法推算），消费流水为模拟数据，' +
        '窗口等待由 tools/simulate_forecast.py 按 M/M/1 排队模型生成。' +
        '接真实数据时只需替换 web/data/nutrition.json 与 forecast.json，本页无需改动。', { tone: 'info' });

      return hero + extLink('推荐结果的完整版、可交互版在独立站点') +
        picker + '<div class="grid-2">' + card + radarPanel + '</div>' +
        gapPanel + allPanel + notice;
    },
    mount: function (root, ctx) {
      const sel = root.querySelector('#rec-stu');
      if (sel) sel.addEventListener('change', function () {
        P.state.adviceIndex = Number(sel.value);
        ctx.rerender();
      });
    }
  });

  /* ======================================================= 5. 扩展与接入 */
  P.registerPage({
    id: 'extensions',
    label: '扩展与接入',
    icon: 'plug',
    render: function (ctx) {
      const d = ctx.data.extensions || {};
      const intro = d.intro || {};

      const hero = ui.hero({
        eyebrow: 'CONTROL CENTER / EXTEND',
        title: intro.title || '扩展与接入',
        subtitle: intro.subtitle || '',
        stats: [
          { label: 'PAGES', value: P.pages.length + ' 个', sub: '已注册导航页' },
          { label: 'SLOTS', value: (d.slots || []).length + ' 个', sub: '模块槽位' },
          { label: 'CONTRACT', value: 'JSON', sub: '对接方式' }
        ]
      });

      const slots = (d.slots || []).map(s => {
        const filled = s.status !== '空槽位';
        return '<div class="slot ' + (filled ? 'filled' : '') + '">' +
          '<div class="slot-name">' + esc(s.name) +
          ui.badge(filled ? s.status : '空槽位', filled ? 'accent' : 'muted') + '</div>' +
          '<div class="slot-hint">' + esc(s.hint) + '</div>' +
          '<div class="slot-meta">' + esc(s.type) + ' · 负责人：' + esc(s.owner) + '</div></div>';
      }).join('');

      const contract = (d.contract || []).map(c =>
        '<div class="panel">' +
        '<div class="panel-head"><div><div class="panel-title">' + icon('code', 15) + esc(c.title) + '</div></div></div>' +
        '<div class="code">' + c.lines.map(esc).join('\n') + '</div></div>').join('');

      const g = d.genericDemo || {};
      const demo = ui.panel({
        title: g.name || '通用模块示例',
        sub: '这段是通用渲染器跑出来的，只靠 JSON 配置，没有写任何页面代码',
        tag: 'GENERIC / ZERO-CODE', icon: 'plus',
        body: ui.kpis(g.kpis || []) +
          '<div class="panel-sub" style="margin-top:10px">' + esc(g.note || '') + '</div>'
      });

      const sample = '<div class="panel"><div class="panel-head"><div><div class="panel-title">' +
        icon('link', 15) + '两行代码接入（示例）</div></div></div>' +
        '<div class="code">' +
        esc('// 1) 数据源：把你的算法结果直接推给平台\n') +
        esc("Platform.registerDataSource('queue', async () => ({\n") +
        esc('  windows: [...], trend: { categories: [...], series: [...] }\n') +
        esc('}));\n\n') +
        esc('// 2) 新分项目：注册一个自己的导航页\n') +
        esc("Platform.registerPage({\n  id: 'dish-waste', label: '剩菜监测', icon: 'leaf',\n") +
        esc('  render: (ctx) => \'<div class="panel">...我的板块...</div>\'\n});') +
        '</div></div>';

      return hero +
        ui.panel({ title: '模块槽位', sub: '三个分目标各占一个槽位，另外两个空槽位留给后续新分项目', tag: 'SLOTS', icon: 'grid', body: '<div class="slot-grid">' + slots + '</div>' }) +
        demo +
        '<div class="grid-3">' + contract + '</div>' +
        '<div class="grid-2">' + sample +
        ui.panel({
          title: '扩展规则（给合作方）', sub: '三条约定，保证各干各的也能拼起来', tag: 'RULES', icon: 'shield',
          body: '<div style="font-size:12.5px;color:var(--muted);line-height:2">' +
            '① 只改自己的文件：data/&lt;模块&gt;.json 或 assets/js/modules/&lt;模块&gt;.js，不要动别人的页面<br>' +
            '② 数据结构对齐 docs/INTERFACE.md 里的字段表，字段名不要自创<br>' +
            '③ 时间统一用 <b style="color:var(--text)">YYYY-MM-DD HH:MM</b>，数值统一为数字类型（不要写 "23 人"）<br>' +
            '④ 新增页面必须 registerPage 注册，否则导航里不会出现' +
            '</div>'
        }) + '</div>';
    }
  });

  /* ============================================== 通用模块页（零代码扩展） */
  // 当 data/extensions.json 里出现通用模块时，自动生成页面，无需写代码
  P.buildGenericPages = function () {
    const ext = P.data.extensions || {};
    (ext.slots || []).forEach(function (slot) {
      if (slot.status !== '空槽位' || P.getPage(slot.id)) return;
      const g = ext.genericDemo || {};
      P.registerPage({
        id: slot.id,
        label: slot.name,
        icon: 'plus',
        generic: true,
        render: function () {
          return ui.hero({
            eyebrow: 'CONTROL CENTER / ' + String(slot.id).toUpperCase(),
            title: slot.name,
            subtitle: slot.hint || '等待认领：在 data/extensions.json 里填入配置即可上线',
            stats: [
              { label: 'STATUS', value: slot.status, sub: slot.type },
              { label: 'OWNER', value: slot.owner, sub: '负责人' },
              { label: 'DATA', value: 'JSON', sub: '对接方式' }
            ]
          }) +
            ui.panel({
              title: '占位内容（示例数据）', sub: '把下面的结构换成你的真实数据即可',
              tag: 'PLACEHOLDER', icon: 'plus',
              body: ui.kpis(g.kpis || []) +
                '<div class="panel-sub" style="margin-top:10px">' + esc(g.note || '') + '</div>'
            }) +
            ui.alert('这个页面是通用渲染器自动生成的：在 data/extensions.json 里把该槽位的 status 改成「已接入」并补充字段，就能显示真实内容。');
        }
      });
    });
  };
})(window);

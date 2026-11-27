/* ============================================================
   03 · 学生营养（独立站）
   数据：data.js 里的 window.__NUTRI__（nutrition / recommend / forecast / dishes）
   图表：../assets/js/charts.js（纯手写 SVG，无第三方依赖）
   ============================================================ */
(function () {
  'use strict';

  const D = window.__NUTRI__ || {};
  const N = D.nutrition || { students: [] };
  const R = D.recommend || { students: [] };
  const F = { generated_at: (D.recommend || {}).generated_at };
  const DISH = D.dishes || [];
  const STUDENTS = N.students || [];
  const RECS = R.students || [];

  const esc = function (s) {
    return String(s === null || s === undefined ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  };
  const fmt = function (v, d) {
    const n = Number(v);
    if (!isFinite(n)) return '--';
    return n.toFixed(d === undefined ? 0 : d).replace(/\.0+$/, '');
  };

  /* 学生 ↔ 推荐按 id 对齐；排序按综合分从高到低 */
  const byScore = STUDENTS.slice().sort(function (a, b) { return b.score - a.score; });
  const recById = {};
  RECS.forEach(function (r) { recById[r.student.id] = r; });

  const HASH_TAB = (location.hash || '').replace('#', '');

  /* ---- 角色与登录态 ------------------------------------------------
     学生视图（默认）：必须先登录，只看得到自己的数据
     管理视图：总控平台跳转时带 ?role=admin，可看全员与全员报表
  ------------------------------------------------------------------ */
  const IS_ADMIN = /[?&]role=admin/.test(location.search) || HASH_TAB === 'admin';
  const LOCKED = !IS_ADMIN;
  const SESS_KEY = 'nutri.session.v1';
  const DEMO_PASS = '123456';
  function readSession() {
    try { return JSON.parse(localStorage.getItem(SESS_KEY) || 'null'); } catch (e) { return null; }
  }
  function writeSession(v) {
    try { v ? localStorage.setItem(SESS_KEY, JSON.stringify(v)) : localStorage.removeItem(SESS_KEY); } catch (e) {}
  }
  let SESSION = IS_ADMIN ? null : readSession();
  const ADMIN_FLAG = 'nutri.fromAdmin';
  const bindBackAdmin = function (root) {
    const b = root.querySelector('#btn-back-admin');
    if (b) b.onclick = function () {
      try { sessionStorage.removeItem(ADMIN_FLAG); } catch (e) {}
      location.href = location.pathname + '?role=admin' + (location.hash || '');
    };
  };
  const findStu = function (id) {
    return STUDENTS.filter(function (x) { return x.id === id || x.card_no === id; })[0] || null;
  };
  if (SESSION && !findStu(SESSION.id)) SESSION = null;
  /* 演示用：?demo=S2023001 可直接以某学生身份进入（省得每次输密码） */
  const DEMO_AS = (location.search.match(/[?&]demo=([^&]+)/) || [])[1];
  if (!IS_ADMIN && DEMO_AS) {
    const _u = findStu(decodeURIComponent(DEMO_AS));
    if (_u) SESSION = { id: _u.id, name: _u.name, ts: Date.now(), demo: true };
  }

  /* ------------------------------------------------------------ 公共块 */
  function hero(tag, title, desc, stats) {
    return '<section class="hero">' +
      '<div><span class="tag">' + esc(tag) + '</span><h1>' + esc(title) + '</h1><p>' + desc + '</p></div>' +
      '<div class="stats">' + stats.map(function (s) {
        return '<div class="stat"><div class="k">' + esc(s.k) + '</div>' +
          '<div class="v">' + esc(s.v) + (s.u ? '<small>' + esc(s.u) + '</small>' : '') + '</div></div>';
      }).join('') + '</div></section>';
  }

  function kpi(k, v, unit, sub, tone) {
    return '<div class="kpi ' + (tone || '') + '"><div class="k">' + icon(k.icon, 14) + esc(k.label) + '</div>' +
      '<div class="v">' + esc(v) + (unit ? '<small>' + esc(unit) + '</small>' : '') + '</div>' +
      (sub ? '<div class="s">' + esc(sub) + '</div>' : '') + '</div>';
  }

  function avg(arr) {
    if (!arr.length) return 0;
    return arr.reduce(function (a, b) { return a + b; }, 0) / arr.length;
  }

  /* --------------------------------------------------- 视图 1：缺口与推荐 */
  function viewRecommend() {
    const s = STUDENTS.filter(function (x) { return x.id === state.stu; })[0] || byScore[0];
    const rec = s ? recById[s.id] : null;
    const top = s && s.gaps && s.gaps.length ? s.gaps[0] : null;

    const heroStats = [
      { k: 'STUDENT', v: s ? s.name : '--', u: s ? s.class_name : '' },
      { k: 'MISSING', v: top ? top.dim : '已达标', u: top ? '缺 ' + fmt(top.amount, 0) + top.unit : '' },
      { k: 'GO TO', v: rec ? rec.target.window_name : '--', u: rec ? rec.target.floor : '' },
      { k: 'WAIT', v: rec ? fmt(rec.wait_min, 1) : '--', u: '分钟' }
    ];

    const pool = LOCKED ? (s ? [s] : []) : byScore;
    const options = pool.map(function (x) {
      return '<option value="' + esc(x.id) + '"' + (x.id === state.stu ? ' selected' : '') + '>' +
        esc(x.class_name) + ' · ' + esc(x.name) + ' — 缺' + esc(x.gaps && x.gaps[0] ? x.gaps[0].dim : '无') + '</option>';
    }).join('');

    const chain = rec ? rec.reason.map(function (t, i) {
      return '<li data-i="' + (i + 1) + '">' + esc(t) + '</li>';
    }).join('') : '<li data-i="1">该生六维全部达标，本周不需要额外推荐</li>';

    const radar = s ? Charts.radar({
      axes: s.radar.axes.map(function (a, i) { return { label: a, value: s.radar.actual[i] }; }),
      baseline: s.radar.standard, max: 100, size: 300
    }) : '';

    const gapRows = (s ? s.gaps : []).map(function (g) {
      return '<tr><td>' + esc(g.dim) + '</td><td class="num">' + fmt(g.amount, 1) + ' ' + esc(g.unit) + '</td>' +
        '<td class="num">' + fmt(g.relative * 100, 1) + '%</td><td><span class="badge bad">缺口</span></td></tr>';
    }).join('') || '<tr><td colspan="4" class="muted">六维全部达标</td></tr>';

    const allRows = RECS.map(function (r) {
      const on = r.student.id === state.stu;
      return '<tr' + (on ? ' style="background:rgba(52,211,153,0.08)"' : '') + '>' +
        '<td>' + esc(r.student.name) + '</td><td class="dim">' + esc(r.student.class_name) + '</td>' +
        '<td>' + esc(r.gap.dim) + '</td><td>' + esc(r.target.window_id) + '</td>' +
        '<td>' + esc(r.target.dish) + '</td>' +
        '<td class="num">' + fmt(r.wait_min, 1) + ' 分</td>' +
        '<td class="num">' + fmt(r.score * 100, 0) + '</td></tr>';
    }).join('');

    return hero('Nutrient Gap → Recommend', '缺口与推荐',
      '缺口来自一卡通点餐记录（六维评分），目标窗口来自实时排队预测，中间由营养表连通 —— ' +
      '每一句推荐都能倒查回「哪个维度缺多少 → 哪道菜补得上 → 那个窗口要等多久」。', heroStats) +

      '<div class="grid c2">' +
        '<div class="card pick">' +
          '<h2>' + icon('target', 15) + '这一顿吃什么<span class="right">RECOMMEND</span></h2>' +
          '<p class="hint">推荐由缺口排序 + 窗口等待 + 个人口味共同生成，不是随机模板</p>' +
          '<div class="who"><select id="stu-select">' + options + '</select>' +
            '<span class="ctx">下次用餐：' + esc(R.day || '') + ' ' + esc(R.meal || '') +
            ' · 基准时刻 ' + esc(R.now || '') + '</span></div>' +
          (rec ? (
            '<div class="headline">' +
              '<div><div class="go">' + esc(rec.target.floor) + ' ' + esc(rec.target.window_name) + '</div>' +
                '<div class="dish">' + esc(rec.target.dish) + '</div>' +
                '<div class="wid">窗口编号 ' + esc(rec.target.window_id) + ' · 匹配度 ' + fmt(rec.score * 100, 0) + '</div></div>' +
              '<div class="wait"><b>' + fmt(rec.wait_min, 1) + '</b><span>预计等待（分钟）</span></div>' +
            '</div>' +
            '<ul class="chain">' + chain + '</ul>'
          ) : '<p class="muted">该生暂无推荐</p>') +
        '</div>' +

        '<div class="card">' +
          '<h2>' + icon('pie', 15) + '六维营养雷达<span class="right">RADAR</span></h2>' +
          '<p class="hint">虚线为满分基准，实线为本周实际得分</p>' + radar +
        '</div>' +
      '</div>' +

      '<div class="grid c2 mt">' +
        '<div class="card tight">' +
          '<h2>' + icon('alert', 15) + '缺口明细<span class="right">GAP</span></h2>' +
          '<p class="hint">只列未达标的维度，按相对缺口从大到小</p>' +
          '<table><thead><tr><th>维度</th><th class="num">差额</th><th class="num">相对缺口</th><th>状态</th></tr></thead>' +
          '<tbody>' + gapRows + '</tbody></table>' +
          '<div class="note">综合得分 <b>' + fmt(s ? s.score : 0, 1) + '</b> 分（' +
            (s ? esc(s.grade_letter) : '--') + ' 级，年级排名 ' + (s ? esc(s.rank) : '--') + '），' +
            '本周有数据天数 <b>' + (s ? s.days_with_data : 0) + '</b> 天。缺勤日不计入评分，避免把「没吃饭」算成缺营养。</div>' +
          '<div style="margin-top:14px"><div class="dim" style="font-size:11px;letter-spacing:1.4px;margin-bottom:6px">营养师建议</div>' +
            ((s && s.advice) || []).map(function (a) {
              return '<div style="padding:7px 0;border-top:1px dashed rgba(120,170,255,0.12);font-size:12.5px">' +
                '<span class="badge">' + esc(a.name) + ' ' + fmt(a.score, 0) + ' 分</span> ' +
                '<span class="muted">' + esc(a.tip) + '</span></div>';
            }).join('') + '</div>' +
        '</div>' +

        (LOCKED
          ? '<div class="card tight">' +
              '<h2>' + icon('shield', 15) + '隐私说明<span class="right">PRIVACY</span></h2>' +
              '<p class="hint">登录后你只能看到自己的记录</p>' +
              '<div class="note">其他同学的得分、缺口与推荐不会出现在你的界面上。' +
              '想看全班情况，请让老师从总控平台进入管理视图。</div>' +
              '<div style="margin-top:14px"><button class="btn" id="go-report">' +
              icon('book', 15) + ' 生成我的营养周报 →</button></div>' +
            '</div>'
          : '<div class="card tight">' +
              '<h2>' + icon('users', 15) + '全员推荐一览<span class="right">ALL STUDENTS</span></h2>' +
              '<p class="hint">' + RECS.length + ' 名学生，缺口不同则去处不同</p>' +
              '<div class="table-wrap"><table><thead><tr><th>学生</th><th>班级</th><th>首要缺口</th>' +
              '<th>目标窗口</th><th>对应菜品</th><th class="num">等待</th><th class="num">匹配度</th></tr></thead>' +
              '<tbody>' + allRows + '</tbody></table></div>' +
            '</div>') +
      '</div>' +

      '<div class="note"><b>口径说明：</b>菜品营养值来自 <code>data/dishes.csv</code>（食谱计算法，非实验室检测）；' +
      '消费流水为模拟数据（<code>tools/simulate_traffic.py</code>）；窗口等待为 M/M/1 排队模型推算（<code>tools/simulate_forecast.py</code>）。' +
      '接真实数据时只需替换 <code>web/data/nutrition.json</code> 与 <code>web/data/recommend.json</code>，本页无需改代码。</div>';
  }

  /* --------------------------------------------------- 视图 2：六维营养 */
  function viewPersonal() {
    const s = STUDENTS.filter(function (x) { return x.id === state.stu; })[0] || byScore[0];
    const VIS = LOCKED ? (s ? [s] : []) : STUDENTS;
    const n = VIS.length;
    const pass = VIS.filter(function (x) { return x.grade_letter === 'A' || x.grade_letter === 'B'; }).length;
    const dimCount = {};
    VIS.forEach(function (x) {
      (x.gaps || []).forEach(function (g) { dimCount[g.dim] = (dimCount[g.dim] || 0) + 1; });
    });
    const worst = Object.keys(dimCount).sort(function (a, b) { return dimCount[b] - dimCount[a]; })[0] || '无';

    const axisAvg = (s ? s.radar.axes : []).map(function (a, i) { return avg(VIS.map(function (x) { return x.radar.actual[i]; })); });
    const avgRadar = s ? Charts.radar({
      axes: s.radar.axes.map(function (a, i) { return { label: a, value: axisAvg[i] }; }),
      baseline: s.radar.standard, max: 100, size: 300
    }) : '';

    const options = byScore.map(function (x) {
      return '<option value="' + esc(x.id) + '"' + (x.id === state.stu ? ' selected' : '') + '>' +
        esc(x.class_name) + ' · ' + esc(x.name) + ' — ' + fmt(x.score, 1) + ' 分</option>';
    }).join('');

    const barItems = byScore.map(function (x) {
      const t = x.score >= 85 ? 'var(--ok)' : x.score >= 70 ? 'var(--accent2)' : x.score >= 60 ? 'var(--warn)' : 'var(--danger)';
      return { label: x.name, value: x.score, unit: '分', tone: t };
    });

    const trend = s ? Charts.line({
      labels: s.trend.categories, height: 230, width: 620,
      series: [{ name: '热量 kcal', values: s.trend.kcal, color: 'var(--accent2)', area: true }]
    }) : '';

    const protTrend = s ? Charts.line({
      labels: s.trend.categories, height: 230, width: 620,
      series: [{ name: '蛋白质 g', values: s.trend.protein, color: 'var(--ok)' }]
    }) : '';

    const rows = byScore.map(function (x) {
      const v = x.radar.actual;
      return '<tr><td>' + esc(x.name) + '</td><td class="dim">' + esc(x.class_name) + '</td>' +
        v.map(function (val, i) { return '<td class="num">' + fmt(val, 0) + '</td>'; }).join('') +
        '<td class="num"><b>' + fmt(x.score, 1) + '</b></td>' +
        '<td><span class="grade ' + esc(x.grade_letter) + '">' + esc(x.grade_letter) + '</span></td></tr>';
    }).join('');

    return hero('Nutrition Scoring', '六维营养分析',
      '按 DRI（中国居民膳食营养素参考摄入量）与餐次折算（早 25% / 午 35% / 晚 35% / 其他 5%）逐日打分，' +
      '再按 能量 .25 / 蛋白质 .25 / 脂肪 .15 / 碳水 .10 / 膳食纤维 .10 / 维生素矿物质 .15 加权。',
      [{ k: 'VIS', v: String(n), u: '人' }, { k: 'AVG SCORE', v: fmt(avg(VIS.map(function (x) { return x.score; })), 1), u: '分' },
       { k: 'B 级以上', v: String(pass), u: '人' }, { k: 'WEEK', v: (N.meta && N.meta.week) || 'W48', u: '' }]) +

      '<div class="grid c4">' +
        kpi({ icon: 'target', label: LOCKED ? '我的综合得分' : '全员平均分' }, fmt(avg(VIS.map(function (x) { return x.score; })), 1), '分',
          n + ' 人中位数 ' + fmt(VIS.map(function (x) { return x.score; }).sort(function (a, b) { return a - b; })[Math.floor(n / 2)], 1), 'ok') +
        kpi({ icon: 'alert', label: LOCKED ? '我最大的缺口' : '最普遍的缺口' }, worst, '', n ? (dimCount[worst] || 0) + ' / ' + n + ' 人存在' : '', 'warn') +
        kpi({ icon: 'flame', label: '日均热量中位数' },
          fmt(avg(VIS.map(function (x) { return x.intake_avg ? x.intake_avg.kcal || 0 : 0; })), 0), 'kcal', '目标 1800–2500 kcal', 'bad') +
        kpi({ icon: 'shield', label: '数据完整率' },
          fmt(avg(VIS.map(function (x) { return (x.days_with_data || 0) / 5 * 100; })), 0) + '%', '', '5 个自然日的口径', '') +
      '</div>' +

      '<div class="grid c2 mt">' +
        '<div class="card">' +
          '<h2>' + icon('trend', 15) + '每周综合得分<span class="right">SCORE / STUDENT</span></h2>' +
          '<p class="hint">A ≥ 85 · B 70–84 · C 60–69 · D &lt; 60</p>' +
          Charts.bars({ items: barItems, width: 640, height: 250 }) +
        '</div>' +
        '<div class="card">' +
          '<h2>' + icon('pie', 15) + '全员六维均值<span class="right">AVERAGE</span></h2>' +
          '<p class="hint">全部学生日摄入再评分的平均，用于看食堂整体的结构性短板</p>' + avgRadar +
        '</div>' +
      '</div>' +

      '<div class="card mt">' +
        '<h2>' + icon('user', 15) + '单人明细<span class="right">INDIVIDUAL</span></h2>' +
        '<p class="hint">选一个人，看他的每日热量与蛋白质曲线</p>' +
        '<div class="who row" style="margin-bottom:12px"><select id="stu-select">' + options + '</select></div>' +
        '<div class="grid c2">' +
          '<div>' + trend + '<div class="dim" style="font-size:11.5px;margin-top:6px">每日总热量（kcal）</div></div>' +
          '<div>' + protTrend + '<div class="dim" style="font-size:11.5px;margin-top:6px">每日总蛋白质（g）</div></div>' +
        '</div>' +
      '</div>' +

      '<div class="card tight mt">' +
        '<h2>' + icon('grid', 15) + '全员六维得分表<span class="right">MATRIX</span></h2>' +
        '<p class="hint">列依次为 能量 / 蛋白质 / 脂肪 / 碳水化合物 / 膳食纤维 / 维生素矿物质</p>' +
        '<div class="table-wrap"><table><thead><tr><th>学生</th><th>班级</th>' +
        (s ? s.radar.axes.map(function (a) { return '<th class="num">' + esc(a) + '</th>'; }).join('') : '') +
        '<th class="num">总分</th><th>等级</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '</div>' +

      '<div class="note"><b>评分规则：</b>能量按 [0.9, 1.1] 区间达标（区间外每偏离 1 扣 200 分）；' +
      '蛋白质 / 纤维 / 维矿按达成率折算（≥90% 满分，否则线性）；脂肪与碳水按供能比扣分（每偏离 1 个百分点扣 4 分）。' +
      '完整口径见 <code>docs/营养评分规则.md</code>。</div>';
  }

  /* --------------------------------------------------- （旧）窗口等待已移出本模块 */
  function viewLibrary() {
    const q = state.q.trim();
    const hit = q ? DISH.filter(function (d) {
      return d.d.indexOf(q) >= 0 || d.c.indexOf(q) >= 0;
    }) : DISH;
    const shown = hit.slice(0, 120);
    const rows = shown.map(function (d) {
      const conf = d.s.indexOf('高') >= 0 ? '<span class="badge ok">高</span>'
        : d.s.indexOf('中') >= 0 ? '<span class="badge warn">中</span>' : '<span class="badge bad">低</span>';
      return '<tr><td>' + esc(d.d) + '</td><td class="dim">' + esc(d.c) + '</td>' +
        '<td class="num">' + fmt(d.g, 0) + '</td><td class="num">' + fmt(d.k, 0) + '</td>' +
        '<td class="num">' + fmt(d.p, 1) + '</td><td class="num">' + fmt(d.f, 1) + '</td>' +
        '<td class="num">' + fmt(d.ch, 1) + '</td><td class="num">' + fmt(d.fb, 1) + '</td>' +
        '<td class="num">' + d.w + '</td><td>' + conf + '</td></tr>';
    }).join('');

    const cats = {};
    DISH.forEach(function (d) { cats[d.c] = (cats[d.c] || 0) + 1; });
    const catItems = Object.keys(cats).sort(function (a, b) { return cats[b] - cats[a]; })
      .map(function (c) { return { label: c, value: cats[c], tone: 'var(--accent)' }; });

    return hero('Nutrition Table', '菜品营养库',
      '408 道菜品按「配料拆解 + 烹调系数」推算，每份给出热量与四大营养素。' +
      '营养值不是实验室检测，是按中国食物成分表第 6 版口径算出来的，置信度标在最后一列。',
      [{ k: 'DISHES', v: String(DISH.length), u: '道' }, { k: 'WINDOWS', v: '56', u: '个窗口' },
       { k: '高置信', v: String(DISH.filter(function (d) { return d.s.indexOf('高') >= 0; }).length), u: '道' },
       { k: '单位', v: '每份', u: '非每 100g' }]) +

      '<div class="grid c2">' +
        '<div class="card">' +
          '<h2>' + icon('leaf', 15) + '按类别分布<span class="right">BY CATEGORY</span></h2>' +
          '<p class="hint">排序后能看出食堂的菜品结构（荤菜 / 素菜 / 主食 / 面点 …）</p>' +
          Charts.bars({ items: catItems, width: 560, height: 260 }) +
        '</div>' +
        '<div class="card">' +
          '<h2>' + icon('info', 15) + '怎么算出来的<span class="right">METHOD</span></h2>' +
          '<p class="hint">三道门槛决定置信度，避免拍脑袋</p>' +
          '<table><tbody>' +
          '<tr><td><span class="badge ok">高</span></td><td>手工写了配料表与烹调方式（如 麻婆豆腐 = 南豆腐 72g + 猪瘦肉 8g + 植物油 10g + 豆瓣 6g + 淀粉 4g）</td></tr>' +
          '<tr><td><span class="badge warn">中</span></td><td>从菜名识别主料 + 同类烹调系数（清炒 / 红烧 / 油炸 / 清蒸 …）</td></tr>' +
          '<tr><td><span class="badge bad">低</span></td><td>主料未识别，只能按素菜模板估算 —— 目前 0 道</td></tr>' +
          '</tbody></table>' +
          '<div class="note" style="margin-top:12px">份量是每份可食部克数，不是每 100g。' +
          '烹调油按《学生餐营养指南》WS/T 554 控制在一日 ≤30g 的量级，所以本表的脂肪供能比约 41%，接近真实中式热菜。</div>' +
        '</div>' +
      '</div>' +

      '<div class="card tight mt">' +
        '<div class="row between" style="margin-bottom:10px">' +
          '<h2 style="margin:0">' + icon('database', 15) + '明细（每份）<span class="right">' + hit.length + ' 道匹配</span></h2>' +
          '<label class="search">' + icon('search', 14) +
          '<input id="dish-q" type="search" placeholder="搜菜名或类别，如 豆腐 / 素菜" value="' + esc(q) + '"></label>' +
        '</div>' +
        '<div class="table-wrap"><table><thead><tr><th>菜品</th><th>类别</th><th class="num">份量 g</th>' +
        '<th class="num">热量 kcal</th><th class="num">蛋白 g</th><th class="num">脂肪 g</th>' +
        '<th class="num">碳水 g</th><th class="num">纤维 g</th><th class="num">窗口数</th><th>置信度</th></tr></thead>' +
        '<tbody>' + rows + '</tbody></table></div>' +
        (hit.length > shown.length ? '<p class="dim" style="font-size:12px;margin-top:8px">只显示前 ' +
          shown.length + ' 条，输入关键词可继续筛选。</p>' : '') +
      '</div>';
  }


  /* --------------------------------------------------- 视图 3：营养周报 */
  const DIM2ADV = function (dim) {
    if (!dim) return '';
    if (/^维生素|^钙|^铁|^锌/.test(dim)) return '维生素矿物质';
    return dim;
  };

  function reportSheet(s) {
    if (!s) return '<div class="empty">没有学生数据</div>';
    const rec = recById[s.id] || null;
    const tipBy = {};
    ((s.advice) || []).forEach(function (a) { tipBy[a.name] = a.tip; });
    const tone = s.score >= 85 ? 'ok' : s.score >= 70 ? 'mid' : s.score >= 60 ? 'low' : 'bad';

    const rows6 = s.radar.axes.map(function (a, i) {
      const v = s.radar.actual[i];
      const st = v >= 85 ? '达标' : v >= 70 ? '接近' : v >= 60 ? '偏低' : '不足';
      return '<tr><td>' + esc(a) + '</td><td class="num">' + fmt(v, 0) + '</td>' +
        '<td><span class="rs ' + (v >= 85 ? 'ok' : v >= 70 ? 'mid' : v >= 60 ? 'low' : 'bad') + '">' + st + '</span></td></tr>';
    }).join('');

    const SHORT = { '维生素矿物质': '维矿', '碳水化合物': '碳水', '膳食纤维': '纤维' };
    const radar = Charts.radar({
      axes: s.radar.axes.map(function (a, i) { return { label: SHORT[a] || a, value: s.radar.actual[i] }; }),
      baseline: s.radar.standard, max: 100, size: 268
    });

    const cats = (s.trend && s.trend.categories) || [];
    const dayRows = cats.map(function (d, i) {
      return '<tr><td>' + esc(d) + '</td><td class="num">' + fmt(s.trend.kcal[i], 0) + '</td>' +
        '<td class="num">' + fmt(s.trend.protein[i], 0) + '</td></tr>';
    }).join('');

    const gaps = (s.gaps || []).slice(0, 3);
    const gapRows = gaps.length ? gaps.map(function (g) {
      const FB = { '钙': '每天一份奶或豆制品，再配一份深色蔬菜',
                   '铁': '红肉、动物肝脏一周两次，配点维C',
                   '锌': '贝类、坚果、瘦牛肉换着吃',
                   '维生素C': '每餐一份新鲜蔬菜，饭后加个水果',
                   '能量': '三餐别省，主食吃够' };
      const tip = tipBy[g.dim] || tipBy[DIM2ADV(g.dim)] || FB[g.dim] || '按下方推荐菜品补足';
      return '<tr><td>' + esc(g.dim) + '</td><td class="num">' + fmt(g.amount, 1) + ' ' + esc(g.unit) + '</td>' +
        '<td class="num">' + fmt(g.relative * 100, 0) + '%</td><td>' + esc(tip) + '</td></tr>';
    }).join('') : '<tr><td colspan="4">六维全部达标，保持现在的吃法即可</td></tr>';

    const recLine = rec
      ? '<b>' + esc(rec.target.floor) + ' ' + esc(rec.target.window_name) + ' · ' + esc(rec.target.dish) + '</b>' +
        '<br><span class="r-soft">为什么是它：' + esc(rec.reason.slice(0, 2).join('；')) + '。</span>'
      : '<span class="r-soft">本周六维全部达标，无需额外推荐。</span>';

    const verdict = s.score >= 85
      ? '本周营养状况良好，六维基本达标，继续保持这个搭配。'
      : s.score >= 70
        ? '本周总体尚可，' + (gaps[0] ? '主要是' + gaps[0].dim + '没跟上' : '个别维度仍有欠缺') + '，按下面两条建议补一周就能明显改善。'
        : s.score >= 60
          ? '本周营养摄入偏弱，' + (gaps[0] ? gaps[0].dim + '缺口最明显' : '多个维度不达标') + '，建议优先把固定搭配吃完整：一份主食 + 一份荤菜 + 一份深色蔬菜。'
          : '本周营养摄入明显不足，' + (gaps[0] ? gaps[0].dim + '严重缺口' : '多数维度不达标') + '。如果是饭菜不合口味或吃得太赶，建议先保证每餐吃到主食和一份蛋白质。';

    return '<section class="report">' +
      '<div class="r-head">' +
        '<div class="r-brand">人大附中 · 智慧食堂</div>' +
        '<div class="r-title">学生营养周报</div>' +
        '<div class="r-meta">' +
          '<span>姓名 <b>' + esc(s.name) + '</b></span>' +
          '<span>班级 <b>' + esc(s.class_name) + '</b></span>' +
          '<span>学号 <b>' + esc(s.id) + '</b></span>' +
          '<span>周期 <b>' + esc((N.meta && N.meta.week) || '2026-W48') + '（11/23–11/27）</b></span>' +
        '</div>' +
      '</div>' +

      '<div class="r-score ' + tone + '">' +
        '<div class="r-num">' + fmt(s.score, 1) + '</div>' +
        '<div class="r-lv"><b>' + esc(s.grade_letter || '--') + ' 级</b>' +
          '<span>年级排名 ' + esc(s.rank || '--') + ' / ' + STUDENTS.length + '</span></div>' +
        '<div class="r-sum">本周记录 <b>' + (s.days_with_data || 0) + '</b> 天用餐，' +
          '六维加权综合得分 <b>' + fmt(s.score, 1) + '</b> 分。' + verdict + '</div>' +
      '</div>' +

      '<h3>一、六维得分</h3>' +
      '<div class="r-two">' +
        '<table class="r-tb"><thead><tr><th>维度</th><th class="num">得分</th><th>状态</th></tr></thead>' +
        '<tbody>' + rows6 + '</tbody></table>' +
        '<div class="r-chart">' + radar + '</div>' +
      '</div>' +

      '<h3>二、每日摄入</h3>' +
      '<table class="r-tb"><thead><tr><th>日期</th><th class="num">热量 kcal</th><th class="num">蛋白质 g</th></tr></thead>' +
      '<tbody>' + dayRows + '</tbody></table>' +

      '<h3>三、营养缺口与补法</h3>' +
      '<table class="r-tb"><thead><tr><th>缺口维度</th><th class="num">差额</th><th class="num">占目标</th><th>怎么补</th></tr></thead>' +
      '<tbody>' + gapRows + '</tbody></table>' +

      '<h3>四、下一餐推荐</h3>' +
      '<p class="r-p">' + recLine + '</p>' +

      '<h3>五、给家长的话</h3>' +
      '<p class="r-p">' + esc(verdict) + '食堂这边每周会按缺口推荐窗口，孩子只要跟着走就能吃到相对合适的菜。' +
      '如果家里也在管，建议晚餐和周末把缺的那一类补上，一周就能看出差别。</p>' +

      '<div class="r-foot">' +
        '数据口径：用餐记录来自一卡通消费流水；营养值按配料拆解 + 烹调系数推算（非实验室检测）；' +
        '六维评分依据《中国居民膳食营养素参考摄入量（2023 版）》与餐次折算（早 25% / 午 35% / 晚 35% / 其他 5%）。' +
        '本报表仅向学生本人与家长开放。' +
      '</div>' +
    '</section>';
  }

  const REPORT_CSS = 'body{font-family:-apple-system,"PingFang SC",Arial,sans-serif;background:#fff;color:#111;margin:0;padding:28px}' +
    '.r-head{border-bottom:2px solid #111;padding-bottom:12px;margin-bottom:18px}' +
    '.r-brand{font-size:12px;letter-spacing:.2em;color:#666}' +
    '.r-title{font-size:26px;font-weight:700;margin:6px 0 10px}' +
    '.r-meta{display:flex;gap:22px;font-size:12.5px;color:#444;flex-wrap:wrap}' +
    '.r-meta b{color:#111}' +
    '.r-score{display:flex;align-items:center;gap:20px;border:1px solid #ddd;border-radius:10px;padding:16px 18px;margin-bottom:8px}' +
    '.r-num{font-size:40px;font-weight:700;line-height:1}.r-score.ok .r-num{color:#15803d}.r-score.mid .r-num{color:#0f766e}' +
    '.r-score.low .r-num{color:#b45309}.r-score.bad .r-num{color:#b91c1c}' +
    '.r-lv{display:flex;flex-direction:column;font-size:13px;gap:3px}.r-lv span{font-size:11.5px;color:#666}' +
    '.r-sum{flex:1;font-size:12.5px;line-height:1.7;color:#333}' +
    'h3{font-size:14px;margin:20px 0 8px;padding-left:8px;border-left:3px solid #0b74c4}' +
    '.r-tb{width:100%;border-collapse:collapse;font-size:12.5px}' +
    '.r-tb th,.r-tb td{border-bottom:1px solid #e5e7eb;padding:6px 8px;text-align:left}' +
    '.r-tb th{background:#f6f7f9;font-weight:600;font-size:11.5px}.r-tb .num{text-align:right;font-variant-numeric:tabular-nums}' +
    '.r-two{display:flex;gap:18px;align-items:center}.r-two .r-tb{flex:1}' +
    '.r-chart svg{max-width:250px;height:auto}' +
    '.rs{font-size:11px;padding:1px 7px;border-radius:9px;border:1px solid #ccc}' +
    '.rs.ok{color:#15803d;border-color:#15803d}.rs.mid{color:#0f766e;border-color:#0f766e}' +
    '.rs.low{color:#b45309;border-color:#b45309}.rs.bad{color:#b91c1c;border-color:#b91c1c}' +
    '.r-p{font-size:12.5px;line-height:1.8;color:#333;margin:6px 0}.r-soft{color:#666;font-size:12px}' +
    '.r-foot{margin-top:22px;padding-top:10px;border-top:1px solid #e5e7eb;font-size:11px;color:#777;line-height:1.7}' +
    '@page{size:A4;margin:14mm}';

  function viewReport() {
    const s = STUDENTS.filter(function (x) { return x.id === state.stu; })[0] || byScore[0];
    const opts = LOCKED ? '' : '<select id="stu-select" class="r-sel">' +
      byScore.map(function (x) {
        return '<option value="' + esc(x.id) + '"' + (x.id === state.stu ? ' selected' : '') + '>' +
          esc(x.class_name) + ' · ' + esc(x.name) + ' — ' + fmt(x.score, 1) + ' 分</option>';
      }).join('') + '</select>';
    return '<div class="report-bar">' + opts +
        '<button class="btn" id="btn-print">' + icon('download', 15) + ' 打印 / 另存为 PDF</button>' +
        '<button class="btn ghost" id="btn-dl">' + icon('book', 15) + ' 下载 HTML</button>' +
        '<span class="r-note">A4 竖版 · 浏览器「另存为 PDF」即可发给家长</span>' +
      '</div>' + reportSheet(s);
  }

  /* --------------------------------------------------- 登录页 */
  function loginScreen() {
    const demo = STUDENTS.slice(0, 3).map(function (x) {
      return esc(x.card_no) + '（' + esc(x.name) + '）';
    }).join(' · ');
    return '<section class="login">' +
      '<div class="login-card">' +
        '<div class="lg-code">03</div>' +
        '<h1>学生营养 · 登录</h1>' +
        '<p class="lg-sub">用一卡通号登录，只能查看自己的用餐记录与营养报表。</p>' +
        '<form id="login-form" autocomplete="off">' +
          '<label>一卡通号 / 学号<input id="lg-id" autocomplete="username" placeholder="如 S2023001"></label>' +
          '<label>密码<input id="lg-pw" type="password" autocomplete="current-password" placeholder="演示密码 123456"></label>' +
          '<div class="lg-err" id="lg-err"></div>' +
          '<button type="submit" class="btn wide">登录</button>' +
        '</form>' +
        '<div class="lg-hint">演示账号：' + demo + ' …<br>密码统一 <b>' + DEMO_PASS + '</b>。' +
        '正式部署时换成学校统一身份认证，本页只需拿到 <code>SESSION.id</code>。</div>' +
      '</div></section>';
  }

  /* --------------------------------------------------------------- 主循环 */
  const VIEWS = { recommend: viewRecommend, personal: viewPersonal, report: viewReport, library: viewLibrary };
  const VIEWS_ID = ['recommend', 'personal', 'report', 'library'];
  const state = {
    tab: VIEWS_ID.indexOf(HASH_TAB) >= 0 ? HASH_TAB : 'recommend',
    stu: IS_ADMIN ? (byScore.length ? byScore[0].id : null) : (SESSION ? SESSION.id : null),
    q: ''
  };
  const TABS = LOCKED
    ? [{ id: 'recommend', label: '我的推荐', icon: 'target' },
       { id: 'personal', label: '我的营养', icon: 'pie' },
       { id: 'report', label: '我的周报', icon: 'book' },
       { id: 'library', label: '菜品营养库', icon: 'leaf' }]
    : [{ id: 'recommend', label: '缺口与推荐', icon: 'target' },
       { id: 'personal', label: '六维营养', icon: 'pie' },
       { id: 'report', label: '全员报表', icon: 'book' },
       { id: 'library', label: '菜品营养库', icon: 'leaf' }];

  const main = document.getElementById('main');
  const nav = document.getElementById('tabs');

  function paintNav() {
    nav.innerHTML = TABS.map(function (t) {
      return '<button data-tab="' + t.id + '" aria-selected="' + (state.tab === t.id) + '">' +
        icon(t.icon, 15) + esc(t.label) + '</button>';
    }).join('');
  }

  function mount() {
    nav.querySelectorAll('button').forEach(function (b) {
      b.onclick = function () {
        state.tab = b.dataset.tab;
        if (history.replaceState) history.replaceState(null, '', '#' + state.tab);
        paintNav();
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      };
    });
    const sel = main.querySelectorAll('#stu-select');
    sel.forEach(function (el) {
      el.onchange = function () {
        state.stu = el.value;
        render();
        window.scrollTo({ top: 320, behavior: 'smooth' });
      };
    });
    const goRep = main.querySelector('#go-report');
    if (goRep) goRep.onclick = function () {
      state.tab = 'report';
      if (history.replaceState) history.replaceState(null, '', '#report');
      paintNav(); render(); window.scrollTo({ top: 0, behavior: 'smooth' });
    };
    const btnPrint = main.querySelector('#btn-print');
    if (btnPrint) btnPrint.onclick = function () { window.print(); };
    const btnDl = main.querySelector('#btn-dl');
    if (btnDl) btnDl.onclick = function () {
      const stu = STUDENTS.filter(function (x) { return x.id === state.stu; })[0];
      const name = '营养周报_' + (stu ? stu.name : '学生') + '_' + ((N.meta && N.meta.week) || 'W48');
      const html = '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>' + esc(name) +
        '</title><style>' + REPORT_CSS + '</style></head><body>' + reportSheet(stu) + '</body></html>';
      const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = name + '.html';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 4000);
    };
    const q = main.querySelector('#dish-q');
    if (q) {
      q.oninput = function () {
        state.q = q.value;
        const pos = q.selectionStart;
        render();
        const again = main.querySelector('#dish-q');
        if (again) { again.focus(); again.setSelectionRange(pos, pos); }
      };
    }
  }

  function paintWho() {
    const who = document.getElementById('whoami');
    if (!who) return;
    if (IS_ADMIN) {
      who.innerHTML = '<span class="wtag">管理视图 · 全员</span><button class="wlink" id="btn-to-student">切换为学生视图</button>';
      const b0 = who.querySelector('#btn-to-student');
      if (b0) b0.onclick = function () {
        // 去掉 ?role=admin 回到学生登录页；单文件版没有 index.html 可回，必须用当前路径
        try { sessionStorage.setItem(ADMIN_FLAG, '1'); } catch (e) {}
        location.href = location.pathname + (location.hash || '');
      };
      return;
    }
    const backAdmin = (function () {
      try { return sessionStorage.getItem(ADMIN_FLAG) === '1'; } catch (e) { return false; }
    })();
    const backBtn = backAdmin
      ? '<button class="wlink" id="btn-back-admin">返回管理视图</button>'
      : '';
    if (!SESSION) {
      who.innerHTML = backBtn;
      bindBackAdmin(who);
      return;
    }
    who.innerHTML = '<span class="wtag">' + esc(SESSION.name) + '</span>' + backBtn +
      '<button class="wlink" id="btn-logout">退出</button>';
    bindBackAdmin(who);
    const b = who.querySelector('#btn-logout');
    if (b) b.onclick = function () {
      writeSession(null); SESSION = null; state.stu = null; state.tab = 'recommend';
      paintWho(); render();
    };
  }

  function paintLogin() {
    nav.innerHTML = '';
    main.innerHTML = loginScreen();
    const form = main.querySelector('#login-form');
    const err = main.querySelector('#lg-err');
    form.onsubmit = function (e) {
      e.preventDefault();
      const raw = (main.querySelector('#lg-id').value || '').trim();
      const pw = (main.querySelector('#lg-pw').value || '').trim();
      const stu = findStu(raw) || findStu(raw.toUpperCase());
      if (!stu) { err.textContent = '查不到这个一卡通号，试试 S2023001'; return; }
      if (pw !== DEMO_PASS) { err.textContent = '密码不对（演示密码 ' + DEMO_PASS + '）'; return; }
      SESSION = { id: stu.id, name: stu.name, ts: Date.now() };
      writeSession(SESSION);
      state.stu = stu.id;
      state.tab = 'recommend';
      paintWho();
      render();
    };
    main.querySelector('#lg-id').focus();
  }

  function render() {
    if (LOCKED && !SESSION) { paintLogin(); return; }
    main.innerHTML = (VIEWS[state.tab] || viewRecommend)();
    mount();
  }

  paintNav();
  paintWho();
  render();

  const stamp = document.getElementById('stamp');
  if (stamp) {
    const t = (R.generated_at || F.generated_at || '').replace('T', ' ').slice(0, 16);
    stamp.textContent = '数据更新 ' + (t || '--');
  }
})();

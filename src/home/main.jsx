import { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import sample from '../../public/data/forecast_model6.json';
import './home.css';

// 构建时把样例一起打包，file:// 直接双击也能看到；部署后优先读随站 JSON
const FALLBACK = sample;

const PAGES = [
  {
    code: '01',
    href: './dashboard/index.html',
    title: '总控大屏',
    en: 'Control Center',
    desc: '系统总览 · 客流预测 · 冷链温控 · 营养健康分析 · 缺口与推荐 · 扩展与接入',
    meta: '6 个页面 · 56 窗口样例 · 图表全部本地渲染',
  },
  {
    code: '03',
    href: './nutrition/index.html',
    title: '学生营养',
    en: 'Nutrition & Recommend',
    desc: '菜单营养库 → 六维评分 → 缺口检测 → 窗口联动推荐',
    meta: '12 名学生 · 408 道菜品 · 四类视图',
  },
];

function SixWindowSample() {
  const [rows, setRows] = useState([]);
  const [note, setNote] = useState('');
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const url = new URL('./data/forecast_model6.json', window.location.href).href;
    const apply = (d) => {
        const list = (d.windows || []).map((w) => {
          const pts = w.points || [];
          const peak = pts.reduce((a, b) => ((b.wait_min || 0) > (a.wait_min || 0) ? b : a), pts[0] || {});
          const avgPeople = pts.length
            ? pts.reduce((sum, p) => sum + (p.people || 0), 0) / pts.length
            : 0;
          return {
            id: w.id || w.name || '—',
            name: w.name || '—',
            peak: peak.wait_min != null ? Number(peak.wait_min).toFixed(1) : '—',
            at: peak.ts || '—',
            avg: avgPeople.toFixed(1),
          };
        });
        setRows(list);
        setNote(d.note || '');
        setFailed(false);
    };

    fetch(url)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then(apply)
      .catch(() => { apply(FALLBACK); setFailed(true); });
  }, []);

  if (!rows.length) return <p className="muted">正在读取样例数据…</p>;

  return (
    <>
      <table className="sample">
        <thead>
          <tr><th>窗口</th><th>名称</th><th>峰值等待（分钟）</th><th>出现时刻</th><th>平均预测人数</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.id}</td><td>{r.name}</td><td>{r.peak}</td><td>{r.at}</td><td>{r.avg}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {note ? <p className="muted">{note}</p> : null}
      {failed ? <p className="muted">（本地直接打开时用的是打包进页面的副本；部署后会自动读取 data/forecast_model6.json）</p> : null}
    </>
  );
}

function Home() {
  return (
    <div className="wrap">
      <div className="eyebrow">RDFZ · SMART CANTEEN</div>
      <h1>智慧食堂综合管理与健康分析系统</h1>
      <p className="lead">
        课堂演示入口。左侧是总控大屏，右侧是学生营养模块；所有数据都是随站发布的脱敏样例，
        构建后部署到任意子目录都能运行（本地预览用 pnpm run preview）。
      </p>

      <div className="cards">
        {PAGES.map((p) => (
          <a className="card" href={p.href} key={p.code}>
            <span className="code">{p.code}</span>
            <b className="title">{p.title}</b>
            <i className="en">{p.en}</i>
            <span className="desc">{p.desc}</span>
            <span className="meta">{p.meta}</span>
            <span className="go">进入 →</span>
          </a>
        ))}
      </div>

      <section className="sample-block">
        <h2>模型输出样例 · 六窗口预测</h2>
        <p className="muted">
          与总控大屏里的 56 窗口样例分开存放：这里是预测模型（traffic/）输出的 6 个窗口，
          大屏里是全量窗口演示数据。
        </p>
        <SixWindowSample />
      </section>

      <footer className="foot">
        <span>纯静态站点 · 无后端 · 数据随站发布（需经 http 访问）</span>
        <span>构建：pnpm install --frozen-lockfile && pnpm run build → dist-web/</span>
      </footer>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<Home />);

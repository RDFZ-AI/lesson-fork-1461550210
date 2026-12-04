import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './nutri.css';

// 营养模块沿用原有引擎：icons / charts / 内联数据 / 页面脚本
const SCRIPTS = [
  'legacy/dashboard/icons.js',
  'legacy/dashboard/charts.js',
  'legacy/nutrition/data.js',
  'legacy/nutrition/nutri.js',
];

function loadScript(src) {
  return new Promise((resolve, reject) => {
    const el = document.createElement('script');
    el.src = src;
    el.async = false;
    el.onload = () => resolve();
    el.onerror = () => reject(new Error('脚本加载失败：' + src));
    document.body.appendChild(el);
  });
}

function Shell() {
  const started = useRef(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    (async () => {
      for (const rel of SCRIPTS) {
        await loadScript(new URL('../' + rel, window.location.href).href);
      }
    })().catch((e) => setError(e.message));
  }, []);

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <div className="code">03</div>
          <div>
            <div className="title">学生营养</div>
            <div className="sub">Nutrition &amp; Recommend</div>
          </div>
        </div>
        <nav className="tabs" id="tabs" aria-label="模块导航" />
        <div className="topright">
          <span className="stamp" id="stamp">数据更新 --</span>
          <span className="whoami" id="whoami" />
          <a className="backlink" href="../index.html" title="返回首页">← 返回首页</a>
        </div>
      </header>

      <main id="main" />

      <footer>
        <span>数据来源：菜谱 PDF → 菜品营养库 408 道 → 一卡通流水 → 六维评分 → 缺口 → 推荐</span>
        <span>本模块独立部署，只依赖 nutrition / recommend 两个样例文件</span>
      </footer>

      {error ? <div className="boot-error">{error}</div> : null}
    </>
  );
}

createRoot(document.getElementById('root')).render(<Shell />);

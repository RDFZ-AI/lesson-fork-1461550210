import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './app.css';

// 大屏引擎保持为独立脚本，按顺序注入；入口外壳由 React 负责
const SCRIPTS = [
  'legacy/dashboard/data.js',
  'legacy/dashboard/icons.js',
  'legacy/dashboard/charts.js',
  'legacy/dashboard/platform.js',
  'legacy/dashboard/pages.js',
  'legacy/dashboard/modules/coldchain.js',
  'legacy/dashboard/app.js',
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

    // 数据目录：dashboard/ 的上一级 data/，部署到任意子目录都成立
    window.__DATA_BASE__ = new URL('../data/', window.location.href).href;

    (async () => {
      for (const rel of SCRIPTS) {
        await loadScript(new URL('../' + rel, window.location.href).href);
      }
    })().catch((e) => setError(e.message));
  }, []);

  return (
    <>
      <div className="app">
        <aside className="sidebar" id="sidebar" />
        <main className="main">
          <div className="topbar" id="topbar" />
          <div className="view" id="view" />
          <footer className="foot" id="foot" />
        </main>
      </div>
      <div className="toast" id="toast" role="status" aria-live="polite" />
      <a className="home-back" href="../index.html">← 返回首页</a>
      {error ? <div className="boot-error">{error}</div> : null}
    </>
  );
}

createRoot(document.getElementById('root')).render(<Shell />);

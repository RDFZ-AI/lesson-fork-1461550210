// 把 legacy 源码与数据同步到 public/，保证「单一来源」：
// 源：web/（大屏与营养页）、traffic/output/forecast.json（模型样例）
// 目标：public/legacy/、public/data/
// 每次 pnpm dev / pnpm build 前自动执行（predev / prebuild）。
import { cp, mkdir, readFile, writeFile, rm } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const p = (...a) => join(root, ...a);

const must = (f) => {
  if (!existsSync(p(f))) throw new Error(`缺少源文件：${f}`);
};

async function main() {
  // 1) 大屏引擎
  await rm(p('public/legacy/dashboard'), { recursive: true, force: true });
  await mkdir(p('public/legacy/dashboard/modules'), { recursive: true });
  for (const f of ['icons.js', 'charts.js', 'platform.js', 'pages.js', 'app.js', 'data.js']) {
    must(`web/assets/js/${f}`);
    await cp(p(`web/assets/js/${f}`), p(`public/legacy/dashboard/${f}`));
  }
  await cp(p('web/assets/js/modules/coldchain.js'), p('public/legacy/dashboard/modules/coldchain.js'));
  await cp(p('web/assets/css/app.css'), p('public/legacy/dashboard/app.css'));

  // 2) 营养模块
  await mkdir(p('public/legacy/nutrition'), { recursive: true });
  for (const f of ['nutri.js', 'data.js', 'nutri.css']) {
    await cp(p(`web/nutrition/${f}`), p(`public/legacy/nutrition/${f}`));
  }

  // 3) 随站数据
  await mkdir(p('public/data'), { recursive: true });
  const files = ['manifest', 'overview', 'nutrition', 'recommend', 'forecast', 'extensions', 'coldchain', 'gap_demo'];
  for (const name of files) {
    must(`web/data/${name}.json`);
    await cp(p(`web/data/${name}.json`), p(`public/data/${name}.json`));
  }

  // 4) 六窗口模型样例（与大屏 56 窗口样例分开存放）
  must('traffic/output/forecast.json');
  const raw = JSON.parse(await readFile(p('traffic/output/forecast.json'), 'utf8'));
  const model6 = {
    note: 'traffic 模型输出的 6 窗口样例（Hurdle-Ridge + M/M/1），与大屏 56 窗口样例分开存放',
    generated_at: raw.generated_at || '',
    windows: raw.windows || [],
  };
  await writeFile(p('public/data/forecast_model6.json'), JSON.stringify(model6, null, 2) + '\n', 'utf8');

  console.log(`[sync] legacy 6 + nutrition 3 + data ${files.length + 1} 个文件已同步到 public/`);
}

main().catch((e) => {
  console.error('[sync] 失败：', e.message);
  process.exit(1);
});

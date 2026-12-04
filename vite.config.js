import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { resolve } from 'node:path';

// 三个入口：首页 / 总控大屏 / 营养模块
// base 用相对路径，保证整个 dist 目录扔到任意子目录都能打开
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    outDir: 'dist-web',
    emptyOutDir: true,
    rollupOptions: {
      input: {
        main: resolve(__dirname, 'index.html'),
        dashboard: resolve(__dirname, 'dashboard/index.html'),
        nutrition: resolve(__dirname, 'nutrition/index.html'),
      },
    },
  },
});

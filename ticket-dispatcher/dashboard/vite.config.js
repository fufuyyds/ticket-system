import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'
import { resolve } from 'node:path'

const root = fileURLToPath(new URL('.', import.meta.url))

export default defineConfig(({ mode }) => {
  const buildTarget = mode === 'public' ? 'public' : (mode === 'cpp' ? 'cpp' : 'admin')
  const distRoot = process.env.DASHBOARD_DIST_ROOT || resolve(root, 'dist')
  const input = buildTarget === 'public'
    ? resolve(root, 'public.html')
    : buildTarget === 'cpp'
      ? resolve(root, 'cpp.html')
      : {
        index: resolve(root, 'index.html'),
        'console-redesign': resolve(root, 'console-redesign.html'),
        }

  return {
    root,
    base: './',
    plugins: [vue()],
    build: {
      // 两套入口必须生成到两个物理目录，禁止 Rollup 共享管理端 chunk。
      outDir: resolve(distRoot, buildTarget),
      emptyOutDir: true,
      rollupOptions: {
        input,
      },
    },
    server: {
      port: 3000,
      host: '127.0.0.1',   // 强制 IPv4，避免 Windows 上 IPv4/IPv6 不匹配导致 proxy 502
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
        '/ws': {
          target: 'ws://127.0.0.1:8000',
          ws: true,
        },
      },
    },
    // SPA 模式：所有路由都返回 index.html（支持 vue-router history 模式）
    appType: 'spa',
  }
})

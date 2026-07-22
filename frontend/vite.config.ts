import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

// Element Plus 走按需自动引入：组件和 ElMessage 这类 API 都不用手写 import，
// 也不会把整包样式塞进产物。
export default defineConfig({
  plugins: [
    vue(),
    AutoImport({ resolvers: [ElementPlusResolver()], imports: ['vue', 'vue-router'] }),
    Components({ resolvers: [ElementPlusResolver()] }),
  ],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
  },
  server: {
    // 开发时前端跑 5173，API 转发到后端 8000，避免跨域配置
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true } },
  },
  build: {
    // 产物直接给 FastAPI 的 StaticFiles 挂载（web/main.py 里读的就是 frontend/dist）
    outDir: 'dist',
    emptyOutDir: true,
  },
})

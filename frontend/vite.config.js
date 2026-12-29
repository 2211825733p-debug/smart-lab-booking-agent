/**
 * Vite 构建与开发服务器配置文件
 * 作用：
 * 1. 配置 Vue 编译插件与 Vue DevTools 可视化调试工具
 * 2. 配置路径别名（@ -> src）
 * 3. 配置开发环境代理（server.proxy）：把前端发出的 /api 和 /uploads 请求自动转发给 8000 端口的 FastAPI 后端
 */
import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'

// https://vite.dev/config/
export default defineConfig({
  // 默认根路径 '/'；构建 GitHub Pages 在线演示版时通过 VITE_BASE_PATH=/smart-lab-booking-agent/ 注入子路径
  base: process.env.VITE_BASE_PATH || '/',
  plugins: [
    // 让 Vite 能识别并编译 .vue 单文件组件
    vue(),
    // 开启页面底部的 Vue DevTools 可视化调试面板（Alt+Shift+D 呼出）
    vueDevTools()
  ],
  resolve: {
    alias: {
      // 配置路径别名：代码里写 '@/xxx' 等价于从 src/ 目录开始查找
      '@': fileURLToPath(new URL('./src', import.meta.url))
    }
  },
  build: {
    // 生产分包优化（Vite 8 Rolldown）：把 Vue 全家桶、Element Plus 组件、图标库与 Markdown 渲染器独立拆包，
    // 提升浏览器长缓存命中率并大幅降低首屏单文件体积
    chunkSizeWarningLimit: 900,
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            { name: 'vendor-vue', test: /node_modules[\\/](vue|vue-router|@vue)/, priority: 30 },
            { name: 'vendor-el-icons', test: /node_modules[\\/]@element-plus[\\/]icons-vue/, priority: 25 },
            { name: 'vendor-element', test: /node_modules[\\/]element-plus/, priority: 20 },
            { name: 'vendor-markdown', test: /node_modules[\\/](marked|dompurify)/, priority: 15 }
          ]
        }
      }
    }
  },
  server: {
    proxy: {
      // 只要前端请求路径以 /api 开头（例如 /api/auth/login），Vite 就会自动代为转发到后端 FastAPI
      // 好处：浏览器看起来一直是同源访问 localhost:5173，开发期天然避开跨域麻烦
      '/api': {
        target: process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true
      },
      // 静态资源代理：后续第 10 章上传的头像、实验室封面图（/uploads/xxx.png）也自动转发给后端读取
      '/uploads': {
        target: process.env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  }
})

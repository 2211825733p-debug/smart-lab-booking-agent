/**
 * 前端应用启动入口文件（整个 Vue 项目的“总开关”）
 * 职责：创建 Vue 应用实例，依次注册路由、Element Plus 组件库（中文）、全局图标与全局样式，最后挂载到页面 #app 节点
 */
import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import ElementPlus from 'element-plus'
// 引入 Element Plus 默认样式，不引入会导致按钮/表单失去样式
import 'element-plus/dist/index.css'
// 引入中文语言包，让日期选择器、分页等组件默认显示中文
import zhCn from 'element-plus/es/locale/lang/zh-cn'
// 批量引入 Element Plus 的全部图标组件
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
// 引入自定义全局样式（重置浏览器默认边距、统一字体与背景色）
import '@/assets/css/global.css'

// 以 App.vue 为根组件创建 Vue 应用实例
const app = createApp(App)

// 注册前端路由插件（支持多页面切换）
app.use(router)

// 注册 Element Plus 组件库，并启用中文国际化配置
app.use(ElementPlus, {
  locale: zhCn
})

// 遍历并将所有 Element Plus 图标注册为全局组件，后续页面可直接使用 <House />、<User /> 等标签
for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
  app.component(key, component)
}

// 将组装好的 Vue 应用渲染挂载到 index.html 中的 <div id="app"></div> 容器里
app.mount('#app')

/**
 * 前端路由配置文件（网址 path 与页面组件的映射表 + 全局路由守卫）
 * 第 08 章升级：新增 router.beforeEach 路由守卫（门口保安），拦截未登录访问后台页面！
 */
import { createRouter, createWebHashHistory, createWebHistory } from 'vue-router'
import { getToken, getUserInfo } from '@/utils/auth'

// GitHub Pages 纯静态托管不支持服务端 History 重写，在线演示构建切换为 Hash 路由确保刷新与直达链接 0 404
const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'

const router = createRouter({
  // 正常本地/Docker 生产使用干净 HTML5 History；GitHub Pages 演示版使用 Hash 模式
  history: isDemoMode
    ? createWebHashHistory(import.meta.env.BASE_URL)
    : createWebHistory(import.meta.env.BASE_URL),
  routes: [
    // 访问根路径时自动跳转到系统首页（若未登录，会被下方路由守卫拦下跳去 /login）
    { path: '/', redirect: '/manager/home' },
    {
      // 后台管理主框架路由（顶部栏 + 左侧菜单 + 右侧内容区）
      path: '/manager',
      name: 'Layout',
      component: () => import('@/layouts/Layout.vue'),
      children: [
        { path: 'home', name: 'Home', component: () => import('@/views/Home.vue') },
        {
          path: 'lab',
          name: 'Lab',
          meta: { requiresAdmin: true },
          component: () => import('@/views/Lab.vue')
        },
        { path: 'lablist', name: 'LabList', component: () => import('@/views/LabList.vue') },
        {
          path: 'lab-equipment',
          name: 'LabEquipment',
          component: () => import('@/views/LabEquipment.vue')
        },
        {
          path: 'equipment',
          name: 'Equipment',
          meta: { requiresAdmin: true },
          component: () => import('@/views/Equipment.vue')
        },
        {
          path: 'my-reservation',
          name: 'MyReservation',
          component: () => import('@/views/MyReservation.vue')
        },
        {
          path: 'reservation-audit',
          name: 'AuditReservation',
          meta: { requiresAdmin: true },
          component: () => import('@/views/AuditReservation.vue')
        },
        {
          path: 'user',
          name: 'User',
          meta: { requiresAdmin: true },
          component: () => import('@/views/User.vue')
        },
        { path: 'ai-chat', name: 'AIChat', component: () => import('@/views/AIChat.vue') },
        {
          path: 'ai-usage',
          name: 'AiUsage',
          meta: { requiresAdmin: true },
          component: () => import('@/views/AiUsage.vue')
        },
        { path: 'profile', name: 'Profile', component: () => import('@/views/Profile.vue') },
        { path: 'password', name: 'Password', component: () => import('@/views/Password.vue') }
      ]
    },
    // 登录页与注册页：白名单公开页面，不套用后台主框架
    { path: '/login', name: 'Login', component: () => import('@/views/Login.vue') },
    { path: '/register', name: 'Register', component: () => import('@/views/Register.vue') },
    // 404 兜底路由：任何未知路径统一重定向回首页（未登录时再由守卫送去 /login）
    { path: '/:pathMatch(.*)*', redirect: '/manager/home' }
  ]
})

// ==================== 全局前置路由守卫（门口保安） ====================
// 每次网页准备发生跳转前，Vue Router 都会先执行这个回调函数：
// - to：用户想去的目标页面（如 to.path === '/manager/home'）
// - 返回 true 表示放行；返回 '/login' 等路径字符串表示强行重定向过去
const PUBLIC_PATHS = ['/login', '/register']

router.beforeEach((to) => {
  const token = getToken()

  // 1. 访问登录页或注册页（白名单）：
  if (PUBLIC_PATHS.includes(to.path)) {
    // 如果已经登录了还手动访问 /login，直接送回后台首页，免得重复登录
    if (token && to.path === '/login') {
      return '/manager/home'
    }
    return true
  }

  // 2. 访问其他后台页面：有 Token 才放行，没 Token 一律踢回登录页！
  if (!token) {
    return '/login'
  }

  // 3. 管理员专属路由前置拦截（避免学生直输 /manager/user 先挂载再弹 403；真正权限仍由后端兜底）
  if (to.meta?.requiresAdmin) {
    const user = getUserInfo()
    if (user?.role !== 'admin') {
      return '/manager/home'
    }
  }

  return true
})

export default router

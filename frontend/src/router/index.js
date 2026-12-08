/**
 * 前端路由配置文件（网址 path 与页面组件的映射表 + 全局路由守卫）
 * 第 08 章升级：新增 router.beforeEach 路由守卫（门口保安），拦截未登录访问后台页面！
 */
import { createRouter, createWebHistory } from 'vue-router'
import { getToken } from '@/utils/auth'

const router = createRouter({
  // 使用 HTML5 History 模式，网址更干净（如 /manager/home，不带 # 号）
  history: createWebHistory(import.meta.env.BASE_URL),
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
        { path: 'lab', name: 'Lab', component: () => import('@/views/Lab.vue') },
        { path: 'lablist', name: 'LabList', component: () => import('@/views/LabList.vue') },
        {
          path: 'lab-equipment',
          name: 'LabEquipment',
          component: () => import('@/views/LabEquipment.vue')
        },
        { path: 'equipment', name: 'Equipment', component: () => import('@/views/Equipment.vue') },
        {
          path: 'my-reservation',
          name: 'MyReservation',
          component: () => import('@/views/MyReservation.vue')
        },
        {
          path: 'reservation-audit',
          name: 'AuditReservation',
          component: () => import('@/views/AuditReservation.vue')
        },
        { path: 'user', name: 'User', component: () => import('@/views/User.vue') },
        { path: 'ai-chat', name: 'AIChat', component: () => import('@/views/AIChat.vue') },
        { path: 'profile', name: 'Profile', component: () => import('@/views/Profile.vue') },
        { path: 'password', name: 'Password', component: () => import('@/views/Password.vue') }
      ]
    },
    // 登录页与注册页：白名单公开页面，不套用后台主框架
    { path: '/login', name: 'Login', component: () => import('@/views/Login.vue') },
    { path: '/register', name: 'Register', component: () => import('@/views/Register.vue') }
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
  return token ? true : '/login'
})

export default router

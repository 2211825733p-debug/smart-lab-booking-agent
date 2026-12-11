/**
 * Axios 网络请求统一封装（贴身秘书）
 * 核心作用：
 * 1. 请求拦截器：发请求前自动从 localStorage 取出 JWT Token，塞进请求头 Authorization: Bearer <token>
 * 2. 响应拦截器：
 *    - 统一拆包后端的 {code, message, data}，遇到业务错误（code !== 200）自动弹窗提示
 *    - 遇到 HTTP 401（未登录/Token过期）自动清登录态并踢回 /login（带防抖锁，防止并发请求连弹多个红框）
 *    - 遇到 403/404/422/500 或后端没启动，统一友好弹窗提示
 */
import axios from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'
import { getToken } from './auth'
import { useUser } from './user'

// 若启用 GitHub Pages 纯前端演示构建（VITE_DEMO_MODE=true），按需加载浏览器 localStorage 虚拟后端
const demoAdapter =
  import.meta.env.VITE_DEMO_MODE === 'true'
    ? async (config) => {
        const { handleDemoAxiosRequest } = await import('@/demo/mockServer')
        const res = await handleDemoAxiosRequest(config)
        const response = {
          data: res.data,
          status: res.status || 200,
          statusText: res.status === 403 ? 'Forbidden' : res.status === 401 ? 'Unauthorized' : 'OK',
          headers: {},
          config
        }
        // 与 Axios 原生 xhrAdapter 保持一致：非 2xx 状态码抛给响应拦截器的 err.response 分支处理
        if (response.status < 200 || response.status >= 300) {
          throw new axios.AxiosError(
            res.data?.message || `Request failed with status code ${response.status}`,
            undefined,
            config,
            null,
            response
          )
        }
        return response
      }
    : undefined

// 创建专属 Axios 实例，集中配置基础路径与超时时间
const service = axios.create({
  // 读取 .env.development 里的配置；开发期走 Vite 代理所以为空字符串
  baseURL: import.meta.env.VITE_API_BASE_URL || '',
  // 30 秒超时：防止网络卡死一直转圈（AI 流式对话走 fetch，不受此超时限制）
  timeout: 30000,
  // 仅演示构建启用虚拟适配器；正常开发/Docker 构建为 undefined，完全走真实 HTTP
  ...(demoAdapter ? { adapter: demoAdapter } : {})
})

// 防止“同一时间并发发出 3 个请求全部报 401”导致连弹 3 个重复报错提示的标志位
let isHandling401 = false

/** 统一处理 401 登录失效：清空登录态、提示一次并跳回登录页 */
function handleUnauthorized(message = '登录已失效，请重新登录') {
  if (isHandling401) return
  isHandling401 = true
  const { clearLoginData } = useUser()
  clearLoginData()
  ElMessage.error(message)
  // 若当前不在登录页，则强制跳转登录页
  if (router.currentRoute.value.path !== '/login') {
    router.push('/login').finally(() => {
      setTimeout(() => {
        isHandling401 = false
      }, 500)
    })
  } else {
    isHandling401 = false
  }
}

// ==================== 1. 请求拦截器（出门前） ====================
service.interceptors.request.use(
  (config) => {
    const token = getToken()
    // 只要本地有 Token，就按国际标准格式自动塞进请求头，业务页面不用每次手动写 headers
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    return config
  },
  (err) => Promise.reject(err)
)

// ==================== 2. 响应拦截器（进门后） ====================
service.interceptors.response.use(
  (res) => {
    // res.data 就是后端统一返回的 { code, message, data }
    const data = res.data
    // 后端 BusinessException 会返回 HTTP 200 + 业务 code !== 200（例如密码错 code=400）
    if (data && typeof data.code === 'number' && data.code !== 200) {
      if (data.code === 401) {
        handleUnauthorized(data.message || '登录已失效，请重新登录')
        return Promise.reject(data)
      }
      ElMessage.error(data.message || '请求失败')
      // 注意：业务失败必须 reject，避免调用方误以为成功继续往下执行
      return Promise.reject(data)
    }
    // 直接把拆包后的 { code: 200, message, data } 交给调用方（页面里写 res.data 就能拿到真实业务数据）
    return data
  },
  (err) => {
    // 进入这里说明 HTTP 状态码不是 2xx（如 401/403/404/422/500），或者根本没连上后端
    if (err.response) {
      const httpStatus = err.response.status
      // 后端第 07 章全局异常处理把 401/403/404/422/500 也统一包成了 {code, message, data}
      const backendMsg = err.response.data?.message || err.response.data?.detail
      if (httpStatus === 401) {
        handleUnauthorized(backendMsg || '登录已失效，请重新登录')
      } else if (httpStatus === 403) {
        // 403 表示已登录但权限不足：只提示无权限，不要把用户踢回登录页！
        ElMessage.error(backendMsg || '无权限执行此操作')
      } else {
        ElMessage.error(backendMsg || `请求失败（状态码 ${httpStatus}）`)
      }
    } else {
      // err.response 不存在，说明请求压根没打到后端（常见原因：后端 uvicorn 没启动或断网）
      ElMessage.error('无法连接后端服务，请检查 FastAPI（8000 端口）是否已启动')
    }
    return Promise.reject(err)
  }
)

export default service

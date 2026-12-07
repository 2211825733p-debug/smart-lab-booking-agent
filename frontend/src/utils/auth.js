/**
 * 本地登录态持久化工具模块（操作浏览器 localStorage）
 * 作用：统一管理 JWT Token 与用户资料的读取、保存与清理
 * 为什么存 localStorage？
 * - Vue 的 ref 变量存在内存里，按 F5 刷新网页就没了；
 * - localStorage 存在浏览器硬盘里，刷新页面、关掉标签页再打开，登录状态依然保留！
 */

const TOKEN_KEY = 'token'
const USER_KEY = 'userInfo'

/** 读取本地保存的 JWT Token（没登录时返回 null） */
export function getToken() {
  return localStorage.getItem(TOKEN_KEY)
}

/** 保存后端签发的 JWT Token 到本地 */
export function setToken(token) {
  localStorage.setItem(TOKEN_KEY, token)
}

/** 删除本地 JWT Token */
export function removeToken() {
  localStorage.removeItem(TOKEN_KEY)
}

/**
 * 读取本地保存的用户信息对象（localStorage 只能存字符串，所以读取时要用 JSON.parse 还原成对象）
 * 兜底处理：如果本地数据被意外改坏导致 JSON.parse 报错，自动清空并返回 null，防止页面白屏崩溃
 */
export function getUserInfo() {
  const str = localStorage.getItem(USER_KEY)
  if (!str) return null
  try {
    return JSON.parse(str)
  } catch {
    localStorage.removeItem(USER_KEY)
    return null
  }
}

/** 将用户信息对象转为 JSON 字符串存入 localStorage */
export function setUserInfo(userInfo) {
  localStorage.setItem(USER_KEY, JSON.stringify(userInfo))
}

/** 删除本地用户信息 */
export function removeUserInfo() {
  localStorage.removeItem(USER_KEY)
}

/** 一键退出登录：同时清除 Token 和用户信息 */
export function logout() {
  removeToken()
  removeUserInfo()
}

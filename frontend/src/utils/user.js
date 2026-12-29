/**
 * 全局响应式用户状态模块（轻量替代 Pinia）
 * 为什么有了 auth.js 还要再写一个 user.js？
 * - localStorage 本身不是“响应式”的：你改了 localStorage 里的名字，页面顶部的用户名不会自动刷新；
 * - 这里把 userInfo 放进模块级单例 ref() 中：整个项目所有页面共用同一个响应式变量，
 *   登录、修改资料或退出时改它，Layout 顶部栏和首页文字会立刻同步刷新！
 */
import { ref } from 'vue'
import { getUserInfo, logout, setToken, setUserInfo } from './auth'
import { clearUserSessions } from './chatHistory'

// 模块级响应式变量：项目启动时先从 localStorage 恢复上次登录的用户信息
const userInfo = ref(getUserInfo())

export function useUser() {
  /** 登录成功后调用：同时写入 localStorage（防刷新丢失）和响应式 ref（立刻刷新界面） */
  function saveLoginData(data) {
    setToken(data.token)
    setUserInfo(data.user)
    userInfo.value = data.user
  }

  /** 修改个人资料成功后调用：同步更新本地缓存与页面显示 */
  function updateUser(user) {
    setUserInfo(user)
    userInfo.value = user
  }

  /** 退出登录或 401 失效时调用：同时清空本地会话缓存、localStorage 与响应式状态 */
  function clearLoginData() {
    if (userInfo.value?.id != null) {
      clearUserSessions(userInfo.value.id)
    }
    logout()
    userInfo.value = null
  }

  return {
    userInfo,
    saveLoginData,
    updateUser,
    clearLoginData
  }
}

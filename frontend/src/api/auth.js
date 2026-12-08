/**
 * 认证与当前用户相关 API 接口封装
 * 集中管理所有 /api/auth/* 与当前登录用户相关接口，页面只需按需 import 调用
 */
import request from '@/utils/request'

/**
 * 用户登录接口（POST /api/auth/login）
 * @param {{ username: string, password: string }} data 登录账号与密码
 */
export function loginApi(data) {
  return request({
    url: '/api/auth/login',
    method: 'post',
    data
  })
}

/**
 * 用户注册接口（POST /api/auth/register，第 09 章新增）
 * @param {{ username: string, password: string, name?: string }} data 注册表单数据
 */
export function registerApi(data) {
  return request({
    url: '/api/auth/register',
    method: 'post',
    data
  })
}

/**
 * 退出登录接口（POST /api/auth/logout）：通知后端递增 token_version 立即废除旧 JWT
 */
export function logoutApi() {
  return request({
    url: '/api/auth/logout',
    method: 'post'
  })
}

/**
 * 获取当前登录用户信息接口（GET /api/user/me）
 * 说明：request.js 请求拦截器会自动把 Authorization: Bearer <token> 带上
 */
export function getMeApi() {
  return request({
    url: '/api/user/me',
    method: 'get'
  })
}

/**
 * 管理员权限测试接口（GET /api/user/admin-check）
 * 说明：管理员返回 200，学生返回 403
 */
export function adminCheckApi() {
  return request({
    url: '/api/user/admin-check',
    method: 'get'
  })
}

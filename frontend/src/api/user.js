/**
 * 用户个人中心及后续用户管理相关 API 接口封装（第 11–12 章）
 */
import request from '@/utils/request'

/** 获取当前登录用户最新个人资料（GET /api/user/me） */
export function getUserProfileApi() {
  return request({
    url: '/api/user/me',
    method: 'get'
  })
}

/**
 * 修改当前登录用户个人资料（PUT /api/user/me）
 * @param {{ name?: string, email?: string, phone?: string, avatar?: string }} data
 */
export function updateUserProfileApi(data) {
  return request({
    url: '/api/user/me',
    method: 'put',
    data
  })
}

/**
 * 修改当前登录用户密码（PUT /api/user/password）
 * @param {{ old_password: string, new_password: string }} data
 */
export function updatePasswordApi(data) {
  return request({
    url: '/api/user/password',
    method: 'put',
    data
  })
}

/**
 * 用户个人中心及管理员用户管理 API 接口封装（第 11–14 章）
 */
import request from '@/utils/request'

// ==================== 个人中心接口 ====================

/** 获取当前登录用户最新个人资料（GET /api/user/me） */
export function getUserProfileApi() {
  return request({
    url: '/api/user/me',
    method: 'get'
  })
}

/** 修改当前登录用户个人资料（PUT /api/user/me） */
export function updateUserProfileApi(data) {
  return request({
    url: '/api/user/me',
    method: 'put',
    data
  })
}

/** 修改当前登录用户密码（PUT /api/user/password） */
export function updatePasswordApi(data) {
  return request({
    url: '/api/user/password',
    method: 'put',
    data
  })
}

// ==================== 管理员用户管理 CRUD 接口（第 13–14 章） ====================

/**
 * 分页查询用户列表（GET /api/user/list）
 * 注意：GET 请求的参数放在 params 里（Axios 会自动拼成 ?page=1&page_size=10&keywords=xxx）
 */
export function getUserPageListApi(params) {
  return request({
    url: '/api/user/list',
    method: 'get',
    params
  })
}

/** 管理员新增用户（POST /api/user） */
export function createUserApi(data) {
  return request({
    url: '/api/user',
    method: 'post',
    data
  })
}

/** 管理员编辑指定用户（PUT /api/user/{userId}） */
export function updateUserApi(userId, data) {
  return request({
    url: `/api/user/${userId}`,
    method: 'put',
    data
  })
}

/** 管理员删除指定用户（DELETE /api/user/{userId}） */
export function deleteUserApi(userId) {
  return request({
    url: `/api/user/${userId}`,
    method: 'delete'
  })
}

/** 管理员一键重置指定用户密码为 123456（PUT /api/user/{userId}/reset-password） */
export function resetUserPasswordApi(userId) {
  return request({
    url: `/api/user/${userId}/reset-password`,
    method: 'put'
  })
}

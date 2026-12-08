/**
 * 实验室管理相关 API 接口封装（第 15 & 17 章）
 */
import request from '@/utils/request'

/** 分页查询实验室列表（GET /api/lab/list，管理员与学生均可调用） */
export function getLabPageListApi(params) {
  return request({
    url: '/api/lab/list',
    method: 'get',
    params
  })
}

/** 按 ID 查询单个实验室详情（GET /api/lab/{labId}） */
export function getLabDetailApi(labId) {
  return request({
    url: `/api/lab/${labId}`,
    method: 'get'
  })
}

/** 管理员新增实验室（POST /api/lab） */
export function createLabApi(data) {
  return request({
    url: '/api/lab',
    method: 'post',
    data
  })
}

/** 管理员更新实验室（PUT /api/lab/{labId}） */
export function updateLabApi(labId, data) {
  return request({
    url: `/api/lab/${labId}`,
    method: 'put',
    data
  })
}

/** 管理员删除实验室（DELETE /api/lab/{labId}） */
export function deleteLabApi(labId) {
  return request({
    url: `/api/lab/${labId}`,
    method: 'delete'
  })
}

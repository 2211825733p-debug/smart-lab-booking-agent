/**
 * 实验室设备管理相关 API 接口封装（第 16 & 17 章）
 */
import request from '@/utils/request'

/** 分页查询设备列表（GET /api/equipment/list，支持按 lab_id / keywords / status 筛选） */
export function getEquipmentPageListApi(params) {
  return request({
    url: '/api/equipment/list',
    method: 'get',
    params
  })
}

/** 管理员新增设备（POST /api/equipment） */
export function createEquipmentApi(data) {
  return request({
    url: '/api/equipment',
    method: 'post',
    data
  })
}

/** 管理员更新设备（PUT /api/equipment/{equipmentId}） */
export function updateEquipmentApi(equipmentId, data) {
  return request({
    url: `/api/equipment/${equipmentId}`,
    method: 'put',
    data
  })
}

/** 管理员删除设备（DELETE /api/equipment/{equipmentId}） */
export function deleteEquipmentApi(equipmentId) {
  return request({
    url: `/api/equipment/${equipmentId}`,
    method: 'delete'
  })
}

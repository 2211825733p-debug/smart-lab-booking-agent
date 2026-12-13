/**
 * 预约管理相关 API 接口封装（第 18–19 章）
 */
import request from '@/utils/request'

/**
 * 提交实验室或设备预约申请（POST /api/reservation）
 * @param {{ lab_id: number, equipment_id?: number | null, date: string, start_time: string, end_time: string, remark?: string }} data
 */
export function createReservationApi(data) {
  return request({
    url: '/api/reservation',
    method: 'post',
    data
  })
}

/**
 * 分页查询预约列表（GET /api/reservation/list）
 * - 学生调用：后端强制仅返回本人预约
 * - 管理员调用：only_mine=true 返回本人预约，不传/false 返回全站所有用户的预约
 * @param {{ page?: number, page_size?: number, status?: number | null, lab_id?: number | null, only_mine?: boolean }} params
 */
export function getReservationListApi(params) {
  return request({
    url: '/api/reservation/list',
    method: 'get',
    params
  })
}

/**
 * 取消本人的待审核预约（PUT /api/reservation/{id}/cancel）
 * @param {number} id 预约记录 ID
 */
export function cancelReservationApi(id) {
  return request({
    url: `/api/reservation/${id}/cancel`,
    method: 'put'
  })
}

/**
 * 管理员审核预约（PUT /api/reservation/{id}/audit）
 * @param {number} id 预约记录 ID
 * @param {1 | 2} status 1-通过，2-拒绝
 */
export function auditReservationApi(id, status) {
  return request({
    url: `/api/reservation/${id}/audit`,
    method: 'put',
    data: { status }
  })
}

export function getAvailabilityApi(params) {
  return request({ url: '/api/reservation/availability', method: 'get', params })
}

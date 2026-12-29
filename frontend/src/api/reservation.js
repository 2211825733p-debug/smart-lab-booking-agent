/**
 * 预约管理相关 API 接口封装（第 18–19 章）
 */
import request from '@/utils/request'

/**
 * 提交实验室或设备预约申请（POST /api/reservation）
 * @param {{ lab_id: number, equipment_id?: number | null, date: string, start_time: string, end_time: string, remark?: string }} data
 * @param {string} [idempotencyKey] 可选幂等键，防止重复点击或网络超时重发造成重复预约
 */
export function createReservationApi(data, idempotencyKey) {
  return request({
    url: '/api/reservation',
    method: 'post',
    data,
    ...(idempotencyKey ? { headers: { 'Idempotency-Key': idempotencyKey } } : {})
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
 * @param {string} [auditRemark] 可选审核备注/拒绝原因
 */
export function auditReservationApi(id, status, auditRemark) {
  const data = { status }
  if (auditRemark && String(auditRemark).trim()) {
    data.audit_remark = String(auditRemark).trim()
  }
  return request({
    url: `/api/reservation/${id}/audit`,
    method: 'put',
    data
  })
}

export function getAvailabilityApi(params) {
  return request({ url: '/api/reservation/availability', method: 'get', params })
}

/**
 * 首页统计看板 API 接口封装（第 26 章）
 */
import request from '@/utils/request'

/**
 * 获取首页实时聚合统计数据与最近 5 条预约动态（GET /api/dashboard/stats）
 */
export function getDashboardStatsApi() {
  return request({
    url: '/api/dashboard/stats',
    method: 'get'
  })
}

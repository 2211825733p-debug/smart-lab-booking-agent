/**
 * 文件上传相关 API 接口封装（第 10 章）
 * 原理：上传文件不能发普通 JSON，必须用浏览器原生的 FormData 把二进制文件包成 multipart/form-data 发给后端
 */
import request from '@/utils/request'

/**
 * 上传单个文件到后端（POST /api/files/upload）
 * @param {File} file 用户在 <el-upload> 里选中的原始文件对象
 */
export function uploadFileApi(file) {
  // 1. 创建 FormData 表单对象，键名 "file" 必须和后端 FastAPI 函数参数 `file: UploadFile = File(...)` 同名！
  const formData = new FormData()
  formData.append('file', file)

  // 2. 传 FormData 给 Axios 时，Axios 会自动带上正确的 Content-Type（含 boundary 分隔符），且请求拦截器会自动带 JWT
  return request({
    url: '/api/files/upload',
    method: 'post',
    data: formData
  })
}

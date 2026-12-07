<!--
  系统首页 Home.vue
  第 08 章升级：展示当前登录用户的真实信息，并提供两个联调自测按钮，直观体验 Axios 自动携带 JWT Token 与 200/403 权限拦截
-->
<template>
  <div>
    <!-- 欢迎卡片 -->
    <el-card shadow="never" style="margin-bottom: 16px">
      <div style="font-size: 20px; font-weight: bold; color: #303133">
        你好，{{ userInfo?.name || '同学' }}（账号：{{ userInfo?.username }}）
      </div>
      <div style="margin-top: 10px; color: #606266">
        当前身份：<strong>{{ userInfo?.role === 'admin' ? '管理员' : '学生' }}</strong> · 第 08
        章前后端登录与 Axios 拦截器已打通！
      </div>
    </el-card>

    <!-- 第 08 章联调测试面板：一键验证请求拦截器自动带 JWT Token 与 RBAC 权限区分 -->
    <el-card shadow="never">
      <template #header>
        <span style="font-weight: bold"
          >前后端接口联调验证（打开浏览器 F12 → Network 可观察请求头）</span
        >
      </template>

      <div style="display: flex; gap: 12px; flex-wrap: wrap">
        <el-button type="primary" @click="testGetMe">
          测试 GET /api/user/me（验证自动携带 Token）
        </el-button>
        <el-button type="warning" @click="testAdminCheck">
          测试 GET /api/user/admin-check（管理员 200 / 学生 403）
        </el-button>
      </div>

      <!-- 展示后端返回的原始响应 JSON，方便直观核对 -->
      <pre
        v-if="lastResponse"
        style="
          margin-top: 16px;
          padding: 12px;
          background-color: #f5f7fa;
          border-radius: 6px;
          font-size: 13px;
          overflow-x: auto;
        "
        >{{ lastResponse }}</pre>
    </el-card>
  </div>
</template>

<script setup>
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { adminCheckApi, getMeApi } from '@/api/auth'
import { useUser } from '@/utils/user'

const { userInfo, updateUser } = useUser()
// 保存最近一次联调测试的返回结果，展示在下方灰框里
const lastResponse = ref('')

/** 测试调受保护接口 /api/user/me，验证 request.js 自动在请求头带上 Bearer Token */
const testGetMe = async () => {
  try {
    const res = await getMeApi()
    // 顺便把后端查回来的最新用户信息同步到本地状态
    if (res.data) updateUser(res.data)
    lastResponse.value = JSON.stringify(res, null, 2)
    ElMessage.success('验证成功：后端已通过 JWT 识别出你的身份！')
  } catch {
    lastResponse.value = '请求被拦截（具体原因见上方错误提示）'
  }
}

/** 测试管理员权限接口：用 admin 登录会返回 200，用 student 登录会触发后端 403 拦截 */
const testAdminCheck = async () => {
  try {
    const res = await adminCheckApi()
    lastResponse.value = JSON.stringify(res, null, 2)
    ElMessage.success(res.message || '管理员权限验证通过')
  } catch {
    lastResponse.value = '403 无权限访问（普通学生无法调用管理员接口）'
  }
}
</script>

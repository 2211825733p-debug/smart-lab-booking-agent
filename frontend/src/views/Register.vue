<!--
  用户注册页面 Register.vue
  第 09 章升级：正式接入后端真实注册接口 POST /api/auth/register，将新学生账号加密写入 MySQL 后跳转登录页
-->
<template>
  <!-- 全屏 Flex 居中容器 -->
  <div class="register-container">
    <!-- 白色居中注册卡片 -->
    <div class="register-box">
      <h1 style="font-size: 24px; margin-bottom: 30px">欢迎注册实验室预约系统</h1>

      <!--
        ref="formRef"：绑定表单组件实例，用于提交前执行统一校验
        :rules="rules"：绑定字段校验规则（含长度校验与自定义确认密码校验）
        :model="form"：绑定表单响应式数据
      -->
      <el-form ref="formRef" :rules="rules" :model="form" label-width="0px" style="width: 100%">
        <!-- 账号输入项 -->
        <el-form-item prop="username">
          <el-input
            size="large"
            v-model="form.username"
            placeholder="请输入账号（2~50 个字符）"
            :prefix-icon="User"
            clearable
          />
        </el-form-item>

        <!-- 密码输入项 -->
        <el-form-item prop="password">
          <el-input
            type="password"
            size="large"
            v-model="form.password"
            placeholder="请输入密码（至少 6 位）"
            :prefix-icon="Lock"
            show-password
          />
        </el-form-item>

        <!-- 确认密码输入项：支持回车快捷提交 -->
        <el-form-item prop="confirmPassword">
          <el-input
            type="password"
            size="large"
            v-model="form.confirmPassword"
            placeholder="请再次输入密码确认"
            :prefix-icon="Lock"
            show-password
            @keyup.enter="register"
          />
        </el-form-item>

        <!-- 提交按钮与返回登录页链接 -->
        <div>
          <el-button
            size="large"
            type="primary"
            :loading="loadingValue"
            style="width: 100%"
            @click="register"
          >
            {{ loadingValue ? '注册中...' : '注 册' }}
          </el-button>
          <div style="text-align: right; margin-top: 20px">
            已有账号？请
            <router-link style="color: var(--el-color-primary)" to="/login">登录</router-link>
          </div>
        </div>
      </el-form>
    </div>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { User, Lock } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { registerApi } from '@/api/auth'

const router = useRouter()

// 表单组件引用与提交按钮加载状态
const formRef = ref()
const loadingValue = ref(false)

// 注册表单响应式数据
const form = reactive({
  username: '',
  password: '',
  confirmPassword: ''
})

/**
 * 自定义密码长度校验：兼顾 bcrypt 的 UTF-8 72 字节上限（与后端 RegisterRequest 保持一致）
 */
const validatePasswordBytes = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请输入密码'))
  } else if (value.length < 6) {
    callback(new Error('密码长度至少 6 位'))
  } else if (new TextEncoder().encode(value).length > 72) {
    callback(new Error('密码过长（UTF-8 不超过 72 字节，中文最多约 24 字）'))
  } else {
    callback()
  }
}

/**
 * 自定义校验函数：校验“确认密码”不能为空且必须与“密码”一致
 */
const validateConfirmPass = (rule, value, callback) => {
  if (value === '') {
    callback(new Error('请确认密码'))
  } else if (value !== form.password) {
    callback(new Error('两次密码输入不一致'))
  } else {
    callback()
  }
}

// 表单校验规则（前后端双校验：前端提升体验少发无效请求，后端做最终安全兜底）
const rules = {
  username: [
    { required: true, message: '请输入账号', trigger: 'blur' },
    { min: 2, max: 50, message: '账号长度需在 2 到 50 个字符之间', trigger: 'blur' }
  ],
  password: [{ validator: validatePasswordBytes, trigger: 'blur' }],
  confirmPassword: [{ validator: validateConfirmPass, trigger: 'blur' }]
}

/**
 * 提交真实注册请求
 * 注意：confirmPassword 只用于前端二次确认，发给后端时只传 { username, password } 保持请求体干净
 */
const register = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loadingValue.value = true
  try {
    const res = await registerApi({
      username: form.username.trim(),
      password: form.password
    })
    ElMessage.success(res.message || '注册成功，请登录')
    await router.push('/login')
  } catch {
    // 账号已存在、参数错误或网络异常已由 request.js 响应拦截器统一弹窗提示
  } finally {
    loadingValue.value = false
  }
}
</script>

<style scoped>
/* 全屏居中背景 */
.register-container {
  height: 100vh;
  display: flex;
  justify-content: center;
  align-items: center;
  background-color: #f5f7fa;
}

/* 居中注册卡片 */
.register-box {
  width: 380px;
  border-radius: 8px;
  box-shadow: 0 8px 16px rgba(0, 0, 0, 0.08);
  padding: 32px;
  text-align: center;
  background-color: #fff;
}
</style>

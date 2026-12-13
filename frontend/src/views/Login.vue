<!--
  用户登录页面 Login.vue
  第 08 章升级：正式接入后端真实登录接口 POST /api/auth/login，保存 JWT Token 与用户信息后跳转后台首页
-->
<template>
  <!-- 全屏 Flex 居中容器 -->
  <div class="login-container">
    <!-- 白色居中登录卡片 -->
    <div class="login-box">
      <h1 style="font-size: 28px">实验室预约系统</h1>
      <div style="margin-top: 8px; margin-bottom: 20px; color: #909399">
        查询空档 · 预约设备 · v{{ version }}
      </div>

      <!-- 仅在 GitHub Pages 纯前端演示构建（VITE_DEMO_MODE=true）显示演示提示与一键登录按钮 -->
      <el-alert
        v-if="isDemoMode"
        type="info"
        :closable="false"
        style="margin-bottom: 18px; text-align: left"
        title="在线演示 · 选择身份即可体验"
        description="数据仅保存在当前浏览器。助手使用本地规则模拟，建议先从学生端体验预约。"
      />
      <div v-if="isDemoMode" style="display: flex; gap: 10px; margin-bottom: 18px">
        <el-button
          style="flex: 1"
          type="success"
          plain
          :loading="loadingValue"
          @click="quickDemoLogin('student')"
        >
          一键体验学生端
        </el-button>
        <el-button
          style="flex: 1"
          type="warning"
          plain
          :loading="loadingValue"
          @click="quickDemoLogin('admin')"
        >
          一键体验管理员端
        </el-button>
      </div>

      <!--
        ref="formRef"：绑定表单组件实例，方便提交前调用 validate() 统一校验
        :rules="rules"：绑定表单校验规则
        :model="form"：绑定表单数据对象
      -->
      <el-form ref="formRef" :rules="rules" :model="form" label-width="0px" style="width: 100%">
        <!-- 账号输入项 -->
        <el-form-item prop="username">
          <el-input
            size="large"
            v-model="form.username"
            placeholder="请输入账号（测试：admin 或 student）"
            :prefix-icon="User"
            clearable
          />
        </el-form-item>

        <!-- 密码输入项：支持回车快捷提交 -->
        <el-form-item prop="password">
          <el-input
            type="password"
            size="large"
            v-model="form.password"
            placeholder="请输入密码（admin123 / 123456）"
            :prefix-icon="Lock"
            show-password
            @keyup.enter="login"
          />
        </el-form-item>

        <!-- 登录按钮与底部辅助入口 -->
        <div style="margin-top: 20px">
          <el-button
            size="large"
            type="primary"
            style="width: 100%"
            @click="login"
            :loading="loadingValue"
          >
            {{ loadingValue ? '登录中...' : '登 录' }}
          </el-button>

          <!-- 底部左右分布：忘记密码提示 + 去注册链接 -->
          <div
            style="
              display: flex;
              justify-content: space-between;
              align-items: center;
              margin-top: 18px;
              font-size: 14px;
            "
          >
            <el-link type="info" :underline="false" @click="handleForgotPassword">
              忘记密码？
            </el-link>
            <div>
              还没有账号？请
              <router-link style="color: var(--el-color-primary)" to="/register">注册</router-link>
            </div>
          </div>
        </div>
      </el-form>
    </div>
  </div>
</template>

<script setup>
import { version } from '../../package.json'
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { User, Lock } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { loginApi } from '@/api/auth'
import { useUser } from '@/utils/user'

const router = useRouter()
const { saveLoginData } = useUser()
// 是否处于 GitHub Pages 纯前端交互演示模式
const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'

// 表单组件引用与提交按钮加载态
const formRef = ref()
const loadingValue = ref(false)

// 响应式登录表单数据
const form = reactive({
  username: '',
  password: ''
})

// Element Plus 表单校验规则
const rules = {
  username: [{ required: true, message: '请输入账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

/** 忘记密码轻量提示（高校内部系统常见流程：联系管理员重置） */
const handleForgotPassword = () => {
  ElMessageBox.alert(
    '由于系统密码采用不可逆加密存储，请联系实验室管理员在后台为你重置密码。',
    '忘记密码',
    { confirmButtonText: '我知道了' }
  )
}

/**
 * 执行真实后端登录请求
 * 链路：表单校验 -> POST /api/auth/login -> 保存 token 和 user -> 跳转 /manager/home
 * 说明：密码错误、账号禁用或后端未启动时，request.js 拦截器已自动弹出红色报错提示，这里用 catch 静默收尾即可
 */
const login = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  loadingValue.value = true
  try {
    // 发起真实 HTTP 请求（经 Vite 代理转发至 FastAPI 8000 端口）
    const res = await loginApi({
      username: form.username.trim(),
      password: form.password
    })
    // 保存 token 和脱敏用户信息到 localStorage 与响应式状态
    saveLoginData(res.data)
    ElMessage.success(res.message || '登录成功')
    await router.push('/manager/home')
  } catch {
    // 具体报错文案已在 request.js 响应拦截器里统一弹窗，这里防止控制台出现未捕获 Promise 警告
  } finally {
    // 无论成功还是失败，最后都恢复按钮可点击状态
    loadingValue.value = false
  }
}

/** 演示模式专用：一键填充预设账号并登录（student 或 admin） */
const quickDemoLogin = async (role) => {
  form.username = role === 'admin' ? 'admin' : 'student'
  form.password = role === 'admin' ? 'admin123' : '123456'
  await login()
}
</script>

<style scoped>
/* scoped 表示样式仅作用于当前 Login.vue */
.login-container {
  min-height: 100vh;
  display: flex;
  justify-content: center;
  align-items: center;
  background-color: #f5f7fa;
}

.login-box {
  box-sizing: border-box;
  width: min(444px, calc(100% - 24px));
  border-radius: 8px;
  box-shadow: 0 8px 16px rgba(0, 0, 0, 0.08);
  padding: clamp(16px, 5vw, 32px);
  text-align: center;
  background-color: #fff;
}
</style>

<!--
  修改密码页面 Password.vue（第 12 章）
  功能：校验原密码、新密码长度（含 UTF-8 72 字节上限）及确认密码一致性；
  修改成功后调用 clearLoginData() 清除本地登录态并强制跳回登录页重新认证
-->
<template>
  <div style="max-width: 520px">
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">修改密码</div>
      </template>

      <el-form
        ref="formRef"
        :rules="rules"
        :model="form"
        label-width="90px"
        style="width: 100%; padding-right: 24px"
      >
        <el-form-item label="原密码" prop="oldPassword">
          <el-input
            v-model="form.oldPassword"
            type="password"
            show-password
            placeholder="请输入当前使用的原密码"
          />
        </el-form-item>

        <el-form-item label="新密码" prop="newPassword">
          <el-input
            v-model="form.newPassword"
            type="password"
            show-password
            placeholder="请输入新密码（至少 6 位）"
          />
        </el-form-item>

        <el-form-item label="确认新密码" prop="confirmPassword">
          <el-input
            v-model="form.confirmPassword"
            type="password"
            show-password
            placeholder="请再次输入新密码"
            @keyup.enter="handleSubmit"
          />
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="submitting" @click="handleSubmit">
            {{ submitting ? '提交中...' : '确认修改' }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { updatePasswordApi } from '@/api/user'
import { useUser } from '@/utils/user'

const router = useRouter()
const { clearLoginData } = useUser()

const submitting = ref(false)
const formRef = ref()

const form = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: ''
})

/** 校验新密码：至少 6 位、不能和原密码相同、且 UTF-8 不超过 72 字节 */
const validateNewPassword = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请输入新密码'))
  } else if (value.length < 6) {
    callback(new Error('新密码长度至少 6 位'))
  } else if (new TextEncoder().encode(value).length > 72) {
    callback(new Error('新密码过长（UTF-8 不超过 72 字节，中文最多约 24 字）'))
  } else if (value === form.oldPassword) {
    callback(new Error('新密码不能与原密码相同'))
  } else {
    callback()
  }
}

/** 校验确认新密码：必须与新密码完全一致 */
const validateConfirmPassword = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请再次输入新密码'))
  } else if (value !== form.newPassword) {
    callback(new Error('两次输入的新密码不一致'))
  } else {
    callback()
  }
}

const rules = {
  oldPassword: [{ required: true, message: '请输入原密码', trigger: 'blur' }],
  newPassword: [{ validator: validateNewPassword, trigger: 'blur' }],
  confirmPassword: [{ validator: validateConfirmPassword, trigger: 'blur' }]
}

/**
 * 提交修改密码请求
 * 细节：前端表单变量习惯用驼峰（oldPassword），后端 Python 习惯用下划线（old_password），
 * 在发请求时做一次字段名映射即可保持两边各自的代码规范！
 */
const handleSubmit = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const res = await updatePasswordApi({
      old_password: form.oldPassword,
      new_password: form.newPassword
    })
    ElMessage.success(res.message || '密码修改成功，请重新登录')
    // 安全习惯：改密成功后立即清空本地 Token 与内存用户状态，强制用户用新密码重新登录
    clearLoginData()
    await router.push('/login')
  } catch {
    // 原密码错误等提示已由 request.js 统一弹窗
  } finally {
    submitting.value = false
  }
}
</script>

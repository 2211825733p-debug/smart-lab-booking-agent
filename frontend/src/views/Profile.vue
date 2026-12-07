<!--
  个人中心页面 Profile.vue（第 11 章）
  功能：
  1. 页面打开时（onMounted）自动从 GET /api/user/me 拉取最新资料
  2. 支持上传头像（调用第 10 章 /api/files/upload）并实时预览
  3. 支持修改姓名、邮箱、手机号，保存成功后同步更新右上角顶部栏显示（useUser().updateUser）
-->
<template>
  <div style="max-width: 560px">
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">个人信息</div>
      </template>

      <!-- v-loading="loading"：刚打开页面拉取数据时显示加载遮罩，提升体验 -->
      <el-form
        ref="formRef"
        :rules="rules"
        :model="form"
        label-width="80px"
        style="width: 100%; padding-right: 24px"
        v-loading="loading"
      >
        <!-- 头像上传项：通过 :http-request 接管上传逻辑，走我们封装的 Axios 自动带 JWT Token -->
        <el-form-item label="头像">
          <el-upload
            class="avatar-uploader"
            :http-request="handleAvatarUpload"
            :show-file-list="false"
            accept="image/jpeg,image/png,image/gif,image/webp"
            :before-upload="beforeAvatarUpload"
          >
            <!-- 有头像就展示图片，没有就展示加号框 -->
            <img v-if="form.avatar" :src="form.avatar" class="avatar" alt="头像预览" />
            <el-icon v-else class="avatar-uploader-icon"><Plus /></el-icon>
          </el-upload>
          <div style="margin-left: 14px; font-size: 12px; color: #909399; line-height: 1.6">
            <div>点击方框上传新头像</div>
            <div>支持 jpg / png / gif / webp，不超过 2MB</div>
          </div>
        </el-form-item>

        <!-- 账号与角色只读展示（disabled），防止误以为可以自己改角色 -->
        <el-form-item label="账号">
          <el-input disabled v-model="form.username" />
        </el-form-item>

        <el-form-item label="角色">
          <el-input disabled :model-value="roleLabel" />
        </el-form-item>

        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" placeholder="请输入姓名" clearable />
        </el-form-item>

        <el-form-item label="邮箱" prop="email">
          <el-input v-model="form.email" placeholder="请输入邮箱（选填）" clearable />
        </el-form-item>

        <el-form-item label="手机号" prop="phone">
          <el-input v-model="form.phone" placeholder="请输入 11 位手机号（选填）" clearable />
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="submitting" @click="handleSubmit">
            {{ submitting ? '保存中...' : '保存修改' }}
          </el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { uploadFileApi } from '@/api/file'
import { getUserProfileApi, updateUserProfileApi } from '@/api/user'
import { useUser } from '@/utils/user'

const { updateUser } = useUser()

const loading = ref(false)
const submitting = ref(false)
const formRef = ref()

// 表单响应式数据
const form = reactive({
  username: '',
  name: '',
  role: '',
  email: '',
  phone: '',
  avatar: ''
})

// computed 计算属性：根据英文 role 自动算出中文显示文案，role 一变它自动跟着变
const roleLabel = computed(() => {
  if (form.role === 'admin') return '管理员'
  if (form.role === 'student') return '学生'
  return '未知角色'
})

// 表单校验规则（邮箱和手机号仅在填了内容时检查格式，允许留空）
const rules = {
  name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  email: [{ type: 'email', message: '请输入正确的邮箱格式', trigger: 'blur' }],
  phone: [{ pattern: /^1[3-9]\d{9}$/, message: '请输入正确的 11 位手机号', trigger: 'blur' }]
}

/**
 * 上传前本地拦截校验：把不符合格式或过大的图片提前挡在浏览器端，省去无效网络上传
 * 返回 true 才继续调用 handleAvatarUpload，返回 false 则中止上传
 */
const beforeAvatarUpload = (rawFile) => {
  const allowedTypes = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
  if (!allowedTypes.includes(rawFile.type)) {
    ElMessage.error('只能上传 jpg / png / gif / webp 格式的图片')
    return false
  }
  if (rawFile.size / 1024 / 1024 > 2) {
    ElMessage.error('头像图片大小不能超过 2MB')
    return false
  }
  return true
}

/** 自定义上传处理：调用 /api/files/upload 拿到服务器返回的 /uploads/xxx 路径并立刻预览 */
const handleAvatarUpload = async ({ file }) => {
  try {
    const res = await uploadFileApi(file)
    form.avatar = res.data?.url || ''
    ElMessage.success('头像上传成功，点击「保存修改」后生效')
  } catch {
    // 报错已由 request.js 统一弹窗
  }
}

/** 页面初始化时从后端拉取当前用户的最新资料 */
const loadUserProfile = async () => {
  loading.value = true
  try {
    const res = await getUserProfileApi()
    if (res.data) {
      form.username = res.data.username || ''
      form.name = res.data.name || ''
      form.role = res.data.role || ''
      form.email = res.data.email || ''
      form.phone = res.data.phone || ''
      form.avatar = res.data.avatar || ''
    }
  } catch {
    // 报错已由 request.js 处理
  } finally {
    loading.value = false
  }
}

/** 提交修改个人资料：只发送允许修改的 4 个字段，成功后同步刷新顶部栏用户信息 */
const handleSubmit = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const res = await updateUserProfileApi({
      name: form.name.trim(),
      email: form.email ? form.email.trim() : null,
      phone: form.phone ? form.phone.trim() : null,
      avatar: form.avatar || null
    })
    // 关键：同步更新 localStorage 和全局响应式 userInfo，右上角头像和姓名立刻变新！
    if (res.data) updateUser(res.data)
    ElMessage.success(res.message || '个人资料更新成功')
  } catch {
    // 报错已由 request.js 处理
  } finally {
    submitting.value = false
  }
}

// 生命周期钩子：进入个人中心页时自动拉取一次最新资料
onMounted(() => {
  loadUserProfile()
})
</script>

<style scoped>
.avatar-uploader .avatar {
  width: 110px;
  height: 110px;
  display: block;
  object-fit: cover;
}
</style>

<!-- el-upload 内部生成的 .el-upload 容器需要用非 scoped 或 :deep() 才能改到虚线框样式 -->
<style>
.avatar-uploader .el-upload {
  border: 1px dashed var(--el-border-color);
  border-radius: 6px;
  cursor: pointer;
  position: relative;
  overflow: hidden;
  transition: var(--el-transition-duration-fast);
}

.avatar-uploader .el-upload:hover {
  border-color: var(--el-color-primary);
}

.avatar-uploader .avatar-uploader-icon {
  font-size: 26px;
  color: #8c939d;
  width: 110px;
  height: 110px;
  text-align: center;
}
</style>

<!--
  管理员用户管理页面 User.vue（第 13–14 章）
  经典后台 CRUD 页面模板（后面第 15–16 章实验室管理、设备管理完全是同一套结构！）：
  1. 顶部搜索栏：关键词输入（账号/姓名）+ 查询按钮 + 新增按钮
  2. 中间数据表格：<el-table> 展示头像、账号、姓名、角色标签、启禁用状态、操作列（编辑 / 重置密码 / 删除）
  3. 底部分页器：<el-pagination> 切换页码自动重新拉取
  4. 新增/编辑复用弹窗：<el-dialog> 通过 form.id 区分新增与编辑（新增时填密码，编辑时隐藏密码框）
-->
<template>
  <div>
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">用户管理</div>
      </template>

      <!-- 顶部搜索与操作工具栏 -->
      <div style="margin-bottom: 14px; display: flex; gap: 8px; flex-wrap: wrap">
        <el-input
          v-model="params.keywords"
          placeholder="请输入账号或姓名搜索"
          style="width: 240px"
          clearable
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
        <el-button type="success" :icon="Plus" @click="handleCreate">新增用户</el-button>
      </div>

      <!-- 用户数据表格 -->
      <el-table
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
        :data="tableData"
        style="width: 100%"
        v-loading="loading"
        border
      >
        <el-table-column prop="id" label="ID" width="70" align="center" />
        <el-table-column label="头像" width="80" align="center">
          <template #default="{ row }">
            <el-avatar :size="36" :src="row.avatar" style="background-color: #409eff">
              {{ row.name?.slice(0, 1) || '用' }}
            </el-avatar>
          </template>
        </el-table-column>
        <el-table-column prop="username" label="账号" min-width="110" />
        <el-table-column prop="name" label="姓名" min-width="110" />
        <el-table-column prop="role" label="角色" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.role === 'admin' ? 'danger' : 'info'" size="small">
              {{ row.role === 'admin' ? '管理员' : '学生' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="email" label="邮箱" min-width="160" show-overflow-tooltip />
        <el-table-column prop="phone" label="手机号" width="130" />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'danger'" size="small">
              {{ row.status === 1 ? '正常' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link @click="handleEdit(row)">编辑</el-button>
            <el-button type="warning" link @click="handleResetPassword(row)">重置密码</el-button>
            <!-- 不允许删除当前登录的管理员自己 -->
            <el-button
              type="danger"
              link
              :disabled="row.id === userInfo?.id"
              @click="handleDelete(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- 底部分页条 -->
      <div style="margin-top: 14px; display: flex; justify-content: flex-end">
        <el-pagination
          v-model:current-page="params.page"
          v-model:page-size="params.pageSize"
          :page-sizes="[10, 20, 50]"
          :total="total"
          background
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="handleSearch"
        />
      </div>
    </el-card>

    <!-- 新增 / 编辑复用弹窗：根据 form.id 是否有值自动切换标题与表单项 -->
    <el-dialog
      v-model="dialogVisible"
      :title="form.id ? '编辑用户' : '新增用户'"
      width="460px"
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :rules="rules"
        :model="form"
        label-width="80px"
        style="padding-right: 20px; padding-top: 8px"
      >
        <el-form-item label="账号" prop="username">
          <!-- 编辑时锁定账号不可改，新增时可输入 -->
          <el-input
            :disabled="!!form.id"
            v-model="form.username"
            placeholder="请输入账号（2~50字）"
          />
        </el-form-item>

        <!-- 仅新增用户时显示初始密码框；编辑用户时隐藏，如需改密请点列表里的「重置密码」 -->
        <el-form-item v-if="!form.id" label="初始密码" prop="password">
          <el-input
            type="password"
            show-password
            v-model="form.password"
            placeholder="请输入初始密码（至少6位，默认123456）"
          />
        </el-form-item>

        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" placeholder="请输入用户姓名" />
        </el-form-item>

        <el-form-item label="角色" prop="role">
          <el-select v-model="form.role" style="width: 100%" :disabled="form.id === userInfo?.id">
            <el-option label="学生" value="student" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>

        <el-form-item label="邮箱" prop="email">
          <el-input v-model="form.email" placeholder="选填" clearable />
        </el-form-item>

        <el-form-item label="手机号" prop="phone">
          <el-input v-model="form.phone" placeholder="选填（11位手机号）" clearable />
        </el-form-item>

        <el-form-item label="状态">
          <el-radio-group v-model="form.status" :disabled="form.id === userInfo?.id">
            <el-radio :value="1">正常</el-radio>
            <el-radio :value="0">禁用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="formLoading" @click="handleSave">确定</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { Plus, Search } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createUserApi,
  deleteUserApi,
  getUserPageListApi,
  resetUserPasswordApi,
  updateUserApi
} from '@/api/user'
import { useUser } from '@/utils/user'

const { userInfo } = useUser()

// 分页与搜索查询条件
const params = reactive({
  page: 1,
  pageSize: 10,
  keywords: ''
})

const loading = ref(false)
const tableData = ref([])
const total = ref(0)

// 弹窗状态与表单数据
const dialogVisible = ref(false)
const formLoading = ref(false)
const formRef = ref()
const form = reactive({
  id: null,
  username: '',
  password: '',
  name: '',
  role: 'student',
  email: '',
  phone: '',
  status: 1
})

/** 校验初始密码（仅在新增用户弹窗显示此项时触发） */
const validatePassword = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请输入初始密码'))
  } else if (value.length < 6) {
    callback(new Error('密码长度至少 6 位'))
  } else if (new TextEncoder().encode(value).length > 72) {
    callback(new Error('密码过长（UTF-8 不超过 72 字节）'))
  } else {
    callback()
  }
}

const rules = {
  username: [
    { required: true, message: '请输入账号', trigger: 'blur' },
    { min: 2, max: 50, message: '账号长度需在 2~50 个字符之间', trigger: 'blur' }
  ],
  password: [{ validator: validatePassword, trigger: 'blur' }],
  name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
  phone: [{ pattern: /^1[3-9]\d{9}$/, message: '请输入正确的 11 位手机号', trigger: 'blur' }]
}

/** 重置弹窗表单为初始默认值 */
const resetForm = () => {
  Object.assign(form, {
    id: null,
    username: '',
    password: '123456',
    name: '',
    role: 'student',
    email: '',
    phone: '',
    status: 1
  })
}

/** 加载当前页的用户列表 */
const load = async () => {
  loading.value = true
  try {
    const res = await getUserPageListApi({
      page: params.page,
      page_size: params.pageSize,
      keywords: params.keywords || undefined
    })
    tableData.value = res.data?.list || []
    total.value = res.data?.total || 0
  } catch {
    // 报错已由 request.js 统一弹窗
  } finally {
    loading.value = false
  }
}

/** 点击查询或切换每页条数时，必须先回到第 1 页再拉数据 */
const handleSearch = () => {
  params.page = 1
  load()
}

/** 打开新增用户弹窗 */
const handleCreate = () => {
  resetForm()
  dialogVisible.value = true
}

/** 打开编辑用户弹窗并回填当前行数据 */
const handleEdit = (row) => {
  resetForm()
  Object.assign(form, {
    id: row.id,
    username: row.username,
    password: '',
    name: row.name,
    role: row.role,
    email: row.email || '',
    phone: row.phone || '',
    status: row.status
  })
  dialogVisible.value = true
}

/** 提交新增或编辑表单 */
const handleSave = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  formLoading.value = true
  try {
    if (form.id) {
      // 编辑模式：只传可更新的字段
      await updateUserApi(form.id, {
        name: form.name.trim(),
        role: form.role,
        email: form.email ? form.email.trim() : null,
        phone: form.phone ? form.phone.trim() : null,
        status: form.status
      })
      ElMessage.success('更新用户成功')
    } else {
      // 新增模式
      await createUserApi({
        username: form.username.trim(),
        password: form.password,
        name: form.name.trim(),
        role: form.role,
        email: form.email ? form.email.trim() : null,
        phone: form.phone ? form.phone.trim() : null,
        status: form.status
      })
      ElMessage.success('新增用户成功')
    }
    dialogVisible.value = false
    load()
  } catch {
    // 报错已由 request.js 处理
  } finally {
    formLoading.value = false
  }
}

/** 删除指定用户（先弹出危险确认框防止误删） */
const handleDelete = async (row) => {
  try {
    await ElMessageBox.confirm(`确认删除用户「${row.username}（${row.name}）」吗？`, '确认删除', {
      type: 'warning',
      confirmButtonText: '确认删除',
      cancelButtonText: '取消'
    })
    await deleteUserApi(row.id)
    ElMessage.success('删除用户成功')
    // 如果删掉的是当前页最后一条且不在第 1 页，自动退回上一页避免空表
    if (tableData.value.length === 1 && params.page > 1) {
      params.page -= 1
    }
    load()
  } catch {
    // 点取消或接口报错时静默收尾
  }
}

/** 管理员一键重置用户密码为 123456（解决学生忘记密码场景） */
const handleResetPassword = async (row) => {
  try {
    await ElMessageBox.confirm(
      `确认将用户「${row.username}」的密码重置为默认初始密码 123456 吗？`,
      '重置密码',
      { type: 'warning', confirmButtonText: '确认重置', cancelButtonText: '取消' }
    )
    const res = await resetUserPasswordApi(row.id)
    ElMessage.success(res.message || '密码已重置为 123456')
  } catch {
    // 点取消或接口报错时静默收尾
  }
}

onMounted(() => {
  load()
})
</script>

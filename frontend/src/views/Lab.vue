<!--
  管理员实验室管理页面 Lab.vue（第 15 章）
  功能：分页查询、按名称/位置模糊搜索、按开放/关闭状态筛选、新增/编辑实验室（含封面图上传与开放时段选择）、删除
-->
<template>
  <div>
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">实验室管理</div>
      </template>

      <!-- 顶部搜索与筛选栏 -->
      <div style="margin-bottom: 14px; display: flex; gap: 8px; flex-wrap: wrap">
        <el-input
          v-model="params.keywords"
          placeholder="请输入实验室名称或位置"
          style="width: 240px"
          clearable
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-select
          v-model="params.status"
          placeholder="全部状态"
          clearable
          style="width: 130px"
          @change="handleSearch"
        >
          <el-option label="开放中" :value="1" />
          <el-option label="已关闭" :value="0" />
        </el-select>
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
        <el-button type="success" :icon="Plus" @click="handleCreate">新增实验室</el-button>
      </div>

      <!-- 实验室数据表格 -->
      <el-table
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
        :data="tableData"
        style="width: 100%"
        v-loading="loading"
        border
      >
        <el-table-column prop="id" label="ID" width="65" align="center" />
        <el-table-column label="封面图" width="90" align="center">
          <template #default="{ row }">
            <el-image
              v-if="row.img"
              :src="row.img"
              :preview-src-list="[row.img]"
              preview-teleported
              fit="cover"
              style="width: 60px; height: 42px; border-radius: 4px"
            />
            <span v-else style="color: #c0c4cc; font-size: 12px">暂无</span>
          </template>
        </el-table-column>
        <el-table-column prop="name" label="实验室名称" min-width="130" />
        <el-table-column prop="location" label="位置" min-width="120" />
        <el-table-column prop="capacity" label="容量(人)" width="90" align="center" />
        <el-table-column label="开放时段" width="140" align="center">
          <template #default="{ row }">
            {{ row.open_time || '--' }} ~ {{ row.close_time || '--' }}
          </template>
        </el-table-column>
        <el-table-column prop="description" label="简介" min-width="180" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '开放' : '关闭' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link @click="handleEdit(row)">编辑</el-button>
            <el-button type="danger" link @click="handleDelete(row)">删除</el-button>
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

    <!-- 新增 / 编辑实验室弹窗 -->
    <el-dialog
      v-model="dialogVisible"
      :title="form.id ? '编辑实验室' : '新增实验室'"
      width="520px"
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :rules="rules"
        :model="form"
        label-width="90px"
        style="padding-right: 16px; padding-top: 8px"
      >
        <el-form-item label="封面图">
          <el-upload
            :http-request="handleUploadCover"
            :show-file-list="false"
            accept="image/jpeg,image/png,image/gif,image/webp"
            :before-upload="beforeUploadImage"
          >
            <img
              v-if="form.img"
              :src="form.img"
              alt="封面"
              style="
                width: 120px;
                height: 80px;
                object-fit: cover;
                border-radius: 6px;
                border: 1px solid #dcdfe6;
              "
            />
            <el-button v-else type="primary" plain size="small">上传封面图</el-button>
          </el-upload>
        </el-form-item>

        <el-form-item label="实验室名称" prop="name">
          <el-input v-model="form.name" placeholder="如：计算机实验室" />
        </el-form-item>

        <el-form-item label="所在位置" prop="location">
          <el-input v-model="form.location" placeholder="如：信息楼 A301" />
        </el-form-item>

        <el-form-item label="容纳人数" prop="capacity">
          <el-input-number v-model="form.capacity" :min="0" :max="1000" />
        </el-form-item>

        <el-form-item label="开放时段">
          <div style="display: flex; align-items: center; gap: 8px; width: 100%">
            <el-time-select
              v-model="form.open_time"
              start="06:00"
              step="00:30"
              end="22:00"
              placeholder="开放时间"
              style="flex: 1"
            />
            <span>至</span>
            <el-time-select
              v-model="form.close_time"
              :min-time="form.open_time"
              start="06:30"
              step="00:30"
              end="23:00"
              placeholder="关闭时间"
              style="flex: 1"
            />
          </div>
        </el-form-item>

        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio :value="1">开放</el-radio>
            <el-radio :value="0">关闭</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="简介">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="请输入实验室简介与使用注意事项"
          />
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
import { uploadFileApi } from '@/api/file'
import { createLabApi, deleteLabApi, getLabPageListApi, updateLabApi } from '@/api/lab'

const params = reactive({
  page: 1,
  pageSize: 10,
  keywords: '',
  status: null
})

const loading = ref(false)
const tableData = ref([])
const total = ref(0)

const dialogVisible = ref(false)
const formLoading = ref(false)
const formRef = ref()
const form = reactive({
  id: null,
  name: '',
  location: '',
  capacity: 30,
  open_time: '08:00',
  close_time: '21:00',
  img: '',
  status: 1,
  description: ''
})

const rules = {
  name: [{ required: true, message: '请输入实验室名称', trigger: 'blur' }]
}

const resetForm = () => {
  Object.assign(form, {
    id: null,
    name: '',
    location: '',
    capacity: 30,
    open_time: '08:00',
    close_time: '21:00',
    img: '',
    status: 1,
    description: ''
  })
}

const load = async () => {
  loading.value = true
  try {
    const res = await getLabPageListApi({
      page: params.page,
      page_size: params.pageSize,
      keywords: params.keywords || undefined,
      // 注意：status=0 时不能用 || undefined，必须显式判断 null/'' 才能正常筛选已关闭实验室
      status: params.status === null || params.status === '' ? undefined : params.status
    })
    tableData.value = res.data?.list || []
    total.value = res.data?.total || 0
  } catch {
    // 报错已由 request.js 统一提示
  } finally {
    loading.value = false
  }
}

const handleSearch = () => {
  params.page = 1
  load()
}

const beforeUploadImage = (rawFile) => {
  const allowed = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
  if (!allowed.includes(rawFile.type)) {
    ElMessage.error('请上传图片格式文件')
    return false
  }
  if (rawFile.size / 1024 / 1024 > 5) {
    ElMessage.error('封面图大小不能超过 5MB')
    return false
  }
  return true
}

const handleUploadCover = async ({ file }) => {
  try {
    const res = await uploadFileApi(file)
    form.img = res.data?.url || ''
    ElMessage.success('封面图上传成功')
  } catch {
    // 报错已由 request.js 提示
  }
}

const handleCreate = () => {
  resetForm()
  dialogVisible.value = true
}

const handleEdit = (row) => {
  resetForm()
  Object.assign(form, {
    id: row.id,
    name: row.name,
    location: row.location || '',
    capacity: row.capacity ?? 30,
    open_time: row.open_time || '08:00',
    close_time: row.close_time || '21:00',
    img: row.img || '',
    status: row.status,
    description: row.description || ''
  })
  dialogVisible.value = true
}

const handleSave = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  formLoading.value = true
  try {
    const payload = {
      name: form.name.trim(),
      location: form.location ? form.location.trim() : null,
      capacity: form.capacity,
      open_time: form.open_time || null,
      close_time: form.close_time || null,
      img: form.img || null,
      status: form.status,
      description: form.description ? form.description.trim() : null
    }
    if (form.id) {
      await updateLabApi(form.id, payload)
      ElMessage.success('更新实验室成功')
    } else {
      await createLabApi(payload)
      ElMessage.success('新增实验室成功')
    }
    dialogVisible.value = false
    load()
  } catch {
    // 报错已由 request.js 提示
  } finally {
    formLoading.value = false
  }
}

const handleDelete = async (row) => {
  try {
    await ElMessageBox.confirm(`确认删除实验室「${row.name}」吗？`, '确认删除', {
      type: 'warning',
      confirmButtonText: '确认删除',
      cancelButtonText: '取消'
    })
    await deleteLabApi(row.id)
    ElMessage.success('删除实验室成功')
    if (tableData.value.length === 1 && params.page > 1) {
      params.page -= 1
    }
    load()
  } catch {
    // 取消或报错静默收尾
  }
}

onMounted(() => {
  load()
})
</script>

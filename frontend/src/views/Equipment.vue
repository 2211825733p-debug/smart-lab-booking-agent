<!--
  管理员实验室设备管理页面 Equipment.vue（第 16 章）
  特点：
  1. 顶部支持按「所属实验室下拉框」+「设备名称/型号关键词」组合筛选
  2. 列表直接展示后端通过 joinedload 一次性带出的 lab_name（无 N+1 查询）
  3. 弹窗支持选择所属实验室、上传设备图片、配置型号规格、数量与正常/维修状态
-->
<template>
  <div>
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">设备列表管理</div>
      </template>

      <!-- 搜索与按实验室筛选栏 -->
      <div style="margin-bottom: 14px; display: flex; gap: 8px; flex-wrap: wrap">
        <el-select
          v-model="params.lab_id"
          placeholder="全部实验室"
          clearable
          style="width: 180px"
          @change="handleSearch"
        >
          <el-option v-for="lab in labOptions" :key="lab.id" :label="lab.name" :value="lab.id" />
        </el-select>
        <el-input
          v-model="params.keywords"
          placeholder="请输入设备名称或型号规格"
          style="width: 240px"
          clearable
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
        <el-button type="success" :icon="Plus" @click="handleCreate">新增设备</el-button>
      </div>

      <!-- 设备表格 -->
      <el-table
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
        :data="tableData"
        style="width: 100%"
        v-loading="loading"
        border
      >
        <el-table-column prop="id" label="ID" width="65" align="center" />
        <el-table-column label="图片" width="90" align="center">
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
        <el-table-column prop="name" label="设备名称" min-width="140" />
        <!-- lab_name 由后端 SQLAlchemy joinedload(Equipment.lab) 预加载拼出 -->
        <el-table-column prop="lab_name" label="所属实验室" min-width="120" />
        <el-table-column prop="spec" label="型号规格" min-width="140" show-overflow-tooltip />
        <el-table-column prop="quantity" label="数量" width="75" align="center" />
        <el-table-column prop="description" label="说明" min-width="180" show-overflow-tooltip />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'warning'" size="small">
              {{ row.status === 1 ? '正常' : '维修中' }}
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

      <!-- 分页 -->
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

    <!-- 新增 / 编辑设备弹窗 -->
    <el-dialog
      v-model="dialogVisible"
      :title="form.id ? '编辑设备' : '新增设备'"
      width="500px"
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :rules="rules"
        :model="form"
        label-width="90px"
        style="padding-right: 16px; padding-top: 8px"
      >
        <el-form-item label="所属实验室" prop="lab_id">
          <el-select v-model="form.lab_id" placeholder="请选择所属实验室" style="width: 100%">
            <el-option v-for="lab in labOptions" :key="lab.id" :label="lab.name" :value="lab.id" />
          </el-select>
        </el-form-item>

        <el-form-item label="设备图片">
          <el-upload
            :http-request="handleUploadImg"
            :show-file-list="false"
            accept="image/jpeg,image/png,image/gif,image/webp"
            :before-upload="beforeUploadImage"
          >
            <img
              v-if="form.img"
              :src="form.img"
              alt="设备图"
              style="
                width: 120px;
                height: 80px;
                object-fit: cover;
                border-radius: 6px;
                border: 1px solid #dcdfe6;
              "
            />
            <el-button v-else type="primary" plain size="small">上传设备图片</el-button>
          </el-upload>
        </el-form-item>

        <el-form-item label="设备名称" prop="name">
          <el-input v-model="form.name" placeholder="如：电子显微镜" />
        </el-form-item>

        <el-form-item label="型号规格">
          <el-input v-model="form.spec" placeholder="如：JSM-7900F" />
        </el-form-item>

        <el-form-item label="数量" prop="quantity">
          <el-input-number v-model="form.quantity" :min="1" :max="1000" />
        </el-form-item>

        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio :value="1">正常</el-radio>
            <el-radio :value="0">维修中</el-radio>
          </el-radio-group>
        </el-form-item>

        <el-form-item label="使用说明">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="选填" />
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
  createEquipmentApi,
  deleteEquipmentApi,
  getEquipmentPageListApi,
  updateEquipmentApi
} from '@/api/equipment'
import { uploadFileApi } from '@/api/file'
import { getLabPageListApi } from '@/api/lab'

const params = reactive({
  page: 1,
  pageSize: 10,
  lab_id: null,
  keywords: ''
})

const loading = ref(false)
const tableData = ref([])
const total = ref(0)
// 所属实验室下拉选项列表
const labOptions = ref([])

const dialogVisible = ref(false)
const formLoading = ref(false)
const formRef = ref()
const form = reactive({
  id: null,
  lab_id: null,
  name: '',
  spec: '',
  quantity: 1,
  status: 1,
  img: '',
  description: ''
})

const rules = {
  lab_id: [{ required: true, message: '请选择所属实验室', trigger: 'change' }],
  name: [{ required: true, message: '请输入设备名称', trigger: 'blur' }]
}

const resetForm = () => {
  Object.assign(form, {
    id: null,
    lab_id: null,
    name: '',
    spec: '',
    quantity: 1,
    status: 1,
    img: '',
    description: ''
  })
}

/** 加载全部实验室作为下拉筛选与新建设备时的选择项 */
const loadLabOptions = async () => {
  try {
    const res = await getLabPageListApi({ page: 1, page_size: 100 })
    labOptions.value = res.data?.list || []
  } catch {
    labOptions.value = []
  }
}

const load = async () => {
  loading.value = true
  try {
    const res = await getEquipmentPageListApi({
      page: params.page,
      page_size: params.pageSize,
      lab_id: params.lab_id || undefined,
      keywords: params.keywords || undefined
    })
    tableData.value = res.data?.list || []
    total.value = res.data?.total || 0
  } catch {
    // 报错已由 request.js 处理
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
    ElMessage.error('图片大小不能超过 5MB')
    return false
  }
  return true
}

const handleUploadImg = async ({ file }) => {
  try {
    const res = await uploadFileApi(file)
    form.img = res.data?.url || ''
    ElMessage.success('设备图片上传成功')
  } catch {
    // 报错已由 request.js 处理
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
    lab_id: row.lab_id,
    name: row.name,
    spec: row.spec || '',
    quantity: row.quantity ?? 1,
    status: row.status,
    img: row.img || '',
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
      lab_id: form.lab_id,
      name: form.name.trim(),
      spec: form.spec ? form.spec.trim() : null,
      quantity: form.quantity,
      status: form.status,
      img: form.img || null,
      description: form.description ? form.description.trim() : null
    }
    if (form.id) {
      await updateEquipmentApi(form.id, payload)
      ElMessage.success('更新设备成功')
    } else {
      await createEquipmentApi(payload)
      ElMessage.success('新增设备成功')
    }
    dialogVisible.value = false
    load()
  } catch {
    // 报错已由 request.js 处理
  } finally {
    formLoading.value = false
  }
}

const handleDelete = async (row) => {
  try {
    await ElMessageBox.confirm(`确认删除设备「${row.name}」吗？`, '确认删除', {
      type: 'warning',
      confirmButtonText: '确认删除',
      cancelButtonText: '取消'
    })
    await deleteEquipmentApi(row.id)
    ElMessage.success('删除设备成功')
    if (tableData.value.length === 1 && params.page > 1) {
      params.page -= 1
    }
    load()
  } catch {
    // 取消或报错静默收尾
  }
}

onMounted(() => {
  loadLabOptions()
  load()
})
</script>

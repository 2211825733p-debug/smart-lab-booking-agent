<!--
  学生端「指定实验室的设备列表」页面 LabEquipment.vue（第 17–18 章）
  第 18 章升级：点击「预约设备」打开通用预约弹窗 ReserveDialog，传入 labId + equipmentId 提交预约
-->
<template>
  <div>
    <el-card shadow="never">
      <template #header>
        <div style="display: flex; align-items: center; justify-content: space-between">
          <div style="display: flex; align-items: center; gap: 10px">
            <el-button size="small" @click="router.push('/manager/lablist')"
              >← 返回实验室列表</el-button
            >
            <span style="font-size: 16px; font-weight: bold">
              {{ labInfo.name ? `${labInfo.name} · 设备列表` : '实验室设备列表' }}
            </span>
          </div>
          <el-tag v-if="labInfo.open_time && labInfo.close_time" type="info" size="small">
            开放时段：{{ labInfo.open_time }} ~ {{ labInfo.close_time }}
          </el-tag>
        </div>
      </template>

      <div style="margin-bottom: 14px; display: flex; gap: 8px">
        <el-input
          v-model="params.keywords"
          placeholder="搜索设备名称或型号"
          style="width: 240px"
          clearable
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
      </div>

      <el-table
        :header-cell-style="{ backgroundColor: '#f5f7fa', color: '#333' }"
        :data="tableData"
        style="width: 100%"
        v-loading="loading"
        border
      >
        <el-table-column prop="name" label="设备名称" min-width="140" />
        <el-table-column prop="lab_name" label="所属实验室" min-width="120" />
        <el-table-column prop="spec" label="型号规格" min-width="150" />
        <el-table-column prop="quantity" label="数量" width="80" align="center" />
        <el-table-column
          prop="description"
          label="使用说明"
          min-width="200"
          show-overflow-tooltip
        />
        <el-table-column prop="status" label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'warning'" size="small">
              {{ row.status === 1 ? '可预约' : '维修中' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120" align="center">
          <template #default="{ row }">
            <el-button
              size="small"
              type="primary"
              :disabled="row.status !== 1"
              @click="handleOpenReserve(row)"
            >
              预约设备
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div style="margin-top: 14px; display: flex; justify-content: flex-end">
        <el-pagination
          v-model:current-page="params.page"
          v-model:page-size="params.pageSize"
          :total="total"
          background
          layout="total, prev, pager, next"
          @current-change="load"
        />
      </div>
    </el-card>

    <!-- 复用通用预约弹窗组件 -->
    <ReserveDialog ref="reserveDialogRef" />
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import { getEquipmentPageListApi } from '@/api/equipment'
import { getLabDetailApi } from '@/api/lab'
import ReserveDialog from '@/components/ReserveDialog.vue'

const route = useRoute()
const router = useRouter()
const reserveDialogRef = ref()

const labId = route.query.lab_id ? Number(route.query.lab_id) : undefined
const labInfo = reactive({
  name: route.query.lab_name || '',
  open_time: route.query.open_time || '',
  close_time: route.query.close_time || ''
})

const params = reactive({
  page: 1,
  pageSize: 10,
  keywords: ''
})

const loading = ref(false)
const tableData = ref([])
const total = ref(0)

/** 若直接刷新页面导致 query 里缺开放时间，则从后端补查一次实验室详情 */
const loadLabInfo = async () => {
  if (!labId || (labInfo.open_time && labInfo.close_time)) return
  try {
    const res = await getLabDetailApi(labId)
    if (res.data) {
      labInfo.name = res.data.name
      labInfo.open_time = res.data.open_time || ''
      labInfo.close_time = res.data.close_time || ''
    }
  } catch {
    // 忽略
  }
}

const load = async () => {
  loading.value = true
  try {
    const res = await getEquipmentPageListApi({
      page: params.page,
      page_size: params.pageSize,
      lab_id: labId,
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

/** 打开预约指定设备的弹窗（同时传入 labId 与 equipmentId） */
const handleOpenReserve = (row) => {
  reserveDialogRef.value.open({
    labId: row.lab_id,
    labName: row.lab_name || labInfo.name,
    openTime: labInfo.open_time,
    closeTime: labInfo.close_time,
    equipmentId: row.id,
    equipmentName: row.name
  })
}

onMounted(() => {
  loadLabInfo()
  load()
})
</script>

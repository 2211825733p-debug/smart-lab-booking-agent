<!--
  学生端实验室列表页面 LabList.vue（第 17–18 章）
  第 18 章升级：点击「预约实验室」打开通用预约弹窗 ReserveDialog，真正提交预约到 MySQL
-->
<template>
  <div>
    <el-card shadow="never">
      <template #header>
        <div style="font-size: 16px; font-weight: bold">实验室列表</div>
      </template>

      <!-- 搜索栏 -->
      <div style="margin-bottom: 16px; display: flex; gap: 8px">
        <el-input
          v-model="params.keywords"
          placeholder="搜索实验室名称或位置"
          style="width: 260px"
          clearable
          @keyup.enter="handleSearch"
          @clear="handleSearch"
        />
        <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
      </div>

      <!-- 卡片网格展示开放中的实验室 -->
      <div v-loading="loading">
        <el-empty v-if="!loading && tableData.length === 0" description="暂无符合条件的实验室" />
        <el-row :gutter="16" v-else>
          <el-col
            v-for="lab in tableData"
            :key="lab.id"
            :xs="24"
            :sm="12"
            :md="8"
            style="margin-bottom: 16px"
          >
            <el-card shadow="hover" body-style="padding: 16px">
              <div
                style="
                  display: flex;
                  justify-content: space-between;
                  align-items: center;
                  margin-bottom: 10px;
                "
              >
                <span style="font-size: 17px; font-weight: bold; color: #303133">{{
                  lab.name
                }}</span>
                <el-tag :type="lab.status === 1 ? 'success' : 'info'" size="small">
                  {{ lab.status === 1 ? '开放中' : '已关闭' }}
                </el-tag>
              </div>

              <div style="font-size: 13px; color: #606266; line-height: 1.8">
                <div><strong>位置：</strong>{{ lab.location || '待定' }}</div>
                <div><strong>容纳人数：</strong>{{ lab.capacity }} 人</div>
                <div>
                  <strong>开放时段：</strong>{{ lab.open_time || '--' }} ~
                  {{ lab.close_time || '--' }}
                  <el-tag
                    v-if="lab.name === '化学实验室'"
                    size="small"
                    type="warning"
                    style="margin-left: 6px"
                  >
                    周末闭馆
                  </el-tag>
                  <el-tag
                    v-else-if="lab.name === '计算机实验室'"
                    size="small"
                    type="info"
                    style="margin-left: 6px"
                  >
                    周末 09:00–17:00
                  </el-tag>
                </div>
                <div style="color: #909399; margin-top: 6px; min-height: 40px">
                  {{ lab.description || '暂无简介' }}
                </div>
              </div>

              <div style="margin-top: 14px; display: flex; gap: 8px; justify-content: flex-end">
                <el-button size="small" @click="goToEquipments(lab)">查看设备</el-button>
                <el-button
                  size="small"
                  type="primary"
                  :disabled="lab.status !== 1"
                  @click="handleOpenReserve(lab)"
                >
                  预约实验室
                </el-button>
              </div>
            </el-card>
          </el-col>
        </el-row>
      </div>

      <!-- 底部分页 -->
      <div style="margin-top: 8px; display: flex; justify-content: flex-end">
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
import { useRouter } from 'vue-router'
import { Search } from '@element-plus/icons-vue'
import { getLabPageListApi } from '@/api/lab'
import ReserveDialog from '@/components/ReserveDialog.vue'

const router = useRouter()
const reserveDialogRef = ref()

const params = reactive({
  page: 1,
  pageSize: 9,
  keywords: ''
})

const loading = ref(false)
const tableData = ref([])
const total = ref(0)

const load = async () => {
  loading.value = true
  try {
    const res = await getLabPageListApi({
      page: params.page,
      page_size: params.pageSize,
      keywords: params.keywords || undefined,
      status: 1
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

/** 跳转到设备页并带上实验室 ID、名称与开放时段 */
const goToEquipments = (lab) => {
  router.push({
    path: '/manager/lab-equipment',
    query: {
      lab_id: lab.id,
      lab_name: lab.name,
      open_time: lab.open_time || '',
      close_time: lab.close_time || ''
    }
  })
}

/** 打开预约整间实验室弹窗（不传 equipmentId） */
const handleOpenReserve = (lab) => {
  reserveDialogRef.value.open({
    labId: lab.id,
    labName: lab.name,
    openTime: lab.open_time,
    closeTime: lab.close_time,
    equipmentId: null
  })
}

onMounted(() => {
  load()
})
</script>

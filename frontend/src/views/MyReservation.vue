<!--
  我的预约页面 MyReservation.vue（第 19 章）
  功能：
  1. 展示当前登录用户本人的所有预约记录（支持按状态筛选、分页查看）
  2. 区分展示「实验室」与「设备」两种预约类型及 4 种状态彩色徽章
  3. 对「待审核（status === 0）」记录提供「取消预约」按钮，带二次确认弹窗
-->
<template>
  <div>
    <!-- 顶部筛选栏 -->
    <el-card shadow="never" style="margin-bottom: 16px">
      <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">
        <span style="font-size: 16px; font-weight: bold; margin-right: auto">我的预约记录</span>

        <!-- 按状态筛选：注意数字 0 是合法状态值，不能用假值判断 -->
        <el-select
          v-model="query.status"
          placeholder="全部状态"
          clearable
          style="width: 150px"
          @change="handleSearch"
        >
          <el-option label="待审核" :value="0" />
          <el-option label="已通过" :value="1" />
          <el-option label="已拒绝" :value="2" />
          <el-option label="已取消" :value="3" />
        </el-select>

        <el-button type="primary" icon="Search" @click="handleSearch">查询</el-button>
        <el-button icon="Refresh" @click="handleReset">重置</el-button>
      </div>
    </el-card>

    <!-- 预约数据表格 -->
    <el-card shadow="never">
      <el-table :data="tableData" v-loading="loading" stripe border style="width: 100%">
        <el-table-column prop="id" label="编号" width="75" align="center" />

        <el-table-column label="预约类型" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="row.type === '设备' ? 'warning' : 'primary'" size="small">
              {{ row.type }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column prop="lab_name" label="实验室" min-width="140" show-overflow-tooltip />

        <el-table-column label="预约设备" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.equipment_name || '—（整间实验室）' }}
          </template>
        </el-table-column>

        <el-table-column prop="date" label="预约日期" width="120" align="center" />

        <el-table-column label="预约时段" width="140" align="center">
          <template #default="{ row }"> {{ row.start_time }} ~ {{ row.end_time }} </template>
        </el-table-column>

        <el-table-column prop="remark" label="用途备注" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.remark || '—' }}
          </template>
        </el-table-column>

        <el-table-column prop="audit_remark" label="审核备注" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.audit_remark || '—' }}
          </template>
        </el-table-column>

        <el-table-column label="审核状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="statusMeta(row.status).tagType" size="small">
              {{ statusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="提交时间" width="170" align="center">
          <template #default="{ row }">
            {{ formatDateTime(row.create_time) }}
          </template>
        </el-table-column>

        <el-table-column label="操作" width="110" align="center" fixed="right">
          <template #default="{ row }">
            <!-- 仅「待审核(0)」状态的预约允许学生主动取消 -->
            <el-button
              v-if="row.status === 0"
              type="danger"
              link
              size="small"
              @click="handleCancel(row)"
            >
              取消预约
            </el-button>
            <span v-else style="color: #c0c4cc; font-size: 13px">不可操作</span>
          </template>
        </el-table-column>
      </el-table>

      <!-- 空数据引导提示 -->
      <el-empty
        v-if="!loading && tableData.length === 0"
        description="暂无预约记录，去实验室列表看看吧"
        style="margin-top: 12px"
      />

      <!-- 分页组件 -->
      <div style="display: flex; justify-content: flex-end; margin-top: 16px">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.page_size"
          :page-sizes="[5, 10, 20, 50]"
          :total="total"
          layout="total, sizes, prev, pager, next, jumper"
          @size-change="handleSizeChange"
          @current-change="loadList"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cancelReservationApi, getReservationListApi } from '@/api/reservation'

// 列表数据与加载态
const tableData = ref([])
const total = ref(0)
const loading = ref(false)

// 查询参数（only_mine: true 保证无论学生还是管理员打开「我的预约」，都只展示本人的记录）
const query = reactive({
  page: 1,
  page_size: 10,
  status: null
})

// 状态码 -> 展示文案与 Element Plus 标签颜色映射表
const STATUS_MAP = {
  0: { label: '待审核', tagType: 'warning' },
  1: { label: '已通过', tagType: 'success' },
  2: { label: '已拒绝', tagType: 'danger' },
  3: { label: '已取消', tagType: 'info' }
}

const statusMeta = (status) => STATUS_MAP[status] || { label: '未知', tagType: 'info' }

/**
 * 将后端 ISO 时间字符串格式化为 YYYY-MM-DD HH:mm:ss
 */
const formatDateTime = (val) => {
  if (!val) return '—'
  return String(val).replace('T', ' ').slice(0, 19)
}

/**
 * 调用后端分页查询接口加载当前用户的预约列表
 */
const loadList = async () => {
  loading.value = true
  try {
    const params = {
      page: query.page,
      page_size: query.page_size,
      only_mine: true
    }
    // 只有明确选了某个状态（包括 0）才把 status 参数传给后端
    if (query.status !== null && query.status !== '') {
      params.status = query.status
    }
    const res = await getReservationListApi(params)
    tableData.value = res.data.list || []
    total.value = res.data.total || 0
  } catch {
    // Axios 拦截器已统一弹窗提示，这里静默吞掉避免未捕获 Promise 告警
  } finally {
    loading.value = false
  }
}

const handleSearch = () => {
  // 切换筛选条件时必须把页码重置为 1，防止停在旧页码显示空表
  query.page = 1
  loadList()
}

const handleReset = () => {
  query.status = null
  query.page = 1
  loadList()
}

const handleSizeChange = () => {
  query.page = 1
  loadList()
}

/**
 * 取消待审核预约（带确认弹窗）
 */
const handleCancel = async (row) => {
  const targetName = row.equipment_name ? `${row.lab_name} - ${row.equipment_name}` : row.lab_name
  try {
    await ElMessageBox.confirm(
      `确认取消「${targetName}」（${row.date} ${row.start_time}~${row.end_time}）的预约申请吗？取消后时段将立刻释放。`,
      '取消预约确认',
      {
        type: 'warning',
        confirmButtonText: '确认取消',
        cancelButtonText: '再想想'
      }
    )
    await cancelReservationApi(row.id)
    ElMessage.success('预约已取消')
    loadList()
  } catch (err) {
    // 用户点“再想想”会抛出 'cancel'，无需当报错处理
    if (err !== 'cancel' && err !== 'close') {
      console.error(err)
    }
  }
}

onMounted(() => {
  loadList()
})
</script>

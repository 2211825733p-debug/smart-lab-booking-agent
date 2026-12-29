<!--
  预约审核管理页面 AuditReservation.vue（第 19 章 · 管理员专属）
  功能：
  1. 查看全站所有用户的实验室/设备预约申请（展示预约人姓名）
  2. 支持按「审核状态」与「所属实验室」组合筛选
  3. 对「待审核（status === 0）」记录提供「通过」与「拒绝」审核按钮（带二次确认）
-->
<template>
  <div>
    <!-- 顶部组合筛选栏 -->
    <el-card shadow="never" style="margin-bottom: 16px">
      <div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">
        <span style="font-size: 16px; font-weight: bold; margin-right: auto">预约审核管理</span>

        <!-- 按实验室筛选 -->
        <el-select
          v-model="query.lab_id"
          placeholder="全部实验室"
          clearable
          style="width: 180px"
          @change="handleSearch"
        >
          <el-option v-for="lab in labOptions" :key="lab.id" :label="lab.name" :value="lab.id" />
        </el-select>

        <!-- 按状态筛选 -->
        <el-select
          v-model="query.status"
          placeholder="全部状态"
          clearable
          style="width: 140px"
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

    <!-- 全站预约审核表格 -->
    <el-card shadow="never">
      <el-table :data="tableData" v-loading="loading" stripe border style="width: 100%">
        <el-table-column prop="id" label="编号" width="75" align="center" />
        <el-table-column prop="user_name" label="预约人" width="110" show-overflow-tooltip />

        <el-table-column label="类型" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="row.type === '设备' ? 'warning' : 'primary'" size="small">
              {{ row.type }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column prop="lab_name" label="实验室" min-width="135" show-overflow-tooltip />

        <el-table-column label="设备" min-width="145" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.equipment_name || '—（整间实验室）' }}
          </template>
        </el-table-column>

        <el-table-column prop="date" label="预约日期" width="115" align="center" />

        <el-table-column label="预约时段" width="135" align="center">
          <template #default="{ row }"> {{ row.start_time }} ~ {{ row.end_time }} </template>
        </el-table-column>

        <el-table-column prop="remark" label="用途备注" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.remark || '—' }}
          </template>
        </el-table-column>

        <el-table-column prop="audit_remark" label="审核备注" min-width="130" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.audit_remark || '—' }}
          </template>
        </el-table-column>

        <el-table-column label="状态" width="95" align="center">
          <template #default="{ row }">
            <el-tag :type="statusMeta(row.status).tagType" size="small">
              {{ statusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="提交时间" width="165" align="center">
          <template #default="{ row }">
            {{ formatDateTime(row.create_time) }}
          </template>
        </el-table-column>

        <el-table-column label="审核操作" width="140" align="center" fixed="right">
          <template #default="{ row }">
            <!-- 仅「待审核(0)」状态的申请显示通过/拒绝按钮 -->
            <template v-if="row.status === 0">
              <el-button type="success" link size="small" @click="handleAudit(row, 1)">
                通过
              </el-button>
              <el-button type="danger" link size="small" @click="handleAudit(row, 2)">
                拒绝
              </el-button>
            </template>
            <span v-else style="color: #c0c4cc; font-size: 13px">已处理</span>
          </template>
        </el-table-column>
      </el-table>

      <!-- 空状态引导 -->
      <el-empty
        v-if="!loading && tableData.length === 0"
        description="当前筛选条件下暂无预约记录"
        style="margin-top: 12px"
      />

      <!-- 分页 -->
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
import { getLabPageListApi } from '@/api/lab'
import { auditReservationApi, getReservationListApi } from '@/api/reservation'

const tableData = ref([])
const total = ref(0)
const loading = ref(false)
const labOptions = ref([])

const query = reactive({
  page: 1,
  page_size: 10,
  lab_id: null,
  status: null
})

const STATUS_MAP = {
  0: { label: '待审核', tagType: 'warning' },
  1: { label: '已通过', tagType: 'success' },
  2: { label: '已拒绝', tagType: 'danger' },
  3: { label: '已取消', tagType: 'info' }
}

const statusMeta = (status) => STATUS_MAP[status] || { label: '未知', tagType: 'info' }

const formatDateTime = (val) => {
  if (!val) return '—'
  return String(val).replace('T', ' ').slice(0, 19)
}

/**
 * 加载实验室下拉选项，供管理员按实验室筛选预约
 */
const loadLabOptions = async () => {
  try {
    const res = await getLabPageListApi({ page: 1, page_size: 100 })
    labOptions.value = res.data.list || []
  } catch {
    // Axios 拦截器已统一提示
  }
}

/**
 * 加载全站预约审核列表（不传 only_mine，管理员默认看到所有用户的预约）
 */
const loadList = async () => {
  loading.value = true
  try {
    const params = {
      page: query.page,
      page_size: query.page_size
    }
    if (query.lab_id !== null && query.lab_id !== '') {
      params.lab_id = query.lab_id
    }
    if (query.status !== null && query.status !== '') {
      params.status = query.status
    }
    const res = await getReservationListApi(params)
    tableData.value = res.data.list || []
    total.value = res.data.total || 0
  } catch {
    // Axios 拦截器已统一提示
  } finally {
    loading.value = false
  }
}

const handleSearch = () => {
  query.page = 1
  loadList()
}

const handleReset = () => {
  query.lab_id = null
  query.status = null
  query.page = 1
  loadList()
}

const handleSizeChange = () => {
  query.page = 1
  loadList()
}

/**
 * 执行审核操作（1-通过 / 2-拒绝）
 */
const handleAudit = async (row, targetStatus) => {
  const actionText = targetStatus === 1 ? '通过' : '拒绝'
  const targetName = row.equipment_name ? `${row.lab_name} - ${row.equipment_name}` : row.lab_name
  try {
    let auditRemark = ''
    if (targetStatus === 2) {
      // 拒绝时支持管理员选填拒绝原因，方便学生与 AI 助手核实真实原因
      const { value } = await ElMessageBox.prompt(
        `确认【拒绝】「${row.user_name || '该用户'}」预约「${targetName}」（${row.date} ${row.start_time}~${row.end_time}）的申请吗？可填写拒绝原因（选填）：`,
        '预约审核 - 拒绝',
        {
          confirmButtonText: '确认拒绝',
          cancelButtonText: '取消',
          inputPlaceholder: '如：该时段有学院课程安排（选填）',
          inputValidator: (val) => (!val || val.length <= 255 ? true : '审核备注不能超过 255 字')
        }
      )
      auditRemark = value || ''
    } else {
      await ElMessageBox.confirm(
        `确认【${actionText}】「${row.user_name || '该用户'}」预约「${targetName}」（${row.date} ${row.start_time}~${row.end_time}）的申请吗？`,
        `预约审核 - ${actionText}`,
        {
          type: 'success',
          confirmButtonText: `确认${actionText}`,
          cancelButtonText: '取消'
        }
      )
    }
    await auditReservationApi(row.id, targetStatus, auditRemark)
    ElMessage.success(targetStatus === 1 ? '审核已通过' : '已拒绝该预约申请')
    loadList()
  } catch (err) {
    if (err !== 'cancel' && err !== 'close') {
      console.error(err)
    }
  }
}

onMounted(() => {
  loadLabOptions()
  loadList()
})
</script>

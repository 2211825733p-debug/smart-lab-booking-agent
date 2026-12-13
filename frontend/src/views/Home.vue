<!--
  系统首页看板 Home.vue（第 26 章 · 全项目收官完全体！）
  功能：
  1. 顶部欢迎横幅：展示当前登录用户姓名、角色身份、AI 助手接入状态与「打开 AI 智能助手」「刷新数据」入口
  2. 4 张实时统计卡片（一次调用 GET /api/dashboard/stats 聚合获取，按管理员/学生自动切换口径，支持点击直达对应页面）
  3. 系统三大核心能力总览（全栈预约 + RAG 知识库 + LangGraph 流式 Agent）与角色专属快捷入口
  4. 最近 5 条预约动态实时表格（管理员看全站最新申请，学生看本人近期预约状态）
-->
<template>
  <div v-loading="loading">
    <!-- 1. 顶部欢迎横幅卡片 -->
    <el-card shadow="never" style="margin-bottom: 16px">
      <div class="banner-wrap">
        <div>
          <div class="banner-title">你好，{{ userInfo?.name || '同学' }} 👋</div>
          <div class="banner-subtitle">
            欢迎使用智能实验室预约系统 · 当前身份：
            <el-tag :type="isAdmin ? 'danger' : 'success'" size="small" style="margin: 0 4px">
              {{ isAdmin ? '管理员' : '学生' }}
            </el-tag>
            · AI Agent 状态：
            <el-tag :type="stats.ai_configured ? 'success' : 'warning'" size="small">
              {{ isDemoMode ? '本地规则模拟' : stats.ai_configured ? '已配置模型服务' : '待配置模型服务' }}
            </el-tag>
          </div>
        </div>

        <div class="banner-actions">
          <el-button icon="Refresh" @click="loadStats">刷新数据</el-button>
          <el-button type="primary" icon="ChatDotRound" @click="router.push('/manager/ai-chat')">
            打开 AI 智能助手
          </el-button>
        </div>
      </div>
    </el-card>

    <!-- 2. 四张核心实时统计卡片 -->
    <el-row :gutter="16" style="margin-bottom: 4px">
      <el-col
        v-for="card in statCards"
        :key="card.title"
        :xs="24"
        :sm="12"
        :md="6"
        style="margin-bottom: 16px"
      >
        <el-card
          shadow="hover"
          class="stat-card"
          :style="{ borderTop: `3px solid ${card.color}` }"
          @click="card.path && router.push(card.path)"
        >
          <div class="stat-top">
            <span class="stat-title">{{ card.title }}</span>
            <el-icon :size="20" :color="card.color">
              <component :is="card.icon" />
            </el-icon>
          </div>
          <div class="stat-value" :style="{ color: card.color }">
            {{ card.value }}
          </div>
          <div class="stat-sub">{{ card.sub }}</div>
        </el-card>
      </el-col>
    </el-row>

    <!-- 3. 最近预约动态 + 快捷入口（左右分栏） -->
    <el-row :gutter="16" style="margin-bottom: 16px">
      <!-- 左侧：最近 5 条预约动态 -->
      <el-col :xs="24" :lg="16" style="margin-bottom: 16px">
        <el-card shadow="never">
          <template #header>
            <div class="section-header">
              <span class="section-title">
                {{ isAdmin ? '全站近期预约动态（最近 5 条）' : '我的近期预约动态（最近 5 条）' }}
              </span>
              <el-button
                type="primary"
                link
                @click="
                  router.push(isAdmin ? '/manager/reservation-audit' : '/manager/my-reservation')
                "
              >
                查看全部 →
              </el-button>
            </div>
          </template>

          <el-table
            v-if="stats.recent_reservations.length > 0"
            :data="stats.recent_reservations"
            stripe
            size="small"
            style="width: 100%"
          >
            <el-table-column v-if="isAdmin" prop="user_name" label="预约人" width="95" />
            <el-table-column label="类型" width="76" align="center">
              <template #default="{ row }">
                <el-tag :type="row.type === '设备' ? 'warning' : 'primary'" size="small">
                  {{ row.type }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="lab_name" label="实验室" min-width="120" show-overflow-tooltip />
            <el-table-column label="设备" min-width="120" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.equipment_name || '整间实验室' }}
              </template>
            </el-table-column>
            <el-table-column label="预约时间" width="175" align="center">
              <template #default="{ row }">
                {{ row.date }} {{ row.start_time }}~{{ row.end_time }}
              </template>
            </el-table-column>
            <el-table-column label="状态" width="85" align="center">
              <template #default="{ row }">
                <el-tag :type="statusMeta(row.status).tagType" size="small">
                  {{ statusMeta(row.status).label }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>

          <el-empty v-else description="暂无预约动态，可以去实验室列表或找 AI 助手帮您预约">
            <el-button type="primary" size="small" @click="router.push('/manager/ai-chat')">
              让 AI 助手帮我预约
            </el-button>
          </el-empty>
        </el-card>
      </el-col>

      <!-- 右侧：角色专属快捷入口 + 系统能力简介 -->
      <el-col :xs="24" :lg="8" style="margin-bottom: 16px">
        <el-card shadow="never" style="margin-bottom: 16px">
          <template #header>
            <span class="section-title">快捷功能入口</span>
          </template>
          <div class="shortcut-grid">
            <el-button
              v-for="item in shortcuts"
              :key="item.path"
              :type="item.type || 'default'"
              plain
              @click="router.push(item.path)"
            >
              <el-icon style="margin-right: 4px"><component :is="item.icon" /></el-icon>
              {{ item.label }}
            </el-button>
          </div>
        </el-card>

        <el-card shadow="never">
          <template #header>
            <span class="section-title">系统核心架构能力</span>
          </template>
          <div class="feature-list">
            <div v-for="feat in FEATURES" :key="feat.title" class="feature-item">
              <div class="feature-title">{{ feat.title }}</div>
              <div class="feature-desc">{{ feat.desc }}</div>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getDashboardStatsApi } from '@/api/dashboard'
import { useUser } from '@/utils/user'

const router = useRouter()
const { userInfo } = useUser()

const loading = ref(false)
const isAdmin = computed(() => userInfo.value?.role === 'admin')

const stats = reactive({
  open_lab_count: 0,
  total_lab_count: 0,
  normal_equipment_count: 0,
  total_equipment_count: 0,
  pending_reservation_count: 0,
  approved_reservation_count: 0,
  total_reservation_count: 0,
  user_count: null,
  ai_configured: false,
  recent_reservations: []
})

// 4 张顶部统计卡片：自动按管理员 / 学生身份展示最关心的实时指标
const statCards = computed(() => {
  const labCard = {
    title: '开放中实验室',
    value: `${stats.open_lab_count} / ${stats.total_lab_count}`,
    sub: '点击查看实验室详情',
    icon: 'House',
    color: '#409eff',
    path: isAdmin.value ? '/manager/lab' : '/manager/lablist'
  }

  const eqCard = {
    title: '正常可用设备',
    value: `${stats.normal_equipment_count} / ${stats.total_equipment_count}`,
    sub: '实时同步设备维修状态',
    icon: 'Setting',
    color: '#10b981',
    path: isAdmin.value ? '/manager/equipment' : '/manager/lablist'
  }

  const pendingCard = {
    title: isAdmin.value ? '全站待审核预约' : '我的待审核预约',
    value: stats.pending_reservation_count,
    sub: isAdmin.value ? '点击前往审批处理' : '待审核状态支持随时取消',
    icon: 'Bell',
    color: '#e6a23c',
    path: isAdmin.value ? '/manager/reservation-audit' : '/manager/my-reservation'
  }

  const fourthCard = isAdmin.value
    ? {
        title: '系统注册用户数',
        value: stats.user_count ?? '-',
        sub: `全站累计预约 ${stats.total_reservation_count} 笔（已通过 ${stats.approved_reservation_count}）`,
        icon: 'User',
        color: '#8b5cf6',
        path: '/manager/user'
      }
    : {
        title: '我的累计预约数',
        value: stats.total_reservation_count,
        sub: `其中已通过 ${stats.approved_reservation_count} 笔`,
        icon: 'Tickets',
        color: '#8b5cf6',
        path: '/manager/my-reservation'
      }

  return [labCard, eqCard, pendingCard, fourthCard]
})

// 角色专属快捷入口（所有 path 与 router/index.js 严格一一对应）
const shortcuts = computed(() => {
  if (isAdmin.value) {
    return [
      { label: 'AI 智能助手', path: '/manager/ai-chat', icon: 'ChatDotRound', type: 'primary' },
      {
        label: '预约审核管理',
        path: '/manager/reservation-audit',
        icon: 'Checked',
        type: 'warning'
      },
      { label: '实验室管理', path: '/manager/lab', icon: 'House' },
      { label: '设备列表管理', path: '/manager/equipment', icon: 'Setting' },
      { label: '用户管理', path: '/manager/user', icon: 'User' },
      { label: '我的预约', path: '/manager/my-reservation', icon: 'Tickets' }
    ]
  }
  return [
    { label: 'AI 智能助手', path: '/manager/ai-chat', icon: 'ChatDotRound', type: 'primary' },
    { label: '浏览实验室', path: '/manager/lablist', icon: 'OfficeBuilding', type: 'success' },
    { label: '我的预约', path: '/manager/my-reservation', icon: 'Tickets' },
    { label: '个人信息', path: '/manager/profile', icon: 'User' }
  ]
})

const FEATURES = [
  {
    title: '查看空闲时段',
    desc: '选择日期即可查看实验室空档和设备余量。整间已被预约时，室内设备也会被占用。'
  },
  {
    title: '查找替代时段',
    desc: '时间冲突时，优先推荐当天的等长空档，最多显示三个。点击推荐后仍可修改时间。'
  },
  {
    title: '核对后再提交',
    desc: '在助手里提出预约或取消申请，核对编号和时段后点击确认。确认卡五分钟内有效。'
  }
]

const STATUS_MAP = {
  0: { label: '待审核', tagType: 'warning' },
  1: { label: '已通过', tagType: 'success' },
  2: { label: '已拒绝', tagType: 'danger' },
  3: { label: '已取消', tagType: 'info' }
}

const statusMeta = (status) => STATUS_MAP[status] || { label: '未知', tagType: 'info' }

/**
 * 一次请求加载首页全部实时聚合统计与近期预约动态
 */
const loadStats = async () => {
  loading.value = true
  try {
    const res = await getDashboardStatsApi()
    if (res.data) {
      Object.assign(stats, res.data)
    }
  } catch {
    // Axios 拦截器已统一提示
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadStats()
})
</script>

<style scoped>
.banner-wrap {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
}

.banner-title {
  font-size: 22px;
  font-weight: 700;
  color: #303133;
}

.banner-subtitle {
  margin-top: 8px;
  font-size: 14px;
  color: #606266;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}

.banner-actions {
  display: flex;
  gap: 10px;
}

.stat-card {
  cursor: pointer;
  transition: transform 0.15s ease;
}

.stat-card:hover {
  transform: translateY(-2px);
}

.stat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.stat-title {
  font-size: 13px;
  color: #909399;
}

.stat-value {
  margin: 10px 0 6px;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.2;
}

.stat-sub {
  font-size: 12px;
  color: #909399;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.section-title {
  font-size: 15px;
  font-weight: 600;
  color: #303133;
}

.shortcut-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.feature-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.feature-item {
  padding-bottom: 10px;
  border-bottom: 1px dashed #ebeef5;
}

.feature-item:last-child {
  padding-bottom: 0;
  border-bottom: none;
}

.feature-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
  margin-bottom: 4px;
}

.feature-desc {
  font-size: 12px;
  color: #606266;
  line-height: 1.6;
}
</style>

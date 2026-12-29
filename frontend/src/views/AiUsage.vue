<!--
  AI 用量与风控统计组件 AiUsage.vue
  支持两种形态：
  1. embedded=true：嵌入 AIChat.vue 顶栏，点击弹出轻量用量对话框；
  2. embedded=false（默认）：作为管理员独立菜单页 /manager/ai-usage 展示全站完整指标与费用估算说明。
-->
<template>
  <!-- 嵌入模式：聊天页顶栏轻量按钮 + 弹窗 -->
  <template v-if="embedded">
    <el-button size="small" plain icon="DataAnalysis" @click="openDialog">今日 AI 用量</el-button>
    <el-dialog v-model="visible" title="今日 AI 用量与风控统计" width="min(520px, 94vw)" append-to-body>
      <div v-loading="loading">
        <template v-if="usage">
          <p class="usage-headline">
            全站预计剩余预算 <strong>{{ remaining }} 元</strong>（日预算 {{ (usage.budget_fen / 100).toFixed(2) }} 元）
          </p>
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="当前模型 / 模式">
              {{ usage.model || '未配置' }} ·
              <el-tag size="small" :type="usage.mode === 'live_llm' ? 'success' : 'warning'">
                {{ usage.mode === 'live_llm' ? '真实模型模式' : '未配置密钥' }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="模型请求次数">
              {{ usage.calls }} / {{ usage.limit }}
            </el-descriptions-item>
            <el-descriptions-item label="已估算费用 / 预留费用">
              {{ usage.estimated_yuan.toFixed(6) }} 元 / {{ usage.held_yuan.toFixed(6) }} 元
            </el-descriptions-item>
            <el-descriptions-item label="输入 / 输出 / 总 Token">
              {{ usage.input_tokens }} / {{ usage.output_tokens }} / {{ usage.total_tokens ?? (usage.input_tokens + usage.output_tokens) }}
            </el-descriptions-item>
            <el-descriptions-item label="成功 / 失败 / 限流次数">
              {{ usage.succeeded_calls ?? 0 }} / {{ usage.failed_calls ?? 0 }} / {{ usage.rate_limited_calls ?? 0 }}
            </el-descriptions-item>
            <el-descriptions-item label="调用成功率 / 平均耗时">
              {{ usage.success_rate != null ? usage.success_rate + '%' : '暂无样本' }} /
              {{ usage.avg_latency_ms != null ? usage.avg_latency_ms + ' ms' : '暂无样本' }}
            </el-descriptions-item>
            <el-descriptions-item label="Agent 工具调用次数">
              {{ usage.tool_calls ?? 0 }} 次
            </el-descriptions-item>
            <el-descriptions-item label="已返回用量样本">
              {{ usage.usage_samples }} 次
            </el-descriptions-item>
          </el-descriptions>
          <p class="usage-note">
            {{ usage.estimation_note || '按配置的百万 Token 单价保守估算' }}。按北京时间零点重置；未返回用量的请求保留预扣金额，实际费用以服务商账单为准。
          </p>
          <el-alert
            v-if="!usage.shared"
            type="warning"
            :closable="false"
            title="当前未配置 Redis，仅统计本后端进程内存计数，重启后清零。"
          />
        </template>
        <p v-else>{{ loading ? '正在读取用量…' : '暂时无法读取用量，请重试。' }}</p>
      </div>
      <template #footer>
        <el-button :loading="loading" @click="refresh">刷新</el-button>
      </template>
    </el-dialog>
  </template>

  <!-- 独立管理页面模式 -->
  <div v-else v-loading="loading">
    <el-card shadow="never" style="margin-bottom: 16px">
      <div class="page-header">
        <div>
          <h2 style="margin: 0; font-size: 18px; color: #303133">AI 用量与 API 风控监控</h2>
          <p class="usage-sub">
            统计数据全部来自后端真实账本与调用记录，按北京时间零点自动重置。
          </p>
        </div>
        <el-button type="primary" plain icon="Refresh" :loading="loading" @click="refresh">
          刷新统计
        </el-button>
      </div>
    </el-card>

    <template v-if="usage">
      <el-alert
        v-if="!usage.shared"
        type="warning"
        show-icon
        :closable="false"
        style="margin-bottom: 16px"
        title="当前运行在单进程内存计数模式（未配置 REDIS_URL），服务重启后今日统计会清零；生产部署请启用 Redis。"
      />

      <!-- 顶部 4 张关键指标卡 -->
      <el-row :gutter="16" style="margin-bottom: 16px">
        <el-col :xs="24" :sm="12" :md="6" style="margin-bottom: 12px">
          <el-card shadow="never" class="metric-card">
            <div class="metric-label">今日模型调用</div>
            <div class="metric-value">{{ usage.calls }} <span class="metric-unit">/ {{ usage.limit }}</span></div>
            <el-progress :percentage="callPercent" :stroke-width="6" style="margin-top: 8px" />
          </el-card>
        </el-col>
        <el-col :xs="24" :sm="12" :md="6" style="margin-bottom: 12px">
          <el-card shadow="never" class="metric-card">
            <div class="metric-label">剩余估算预算</div>
            <div class="metric-value" style="color: #10b981">{{ remaining }} <span class="metric-unit">元</span></div>
            <div class="metric-foot">日预算 {{ (usage.budget_fen / 100).toFixed(2) }} 元</div>
          </el-card>
        </el-col>
        <el-col :xs="24" :sm="12" :md="6" style="margin-bottom: 12px">
          <el-card shadow="never" class="metric-card">
            <div class="metric-label">累计 Token 消耗</div>
            <div class="metric-value" style="color: #409eff">{{ usage.total_tokens ?? (usage.input_tokens + usage.output_tokens) }}</div>
            <div class="metric-foot">输入 {{ usage.input_tokens }} / 输出 {{ usage.output_tokens }}</div>
          </el-card>
        </el-col>
        <el-col :xs="24" :sm="12" :md="6" style="margin-bottom: 12px">
          <el-card shadow="never" class="metric-card">
            <div class="metric-label">调用成功率</div>
            <div class="metric-value" style="color: #e6a23c">
              {{ usage.success_rate != null ? usage.success_rate + '%' : '暂无' }}
            </div>
            <div class="metric-foot">
              平均耗时 {{ usage.avg_latency_ms != null ? usage.avg_latency_ms + ' ms' : '暂无样本' }}
            </div>
          </el-card>
        </el-col>
      </el-row>

      <!-- 详细明细 -->
      <el-card shadow="never">
        <template #header>
          <span style="font-weight: 600">运行质量与费用明细</span>
        </template>
        <el-descriptions :column="2" border>
          <el-descriptions-item label="当前配置模型">{{ usage.model || '未配置' }}</el-descriptions-item>
          <el-descriptions-item label="AI 服务状态">
            <el-tag :type="usage.enabled ? 'success' : 'danger'" size="small">
              {{ usage.enabled ? '已开启' : '已暂停' }}
            </el-tag>
            <el-tag :type="usage.mode === 'live_llm' ? 'success' : 'warning'" size="small" style="margin-left: 6px">
              {{ usage.mode === 'live_llm' ? '真实模型模式' : '未配置 API Key' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="已结算估算费用">{{ usage.estimated_yuan.toFixed(6) }} 元</el-descriptions-item>
          <el-descriptions-item label="待结算预留费用">{{ usage.held_yuan.toFixed(6) }} 元</el-descriptions-item>
          <el-descriptions-item label="成功 / 失败调用次数">
            {{ usage.succeeded_calls ?? 0 }} / {{ usage.failed_calls ?? 0 }}
          </el-descriptions-item>
          <el-descriptions-item label="限流与风控拦截次数">
            {{ usage.rate_limited_calls ?? 0 }} 次
          </el-descriptions-item>
          <el-descriptions-item label="Agent 工具调用次数">{{ usage.tool_calls ?? 0 }} 次</el-descriptions-item>
          <el-descriptions-item label="已返回用量样本数">{{ usage.usage_samples }} 次</el-descriptions-item>
        </el-descriptions>
        <p class="usage-note" style="margin-top: 14px">
          估算说明：{{ usage.estimation_note || '按配置的百万 Token 单价保守估算' }}。
          无法取得上游 usage 时保留预扣金额至当日结束，实际账单以模型服务商控制台为准。
        </p>
      </el-card>
    </template>

    <el-empty v-else-if="!loading" description="暂时无法读取 AI 用量数据，请点击右上角刷新重试">
      <el-button type="primary" @click="refresh">重新加载</el-button>
    </el-empty>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import request from '@/utils/request'

const props = defineProps({
  // true：作为聊天页顶栏弹窗触发按钮使用；false：作为独立管理页面展示
  embedded: {
    type: Boolean,
    default: false
  }
})

const visible = ref(false)
const loading = ref(false)
const usage = ref(null)

/** 计算剩余可用预算（优先采用后端计算值，兼容旧返回格式） */
const remaining = computed(() => {
  if (!usage.value) return '0.0000'
  if (typeof usage.value.remaining_yuan === 'number') {
    return usage.value.remaining_yuan.toFixed(4)
  }
  const { budget_fen, estimated_yuan, held_yuan } = usage.value
  return Math.max(0, budget_fen / 100 - estimated_yuan - held_yuan).toFixed(4)
})

const callPercent = computed(() => {
  if (!usage.value || !usage.value.limit) return 0
  return Math.min(100, Math.round((usage.value.calls / usage.value.limit) * 100))
})

function openDialog() {
  visible.value = true
  refresh()
}

async function refresh() {
  if (loading.value) return
  loading.value = true
  try {
    usage.value = (await request.get('/api/ai/usage')).data
  } catch {
    usage.value = null
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  if (!props.embedded) {
    refresh()
  }
})
</script>

<style scoped>
.page-header {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
  justify-content: space-between;
}
.usage-sub {
  margin: 6px 0 0;
  font-size: 13px;
  color: #909399;
}
.usage-headline {
  margin: 0 0 12px;
  font-size: 14px;
  color: #303133;
}
.usage-note {
  margin: 12px 0 8px;
  font-size: 12px;
  line-height: 1.6;
  color: #909399;
}
.metric-card {
  height: 100%;
}
.metric-label {
  font-size: 13px;
  color: #909399;
}
.metric-value {
  margin-top: 8px;
  font-size: 26px;
  font-weight: 700;
  color: #303133;
}
.metric-unit {
  font-size: 13px;
  font-weight: 400;
  color: #909399;
}
.metric-foot {
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
}
</style>

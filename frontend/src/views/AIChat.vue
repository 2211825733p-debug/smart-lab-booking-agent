<!--
  AI 智能助手聊天页面 AIChat.vue（第 25 章 · SSE 流式输出 + 过程可见完全体！）
  核心体验亮点：
  1. 实时过程可见：大模型思考、调用了哪个工具（如「获取当前日期」「查询开放实验室」「提交预约申请」）、
     执行中转圈 / 执行完打绿勾 + 可展开查看精简结果预览，全程透明！
  2. 打字机流式吐字：基于 fetch + ReadableStream 逐 token 拼接，配合 marked + DOMPurify 安全渲染 Markdown；
  3. 随时「停止生成」：通过 AbortController 瞬间掐断后端流并释放数据库会话；
  4. 健壮细节：Enter 发送 / Shift+Enter 换行（防中文输入法误发）、页面销毁自动断流、失败气泡不污染多轮记忆。
-->
<template>
  <el-card
    shadow="never"
    class="chat-card"
    :data-session-id="activeSessionId"
    body-style="padding: 0; display: flex; flex-direction: column; height: 100%;"
  >
    <!-- 顶部栏：标题 + Agent 标签 + 多会话切换 + 配额徽章 + 操作按钮 -->
    <div class="chat-header">
      <div class="chat-header-left">
        <el-icon :size="20" color="#409eff"><ChatDotRound /></el-icon>
        <span class="chat-title">AI 智能实验室助手</span>
        <el-tag size="small" type="success" effect="plain">
          {{ isDemoMode ? '演示模式 · 本地规则' : 'LangGraph Agent · SSE 流式' }}
        </el-tag>
        <el-tag v-if="quota" size="small" type="info" effect="plain">
          今日剩余 {{ quota.remaining_today }}/{{ quota.daily_limit }} 次
        </el-tag>
      </div>
      <div class="chat-header-actions">
        <el-select
          v-if="sessions.length > 0"
          v-model="activeSessionId"
          size="small"
          style="width: 160px"
          :disabled="sending"
          @change="handleSwitchSession"
        >
          <el-option
            v-for="sess in sessions"
            :key="sess.id"
            :label="sess.title"
            :value="sess.id"
          />
        </el-select>
        <el-button size="small" plain icon="Plus" :disabled="sending" @click="handleNewSession">
          新对话
        </el-button>
        <AiUsage v-if="!isDemoMode && userInfo?.role === 'admin'" :embedded="true" />
        <el-button
          size="small"
          plain
          icon="Delete"
          :disabled="messages.length === 0 || sending"
          @click="handleClear"
        >
          清空对话
        </el-button>
      </div>
    </div>

    <!-- 中间可滚动消息区 -->
    <div ref="messageListRef" class="chat-messages">
      <!-- 空状态欢迎卡片与快捷提问 -->
      <div v-if="messages.length === 0" class="welcome-box">
        <div class="welcome-icon">🤖</div>
        <h3 class="welcome-title">
          你好，{{ userInfo?.name || '同学' }}！我是智能实验室预约 Agent
        </h3>
        <p class="welcome-desc">
          我可以查规章制度、查实时实验室与设备、查你的预约，也能在经你确认后直接替你提交或取消预约。点击下方问题立刻体验实时流式推理：
        </p>
        <div class="quick-prompts">
          <el-button
            v-for="prompt in QUICK_PROMPTS"
            :key="prompt"
            round
            size="small"
            @click="sendMessage(prompt)"
          >
            {{ prompt }}
          </el-button>
        </div>
      </div>

      <!-- 对话气泡列表 -->
      <div
        v-for="(msg, index) in messages"
        :key="index"
        class="message-row"
        :class="msg.role === 'user' ? 'is-user' : 'is-assistant'"
      >
        <!-- 头像 -->
        <el-avatar
          :size="34"
          class="msg-avatar"
          :style="{ backgroundColor: msg.role === 'user' ? '#409eff' : '#10b981' }"
        >
          {{ msg.role === 'user' ? userInfo?.name?.slice(0, 1) || '我' : 'AI' }}
        </el-avatar>

        <!-- 气泡正文 -->
        <div class="msg-content-wrap">
          <div class="msg-meta">
            <span>{{ msg.role === 'user' ? userInfo?.name || '我' : 'AI 助手' }}</span>
            <span v-if="msg.model" class="msg-model-tag">{{ msg.model }}</span>
          </div>

          <!-- 用户消息使用纯文本（自动转义防 XSS，保留换行） -->
          <div v-if="msg.role === 'user'" class="msg-bubble user-bubble">
            {{ msg.content }}
          </div>

          <!-- 纯错误提示气泡（不会混入下次发送给大模型的历史上下文） -->
          <div v-else-if="msg.isError" class="msg-bubble error-bubble">
            {{ msg.content }}
          </div>

          <!-- AI 正常/流式回复气泡：顶部「过程可见面板」 + 下方「流式 Markdown 正文」 -->
          <div v-else class="msg-bubble assistant-bubble">
            <!-- 过程可见区：只要正在思考或触发了工具步骤就展示 -->
            <div v-if="msg.steps?.length || msg.statusText" class="process-box">
              <div class="process-header" @click="msg.stepsExpanded = !msg.stepsExpanded">
                <span class="process-title">
                  <el-icon v-if="msg.streaming && !msg.content" class="is-loading">
                    <Loading />
                  </el-icon>
                  <el-icon v-else color="#67c23a"><CircleCheckFilled /></el-icon>
                  <span>
                    {{ msg.statusText || `已完成 ${msg.steps.length} 个步骤` }}
                  </span>
                </span>
                <span v-if="msg.steps?.length" class="process-toggle">
                  {{ msg.stepsExpanded ? '收起过程' : '展开详情' }}
                </span>
              </div>

              <!-- 工具调用步骤时间线（默认流式进行时展开，或用户点击展开查看每步结果预览） -->
              <div v-if="msg.steps?.length && msg.stepsExpanded" class="process-steps">
                <div v-for="(step, sIdx) in msg.steps" :key="sIdx" class="step-item">
                  <div class="step-line">
                    <el-icon v-if="step.status === 'running'" class="is-loading" color="#409eff">
                      <Loading />
                    </el-icon>
                    <el-icon v-else color="#67c23a"><Check /></el-icon>
                    <span class="step-label">{{ step.label }}</span>
                  </div>
                  <div v-if="step.preview" class="step-preview">{{ step.preview }}</div>
                </div>
              </div>
            </div>

            <!-- 流式 Markdown 正文（经 marked + DOMPurify 安全净化） -->
            <div
              v-if="msg.content"
              class="markdown-body"
              :class="{ 'is-streaming': msg.streaming }"
              v-html="renderMarkdown(msg.content)"
            />

            <div v-if="msg.sources?.length && msg.content" class="doc-sources">
              <span>{{ isDemoMode ? '演示依据' : '本次查阅' }}</span>
              <span v-for="source in msg.sources" :key="source" class="doc-name">{{ source }}</span>
            </div>

            <!-- 服务端二次确认卡片区（只有用户亲自点击「确认执行」调鉴权接口，后端才会真正写库！） -->
            <div v-if="msg.pendingActions?.length" class="confirm-cards">
              <div
                v-for="action in msg.pendingActions"
                :key="action.action_id"
                :data-action-id="action.action_id"
                class="confirm-card"
              >
                <div class="confirm-card-header">
                  <span class="confirm-card-title">
                    🛡️ {{ action.summary?.title || '请确认待执行操作' }}
                  </span>
                  <el-tag
                    size="small"
                    :type="
                      action.status === 'confirmed'
                        ? 'success'
                        : action.status === 'failed'
                          ? 'danger'
                          : action.status === 'rejected'
                            ? 'info'
                            : 'warning'
                    "
                  >
                    {{
                      action.status === 'confirmed'
                        ? '已确认执行'
                        : action.status === 'unknown'
                          ? '结果待核实'
                        : action.status === 'failed'
                          ? '执行失败'
                          : action.status === 'rejected'
                            ? '已取消'
                            : action.status === 'expired'
                              ? '已过期'
                              : '待你确认'
                    }}
                  </el-tag>
                </div>

                <div class="confirm-card-body">
                  <div v-if="action.summary?.lab_name">
                    <strong>实验室：</strong>{{ action.summary.lab_name }}
                  </div>
                  <div v-if="action.summary?.equipment_name">
                    <strong>设备：</strong>{{ action.summary.equipment_name }}
                  </div>
                  <div v-if="action.summary?.date">
                    <strong>预约时段：</strong>{{ action.summary.date }}
                    {{ action.summary.start_time }} ~ {{ action.summary.end_time }}
                  </div>
                  <div v-if="action.summary?.remark">
                    <strong>备注：</strong>{{ action.summary.remark }}
                  </div>
                  <div v-if="action.resultMessage" class="confirm-result-msg">
                    {{ action.resultMessage }}
                    <router-link
                      v-if="action.status === 'confirmed'"
                      :to="{ name: 'MyReservation' }"
                      class="confirm-result-link"
                    >
                      查看我的预约 →
                    </router-link>
                  </div>
                </div>

                <div v-if="action.status === 'unknown'" class="confirm-card-actions">
                  <el-button v-if="!isDemoMode" size="small" :loading="action.submitting"
                    @click="checkReceipt(action)">查询执行结果</el-button>
                  <router-link :to="{ name: 'MyReservation' }">查看我的预约</router-link>
                </div>
                <div v-if="action.status === 'pending'" class="confirm-card-actions">
                  <el-button
                    type="primary"
                    size="small"
                    :loading="action.submitting"
                    :disabled="action.deadline <= now"
                    @click="handleConfirmAction(action)"
                  >
                    确认执行
                  </el-button>
                  <el-button
                    size="small"
                    plain
                    :disabled="action.submitting"
                    @click="handleRejectAction(action)"
                  >
                    放弃
                  </el-button>
                  <span class="confirm-card-tip"
                    >剩余 {{ timeLeft(action.deadline) }} · 仅可使用一次</span
                  >
                </div>
              </div>
            </div>

            <!-- 刚连接还没吐出第一个字且也没调工具时的轻提示（独立 v-if，不挂在 pendingActions 下！） -->
            <div
              v-if="msg.streaming && !msg.content && !msg.steps?.length && !msg.statusText"
              class="typing-placeholder"
            >
              <el-icon class="is-loading"><Loading /></el-icon>
              <span>正在连接 AI 智能助手...</span>
            </div>

            <!-- 用户手动点击「停止生成」后的状态备注 -->
            <div v-if="msg.stopped" class="stopped-note">已手动停止生成</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 底部输入区 -->
    <div class="chat-footer">
      <el-input
        v-model="inputText"
        type="textarea"
        :rows="3"
        resize="none"
        placeholder="输入你的问题，按 Enter 发送，Shift + Enter 换行..."
        :disabled="sending"
        @keydown="handleKeydown"
      />
      <div class="chat-footer-actions">
        <span class="footer-tip"
          >{{ tooLong(inputText.trim()) ? '已超过 4000 个字符，请缩短后发送' : 'Enter 发送，Shift + Enter 换行，每条最多 4000 个字符' }}</span
        >
        <div style="display: flex; gap: 8px">
          <!-- 生成中显示红色「停止生成」按钮，点击立即通过 AbortController 断流 -->
          <el-button v-if="sending" type="danger" plain icon="VideoPause" @click="handleStop">
            停止生成
          </el-button>
          <el-button
            v-else
            type="primary"
            icon="Promotion"
            :disabled="!inputText.trim() || tooLong(inputText.trim())"
            @click="sendMessage()"
          >
            发送
          </el-button>
        </div>
      </div>
    </div>
  </el-card>
</template>

<script setup>
const isDemoMode = import.meta.env.VITE_DEMO_MODE === 'true'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AiUsage from './AiUsage.vue'
import {
  chatPayload,
  createEmptySession,
  loadUserSessions,
  needsReceipt,
  saveUserSessions,
  tooLong
} from '@/utils/chatHistory'
import {
  aiChatStreamApi,
  confirmAiActionApi,
  getAiQuotaApi,
  getAiReceiptApi,
  rejectAiActionApi
} from '@/api/ai'
import { renderMarkdown } from '@/utils/markdown'
import { useUser } from '@/utils/user'

const { userInfo } = useUser()

// 预设快捷提问：覆盖「查空档」「对话式智能预约」「实时查库」「查我的预约」「RAG 规章制度」
const QUICK_PROMPTS = [
  '明天的物理实验室有哪些空闲时段？',
  '帮我预约明天 09:00-10:00 的物理实验室，备注做光学实验',
  '现在有哪些开放中的实验室？各自几点开关门？',
  '帮我查一下我目前的预约记录',
  '化学实验室周末开不开门？能不能带零食进去？'
]

// 按当前登录用户 ID 加载隔离的多会话历史（切路由不丢失，退出登录自动清理）
const initialState = loadUserSessions(userInfo.value?.id)
const sessions = ref(initialState.sessions)
const activeSessionId = ref(initialState.activeId)
const activeSession = computed(
  () => sessions.value.find((s) => s.id === activeSessionId.value) || sessions.value[0]
)
const messages = ref(activeSession.value?.messages || [])
const quota = ref(null)

/** 持久化当前用户的多会话历史 */
function persistSessions() {
  if (!activeSession.value) return
  activeSession.value.messages = messages.value
  activeSession.value.updatedAt = Date.now()
  saveUserSessions(userInfo.value?.id, sessions.value, activeSessionId.value)
}

/** 查询当前用户本人的今日调用配额 */
async function refreshQuota() {
  try {
    const res = await getAiQuotaApi()
    quota.value = res?.data || null
  } catch {
    // 忽略配额读取失败，不阻塞聊天主流程
  }
}

/** 新建空白会话 */
function handleNewSession() {
  if (sending.value) return
  persistSessions()
  const fresh = createEmptySession(`新对话 ${sessions.value.length + 1}`)
  sessions.value.unshift(fresh)
  if (sessions.value.length > 10) sessions.value.pop()
  activeSessionId.value = fresh.id
  messages.value = fresh.messages
  persistSessions()
}

/** 切换历史会话 */
function handleSwitchSession(targetId) {
  const target = sessions.value.find((s) => s.id === targetId)
  if (!target) return
  activeSessionId.value = target.id
  messages.value = target.messages
  persistSessions()
  scrollToBottom()
}

// 用户切换时重新加载对应账号的隔离会话，杜绝串号
watch(
  () => userInfo.value?.id,
  (newId) => {
    const next = loadUserSessions(newId)
    sessions.value = next.sessions
    activeSessionId.value = next.activeId
    messages.value = next.sessions.find((s) => s.id === next.activeId)?.messages || []
  }
)

const now = ref(Date.now())

function expireIfNeeded(action) {
  if (action.status !== 'pending' || action.submitting) return true
  if (action.deadline > Date.now()) return false
  action.status = 'expired'
  action.resultMessage = '确认单已过期，请重新生成。'
  // 过期态即时持久化，避免页面刷新前短暂显示不一致
  persistSessions()
  return true
}

function timeLeft(deadline) {
  const seconds = Math.max(0, Math.ceil((deadline - now.value) / 1000))
  return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0')
}

const timer = setInterval(() => {
  now.value = Date.now()
  for (const msg of messages.value) {
    for (const action of msg.pendingActions || []) expireIfNeeded(action)
  }
}, 1000)
const inputText = ref('')
const sending = ref(false)
const messageListRef = ref(null)

// 当前活跃 SSE 请求的 AbortController，用于「停止生成」或离开页面时主动断流
let activeAbortController = null

/**
 * 在 Vue 完成 DOM 渲染后将聊天区滚动到最底部
 */
const scrollToBottom = async () => {
  await nextTick()
  const el = messageListRef.value
  if (el) {
    el.scrollTop = el.scrollHeight
  }
}

/**
 * 处理回车快捷键：Enter 发送，Shift + Enter 换行（isComposing 防止中文输入法选字误发）
 */
const handleKeydown = (event) => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    sendMessage()
  }
}

/**
 * 手动点击「停止生成」：通过 AbortController 立刻中止 fetch 流并释放后端资源
 */
const handleStop = () => {
  if (activeAbortController) {
    activeAbortController.abort()
    activeAbortController = null
  }
}

/**
 * 发起 SSE 流式对话（POST /api/ai/chat/stream）
 * @param {string} [presetText] 点击快捷提问按钮时传入的预设问题
 */
const sendMessage = async (presetText) => {
  if (sending.value) return

  const text = (typeof presetText === 'string' ? presetText : inputText.value).trim()
  if (!text) return

  if (tooLong(text)) {
    ElMessage.warning('每条消息最多 4000 个字符，请缩短后发送。')
    return
  }
  const historyPayload = chatPayload(messages.value, text)
  sending.value = true
  const controller = new AbortController()
  activeAbortController = controller

  // 2. 立即把用户气泡与一个空的流式助手占位气泡渲染进列表，并更新默认会话标题
  if (
    activeSession.value &&
    messages.value.length === 0 &&
    activeSession.value.title.startsWith('新对话')
  ) {
    activeSession.value.title = text.slice(0, 12) + (text.length > 12 ? '…' : '')
  }
  messages.value.push({
    role: 'user',
    content: text
  })
  persistSessions()
  if (typeof presetText !== 'string') {
    inputText.value = ''
  }

  const assistantMsg = reactive({
    role: 'assistant',
    content: '',
    model: '',
    statusText: '正在思考...',
    steps: [],
    sources: [],
    stepsExpanded: true,
    pendingActions: [],
    streaming: true,
    isError: false,
    stopped: false
  })
  messages.value.push(assistantMsg)
  try {
    await scrollToBottom()
    await aiChatStreamApi(historyPayload, {
      signal: controller.signal,
      onEvent: (evt) => {
        if (evt.type === 'status') {
          assistantMsg.statusText = evt.message || '正在思考...'
        } else if (evt.type === 'tool_start') {
          assistantMsg.statusText = `正在处理：${evt.label || '预约信息'}...`
          assistantMsg.steps.push({
            name: evt.name,
            label: evt.label || '查询预约信息',
            status: 'running',
            preview: ''
          })
        } else if (evt.type === 'tool_end') {
          // 找到最近一条同名且运行中的步骤，标记为完成并附上精简预览
          const targetStep = [...assistantMsg.steps]
            .reverse()
            .find((s) => s.name === evt.name && s.status === 'running')
          if (targetStep) {
            targetStep.status = 'done'
            targetStep.preview = evt.preview || ''
          }
          if (evt.name === 'search_lab_docs' && Array.isArray(evt.sources)) {
            for (const source of evt.sources) {
              if (typeof source === 'string' && source && !assistantMsg.sources.includes(source)) {
                assistantMsg.sources.push(source)
              }
            }
          }
          assistantMsg.statusText = '正在整理回复...'
        } else if (evt.type === 'action_confirm') {
          // 收到服务端下发的待确认草案卡片：必须由用户点击按钮才触发真实写库！
          now.value = Date.now()
          assistantMsg.pendingActions.push(
            reactive({
              action_id: evt.action_id,
              action_type: evt.action_type,
              summary: evt.summary || {},
              deadline: now.value + (evt.expires_in ?? 300) * 1000,
              status: 'pending',
              submitting: false,
              resultMessage: ''
            })
          )
        } else if (evt.type === 'token') {
          // 一旦开始吐正文，清掉顶部临时状态，让用户专注阅读流式打字机内容
          assistantMsg.statusText = ''
          assistantMsg.content += evt.content || ''
        } else if (evt.type === 'done') {
          assistantMsg.statusText = ''
          assistantMsg.model = evt.model || ''
          assistantMsg.streaming = false
          // 回复完成后自动折叠过程细节（若调用了工具，顶部仍保留「已完成推理（共调用 N 个工具）」可随时点开！）
          if (assistantMsg.steps.length > 0) {
            assistantMsg.stepsExpanded = false
          }
        } else if (evt.type === 'error') {
          assistantMsg.isError = true
          assistantMsg.statusText = ''
          assistantMsg.streaming = false
          if (!assistantMsg.content) {
            assistantMsg.isError = true
            assistantMsg.content = `⚠️ ${evt.message || 'AI 助手暂时无法回复'}`
          } else {
            ElMessage.error(evt.message || '生成过程中发生异常')
          }
        }
        scrollToBottom()
      }
    })
  } catch (err) {
    assistantMsg.isError = true
    if (err?.name === 'AbortError') {
      // 用户主动点击「停止生成」：保留已吐出的文字并标注已停止
      assistantMsg.stopped = true
      assistantMsg.statusText = ''
      if (!assistantMsg.content) {
        assistantMsg.content = '（已停止生成）'
        assistantMsg.isError = true
      }
    } else {
      assistantMsg.statusText = ''
      const errMsg = err?.message || '无法连接 AI 流式服务，请检查后端服务与网络配置'
      ElMessage.error(errMsg)
      if (!assistantMsg.content) {
        assistantMsg.isError = true
        assistantMsg.content = `⚠️ ${errMsg}`
      }
    }
  } finally {
    assistantMsg.streaming = false
    sending.value = false
    activeAbortController = null
    persistSessions()
    refreshQuota()
    await scrollToBottom()
  }
}

// 请求结果未知时仅查回执，不能自动重发写请求。
async function checkReceipt(action) {
  action.status = 'unknown'
  action.resultMessage = '暂未确认执行结果，请先核对我的预约，避免重复提交。'
  // 立即保存「结果待核实」状态，确保刷新页面后仍保持待核实且不会退回 pending 或自动重发提交
  persistSessions()
  if (isDemoMode) return
  action.submitting = true
  try {
    const { data } = await getAiReceiptApi(action.action_id)
    if (data?.confirmed) {
      action.status = 'confirmed'
      action.resultMessage = data.message
      persistSessions()
    }
  } catch {
    // 离线或回执暂不可用时保留只读「查询执行结果」按钮
    persistSessions()
  } finally {
    action.submitting = false
  }
}

const handleConfirmAction = async (action) => {
  if (expireIfNeeded(action)) return
  action.submitting = true
  try {
    const res = await confirmAiActionApi(action.action_id)
    action.status = 'confirmed'
    action.resultMessage = `✅ ${res.message || res.data?.message || '操作已执行成功'}`
    persistSessions()
    ElMessage.success(res.message || '操作已确认执行')
  } catch (err) {
    if (needsReceipt(err)) {
      await checkReceipt(action)
      persistSessions()
      return
    }
    action.status = 'failed'
    action.resultMessage = `❌ ${err?.message || '确认执行失败，请让 AI 重新生成确认单'}`
    persistSessions()
  } finally {
    action.submitting = false
  }
}

/**
 * 点击确认卡片中的「放弃」：通知服务端销毁该 Nonce
 */
const handleRejectAction = async (action) => {
  if (expireIfNeeded(action)) return
  action.submitting = true
  try {
    await rejectAiActionApi(action.action_id)
    action.status = 'rejected'
    action.resultMessage = '已放弃该操作，数据库未做任何修改。'
    persistSessions()
    ElMessage.info('已取消该操作草案')
  } catch (err) {
    // 即使网络抖动也捕获异常，防止控制台产生未处理的 Promise Rejection
    console.error('取消草案失败：', err)
  } finally {
    action.submitting = false
  }
}

/**
 * 清空当前聊天记录
 */
const handleClear = async () => {
  try {
    await ElMessageBox.confirm('确认清空当前所有对话记录吗？', '清空对话', {
      type: 'warning',
      confirmButtonText: '确认清空',
      cancelButtonText: '取消'
    })
    messages.value = []
    persistSessions()
    ElMessage.success('对话已清空')
  } catch (err) {
    if (err !== 'cancel' && err !== 'close') {
      console.error(err)
    }
  }
}

onMounted(() => {
  refreshQuota()
  scrollToBottom()
})

// 离开页面时保存会话并断开尚未结束的 SSE 连接，防止内存与后端连接泄漏
onBeforeUnmount(() => {
  persistSessions()
  clearInterval(timer)
  handleStop()
})
</script>

<style scoped>
.chat-card {
  height: calc(100vh - 108px);
  min-height: 520px;
  display: flex;
  flex-direction: column;
}

.chat-header {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  padding: 14px 20px;
  border-bottom: 1px solid #ebeef5;
  background-color: #fff;
}

.chat-header-left {
  display: flex;
  flex-wrap: wrap;
  margin-right: auto;
  align-items: center;
  gap: 8px;
}

.chat-header-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.confirm-result-link {
  display: inline-block;
  margin-left: 8px;
  color: #409eff;
  font-weight: 500;
  text-decoration: none;
}

.chat-title {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.chat-messages {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  background-color: #f7f8fa;
}

.welcome-box {
  max-width: 640px;
  margin: 44px auto 0;
  text-align: center;
  padding: 32px 24px;
  background-color: #fff;
  border-radius: 12px;
  border: 1px solid #ebeef5;
}

.welcome-icon {
  font-size: 42px;
  margin-bottom: 10px;
}

.welcome-title {
  font-size: 18px;
  color: #303133;
  margin-bottom: 8px;
}

.welcome-desc {
  font-size: 14px;
  color: #606266;
  line-height: 1.6;
  margin-bottom: 20px;
}

.quick-prompts {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 10px;
}

.message-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 18px;
}

.message-row.is-user {
  flex-direction: row-reverse;
}

.msg-avatar {
  flex-shrink: 0;
  font-size: 13px;
  font-weight: 600;
}

.msg-content-wrap {
  max-width: 78%;
  display: flex;
  flex-direction: column;
}

.message-row.is-user .msg-content-wrap {
  align-items: flex-end;
}

.msg-meta {
  font-size: 12px;
  color: #909399;
  margin-bottom: 5px;
  display: flex;
  align-items: center;
  gap: 6px;
}

.msg-model-tag {
  background-color: #ecf5ff;
  color: #409eff;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 11px;
}

.msg-bubble {
  padding: 11px 15px;
  border-radius: 10px;
  font-size: 14px;
  line-height: 1.65;
  word-break: break-word;
}

.user-bubble {
  background-color: #409eff;
  color: #fff;
  white-space: pre-wrap;
  border-top-right-radius: 2px;
}

.assistant-bubble {
  background-color: #fff;
  color: #303133;
  border: 1px solid #ebeef5;
  border-top-left-radius: 2px;
  min-width: 200px;
}

.error-bubble {
  background-color: #fef0f0;
  color: #f56c6c;
  border: 1px solid #fde2e2;
  border-top-left-radius: 2px;
}

/* ==================== SSE 过程可见面板样式 ==================== */
.process-box {
  background-color: #f8fafc;
  border: 1px solid #e4e7ed;
  border-radius: 8px;
  padding: 8px 12px;
  margin-bottom: 10px;
  font-size: 13px;
}

.process-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  cursor: pointer;
  user-select: none;
}

.process-title {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #606266;
  font-weight: 500;
}

.process-toggle {
  font-size: 12px;
  color: #409eff;
  flex-shrink: 0;
}

.process-steps {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed #dcdfe6;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.step-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.step-line {
  display: flex;
  align-items: center;
  gap: 6px;
}

.step-label {
  color: #303133;
  font-weight: 500;
}

.step-preview {
  margin-left: 20px;
  padding: 4px 8px;
  background-color: #fff;
  border-radius: 4px;
  border: 1px solid #ebeef5;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-all;
}

.doc-sources {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-top: 12px;
  font-size: 12px;
  color: #586779;
}
.doc-name {
  padding: 2px 8px;
  border-radius: 6px;
  background: #edf4fc;
  color: #285782;
}

.typing-placeholder {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #606266;
}

.stopped-note {
  margin-top: 6px;
  font-size: 12px;
  color: #909399;
}

/* ==================== 服务端二次确认卡片样式 ==================== */
.confirm-cards {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.confirm-card {
  background-color: #fffbf0;
  border: 1px solid #f5dab1;
  border-radius: 8px;
  padding: 12px 14px;
}

.confirm-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
}

.confirm-card-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}

.confirm-card-body {
  font-size: 13px;
  color: #606266;
  line-height: 1.7;
}

.confirm-result-msg {
  margin-top: 6px;
  font-weight: 500;
  color: #303133;
}

.confirm-card-actions {
  margin-top: 10px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.confirm-card-tip {
  font-size: 11px;
  color: #909399;
}

/* 流式生成时的闪烁打字机光标 */
.markdown-body.is-streaming::after {
  content: '▌';
  display: inline-block;
  margin-left: 2px;
  color: #409eff;
  animation: blink 0.9s steps(1) infinite;
}

@keyframes blink {
  50% {
    opacity: 0;
  }
}

.chat-footer {
  padding: 14px 20px;
  border-top: 1px solid #ebeef5;
  background-color: #fff;
}

.chat-footer-actions {
  margin-top: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.footer-tip {
  font-size: 12px;
  color: #909399;
}

/* ==================== Markdown 内部排版样式 ==================== */
.markdown-body :deep(p) {
  margin: 0 0 8px;
}

.markdown-body :deep(p:last-child) {
  margin-bottom: 0;
}

.markdown-body :deep(h1),
.markdown-body :deep(h2),
.markdown-body :deep(h3) {
  margin: 10px 0 6px;
  font-weight: 600;
  line-height: 1.4;
}

.markdown-body :deep(h1) {
  font-size: 18px;
}

.markdown-body :deep(h2) {
  font-size: 16px;
}

.markdown-body :deep(h3) {
  font-size: 15px;
}

.markdown-body :deep(ul),
.markdown-body :deep(ol) {
  padding-left: 20px;
  margin: 6px 0;
}

.markdown-body :deep(li) {
  margin: 3px 0;
}

.markdown-body :deep(code) {
  background-color: #f2f4f7;
  color: #c7254e;
  padding: 2px 5px;
  border-radius: 4px;
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
}

.markdown-body :deep(pre) {
  background-color: #1e293b;
  color: #e2e8f0;
  padding: 12px 14px;
  border-radius: 8px;
  overflow-x: auto;
  margin: 8px 0;
}

.markdown-body :deep(pre code) {
  background-color: transparent;
  color: inherit;
  padding: 0;
}

.markdown-body :deep(table) {
  width: 100%;
  border-collapse: collapse;
  margin: 8px 0;
  font-size: 13px;
}

.markdown-body :deep(th),
.markdown-body :deep(td) {
  border: 1px solid #dcdfe6;
  padding: 6px 10px;
  text-align: left;
}

.markdown-body :deep(th) {
  background-color: #f5f7fa;
  font-weight: 600;
}

.markdown-body :deep(blockquote) {
  margin: 8px 0;
  padding: 6px 12px;
  border-left: 3px solid #409eff;
  background-color: #f4f9ff;
  color: #606266;
}
</style>

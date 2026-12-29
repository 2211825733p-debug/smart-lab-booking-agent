<!--
  通用预约弹窗组件 ReserveDialog.vue（第 18 章）
  Vue 组件通信实战：
  1. 复用性：既能被 LabList.vue 用来“预约整间实验室”，也能被 LabEquipment.vue 用来“预约单台设备”
  2. defineEmits(['success'])：预约提交成功后通知父页面（子传父通信）
  3. defineExpose({ open })：把 open() 方法暴露给父组件，父组件通过 ref 调用 dialogRef.value.open(...) 打开弹窗
-->
<template>
  <el-dialog
    v-model="visible"
    :title="target.equipmentId ? '预约实验室设备' : '预约实验室'"
    width="min(480px, 94vw)"
    destroy-on-close
  >
    <el-form
      ref="formRef"
      :rules="rules"
      :model="form"
      label-width="90px"
      style="padding-right: 16px; padding-top: 8px"
    >
      <!-- 只读展示要预约的目标信息与开放时段提示 -->
      <el-form-item label="实验室">
        <el-input :model-value="target.labName" disabled />
      </el-form-item>

      <el-form-item v-if="target.equipmentId" label="预约设备">
        <el-input :model-value="target.equipmentName" disabled />
      </el-form-item>

      <el-form-item v-if="target.openTime || target.closeTime" label="开放时段">
        <el-tag v-if="hours" type="info">{{ hours.open }} ~ {{ hours.close }}</el-tag>
        <span v-else>当天不开放，请更换日期</span>
        <span v-if="target.labName === '化学实验室'">周末不开放</span>
        <span v-if="target.labName === '计算机实验室'">周末限 09:00–17:00</span>
      </el-form-item>

      <!-- 预约日期：禁用今天之前的日期，value-format 确保输出 YYYY-MM-DD 字符串 -->
      <el-form-item label="预约日期" prop="date">
        <el-date-picker
          v-model="form.date"
          type="date"
          value-format="YYYY-MM-DD"
          placeholder="请选择预约日期"
          :disabled-date="disablePastDate"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item v-if="form.date" label="可用时段">
        <div class="slot-panel" aria-live="polite">
          <span v-if="loadingSlots">查询中…</span>
          <span v-else-if="!slots">查询失败，请刷新重试</span>
          <span v-else-if="!slots.windows.length">当天暂无可用时段</span>
          <template v-else>
            <span v-for="w in slots.windows" :key="w.start_time" class="slot-window">
              {{ w.start_time }}–{{ w.end_time }}
              <template v-if="target.equipmentId">（至少剩 {{ w.min_remaining }} 台）</template>
            </span>
          </template>
          <el-button link type="primary" :disabled="loadingSlots" @click="refreshSlots"
            >刷新</el-button
          >
        </div>
      </el-form-item>

      <!-- 预约开始时间 -->
      <el-form-item label="开始时间" prop="start_time">
        <el-time-select
          v-model="form.start_time"
          :start="hours?.open || '08:00'"
          :disabled="!hours"
          step="00:30"
          :end="hours?.close || '21:00'"
          :max-time="hours?.close"
          placeholder="请选择开始时间"
          style="width: 100%"
        />
      </el-form-item>

      <!-- 预约结束时间：min-time 自动限制必须晚于开始时间 -->
      <el-form-item label="结束时间" prop="end_time">
        <el-time-select
          v-model="form.end_time"
          :min-time="form.start_time"
          :start="hours?.open || '08:00'"
          :disabled="!hours"
          step="00:30"
          :end="hours?.close || '21:00'"
          placeholder="请选择结束时间"
          style="width: 100%"
        />
      </el-form-item>

      <el-form-item v-if="slots?.available === false" label="可改约">
        <div class="slot-panel" aria-live="polite">
          <span v-if="!slots.alternatives.length && !slots.alternative_labs?.length">
            未来七天没有同等时长的空档
          </span>
          <template v-else>
            <span v-if="slots.alternatives.length">当前时段不可约，点击可填入同等时长的空档</span>
            <el-button
              v-for="slot in slots.alternatives"
              :key="slot.date + slot.start_time"
              size="small"
              plain
              type="primary"
              :disabled="submitting"
              @click="selectSlot(slot)"
            >
              {{ slot.date === form.date ? '当天' : slot.date }} {{ slot.start_time }}–{{
                slot.end_time
              }}
            </el-button>
            <div
              v-if="slots.alternative_labs?.length"
              style="width: 100%; margin-top: 4px; color: #606266; font-size: 12px"
            >
              同时段其他可用实验室：
              <span v-for="(alt, i) in slots.alternative_labs" :key="alt.lab_id">
                {{ i > 0 ? '、' : '' }}<strong>{{ alt.lab_name }}</strong>（{{ alt.reason }}）
              </span>
            </div>
          </template>
        </div>
      </el-form-item>

      <el-form-item label="备注/用途" prop="remark">
        <el-input
          v-model="form.remark"
          type="textarea"
          :rows="3"
          placeholder="如：深度学习课程实验（选填）"
        />
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button
        type="primary"
        :loading="submitting"
        :disabled="loadingSlots || slots?.available === false"
        @click="handleSubmit"
      >
        {{ submitting ? '提交中...' : '提交预约' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { bookingHours } from '@/utils/bookingHours'
import { ElMessage } from 'element-plus'
import { createReservationApi, getAvailabilityApi } from '@/api/reservation'

// 定义向父组件发送的事件（预约成功后通知父页面）
const emit = defineEmits(['success'])

const visible = ref(false)
const submitting = ref(false)
const formRef = ref()
// 单次预约草稿幂等键：仅当打开弹窗或修改预约核心要素时刷新，防止连续连点或超时重试重复建单
const idempotencyKey = ref('')

function rotateIdempotencyKey() {
  idempotencyKey.value =
    typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

// 当前预约目标的展示信息（由父组件调用 open() 时传入）
const target = reactive({
  labId: null,
  labName: '',
  openTime: '',
  closeTime: '',
  equipmentId: null,
  equipmentName: ''
})

// 预约提交表单数据
const form = reactive({
  date: '',
  start_time: '',
  end_time: '',
  remark: ''
})

function hoursFor(weekday) {
  return bookingHours(target.labName, target.openTime, target.closeTime, weekday)
}
const hours = computed(() => (form.date ? hoursFor(new Date(form.date).getUTCDay()) : null))
watch(
  () => form.date,
  () => {
    form.start_time = ''
    form.end_time = ''
  },
  { flush: 'sync' }
)

const slots = ref(null)
const loadingSlots = ref(false)
let requestId = 0
async function refreshSlots() {
  const id = ++requestId
  slots.value = null
  loadingSlots.value = false
  if (!visible.value || !form.date) return
  const params = { lab_id: target.labId, date: form.date }
  if (target.equipmentId) params.equipment_id = target.equipmentId
  if (form.start_time && form.end_time && form.start_time < form.end_time) {
    params.start_time = form.start_time
    params.end_time = form.end_time
  }
  loadingSlots.value = true
  try {
    const response = await getAvailabilityApi(params)
    if (id === requestId) slots.value = response.data
  } catch {
    // 拦截器已提示错误，保留刷新入口。最终提交始终会重新校验。
  } finally {
    if (id === requestId) loadingSlots.value = false
  }
}
watch(
  () => [
    visible.value,
    target.labId,
    target.equipmentId,
    form.date,
    form.start_time,
    form.end_time
  ],
  () => {
    rotateIdempotencyKey()
    refreshSlots()
  }
)

function selectSlot(slot) {
  form.date = slot.date
  form.start_time = slot.start_time
  form.end_time = slot.end_time
  formRef.value?.clearValidate()
}

/** 校验结束时间/** 校验结束时间必须晚于开始时间 */
const validateEndTime = (rule, value, callback) => {
  if (!value) {
    callback(new Error('请选择结束时间'))
  } else if (form.start_time && value <= form.start_time) {
    callback(new Error('结束时间必须晚于开始时间'))
  } else {
    callback()
  }
}

const rules = {
  date: [{ required: true, message: '请选择预约日期', trigger: 'change' }],
  start_time: [{ required: true, message: '请选择开始时间', trigger: 'change' }],
  end_time: [{ validator: validateEndTime, trigger: 'change' }]
}

/** 禁用今天之前的过去日期（返回 true 的日期在日历里置灰不可选） */
const disablePastDate = (time) => {
  const today = new Date()
  today.setHours(0, 0, 0, 0)
  return time.getTime() < today.getTime() || !hoursFor(time.getDay())
}

/**
 * 对外暴露的方法：打开弹窗并初始化目标实验室/设备信息
 * @param {{ labId: number, labName: string, openTime?: string, closeTime?: string, equipmentId?: number | null, equipmentName?: string }} options
 */
const open = (options) => {
  Object.assign(target, {
    labId: options.labId,
    labName: options.labName || '',
    openTime: options.openTime || '08:00',
    closeTime: options.closeTime || '21:00',
    equipmentId: options.equipmentId ?? null,
    equipmentName: options.equipmentName || ''
  })

  // 默认日期填今天，方便用户快速选择
  const now = new Date()
  for (let i = 0; i < 7 && !hoursFor(now.getDay()); i++) now.setDate(now.getDate() + 1)
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')

  Object.assign(form, {
    date: `${y}-${m}-${d}`,
    start_time: '',
    end_time: '',
    remark: ''
  })
  rotateIdempotencyKey()
  visible.value = true
}

/** 提交预约到后端 POST /api/reservation（附带幂等键防重） */
const handleSubmit = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  if (!hours.value || form.start_time < hours.value.open || form.end_time > hours.value.close) {
    ElMessage.warning('请选择开放时段内的时间')
    return
  }

  submitting.value = true
  try {
    const res = await createReservationApi(
      {
        lab_id: target.labId,
        equipment_id: target.equipmentId,
        date: form.date,
        start_time: form.start_time,
        end_time: form.end_time,
        remark: form.remark ? form.remark.trim() : null
      },
      idempotencyKey.value
    )
    ElMessage.success(res.message || '预约已提交，请等待管理员审核')
    visible.value = false
    emit('success', res.data)
  } catch {
    await refreshSlots()
  } finally {
    submitting.value = false
  }
}

// 显式暴露 open 方法给父组件使用
defineExpose({ open })
</script>

<style scoped>
.slot-panel {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 10px;
  line-height: 1.6;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
.slot-window {
  font-variant-numeric: tabular-nums;
}
.slot-panel .el-button {
  margin: 0;
}
</style>

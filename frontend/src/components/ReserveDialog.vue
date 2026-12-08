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
    width="480px"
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
        <el-tag type="info"
          >{{ target.openTime || '08:00' }} ~ {{ target.closeTime || '21:00' }}</el-tag
        >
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

      <!-- 预约开始时间 -->
      <el-form-item label="开始时间" prop="start_time">
        <el-time-select
          v-model="form.start_time"
          :start="target.openTime || '08:00'"
          step="00:30"
          :end="target.closeTime || '22:00'"
          placeholder="请选择开始时间"
          style="width: 100%"
        />
      </el-form-item>

      <!-- 预约结束时间：min-time 自动限制必须晚于开始时间 -->
      <el-form-item label="结束时间" prop="end_time">
        <el-time-select
          v-model="form.end_time"
          :min-time="form.start_time"
          :start="target.openTime || '08:30'"
          step="00:30"
          :end="target.closeTime || '22:00'"
          placeholder="请选择结束时间"
          style="width: 100%"
        />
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
      <el-button type="primary" :loading="submitting" @click="handleSubmit">
        {{ submitting ? '提交中...' : '提交预约' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
import { reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { createReservationApi } from '@/api/reservation'

// 定义向父组件发送的事件（预约成功后通知父页面）
const emit = defineEmits(['success'])

const visible = ref(false)
const submitting = ref(false)
const formRef = ref()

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

/** 校验结束时间必须晚于开始时间 */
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
  return time.getTime() < today.getTime()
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
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')

  Object.assign(form, {
    date: `${y}-${m}-${d}`,
    start_time: '',
    end_time: '',
    remark: ''
  })
  visible.value = true
}

/** 提交预约到后端 POST /api/reservation */
const handleSubmit = async () => {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    const res = await createReservationApi({
      lab_id: target.labId,
      equipment_id: target.equipmentId,
      date: form.date,
      start_time: form.start_time,
      end_time: form.end_time,
      remark: form.remark ? form.remark.trim() : null
    })
    ElMessage.success(res.message || '预约已提交，请等待管理员审核')
    visible.value = false
    emit('success', res.data)
  } catch {
    // 时段冲突、不在开放时间等业务报错已由 request.js 拦截器统一弹红字提示
  } finally {
    submitting.value = false
  }
}

// 显式暴露 open 方法给父组件使用
defineExpose({ open })
</script>

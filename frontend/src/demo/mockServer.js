/**
 * GitHub Pages 纯前端在线演示模式虚拟后端（仅在 VITE_DEMO_MODE=true 时按需加载）
 *
 * 设计目的：
 * 1. 让访客无需安装 Docker / Python / MySQL，也不消耗作者任何服务器与大模型 API 额度，
 *    点开 GitHub Pages 链接即可在浏览器完整体验全部前后端交互流程。
 * 2. 所有增删改查数据保存在当前访客浏览器的 localStorage（按键隔离），刷新不丢、访客间互不污染。
 * 3. 与真实 FastAPI 后端保持一致的 { code, message, data } 返回结构、预约半开区间冲突检测、
 *    管理员单向审核状态机，以及 AI 写操作二次确认卡片交互逻辑。
 */

import {
  cancellationTarget,
  hoursError,
  parseBookingIntent,
  peakUsage,
  requestedDraft
} from './bookingRules.js'

import { availability, describeOptions } from './availability.js'
import { demoPolicyAnswer } from './policyAnswers.js'

const ACTION_TTL = 300
const STORAGE_KEY = 'smart_lab_booking_demo_db_v1'

/** 格式化本地日期（YYYY-MM-DD） */
function formatDateOffset(offsetDays = 0) {
  const d = new Date()
  d.setDate(d.getDate() + offsetDays)
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

/** 格式化当前时间戳，匹配后端 ISO 字段给 formatDateTime 解析 */
function nowIso() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

/** 生成初始演示数据库（与 init_admin.py + init_demo_data.py 保持一致） */
function createSeedDatabase() {
  const tomorrow = formatDateOffset(1)
  let offset = 2
  while ([0, 6].includes(new Date(formatDateOffset(offset)).getUTCDay())) offset++
  const dayAfter = formatDateOffset(offset)
  const created = nowIso()

  return {
    nextUserId: 3,
    nextLabId: 4,
    nextEquipmentId: 7,
    nextReservationId: 3,
    pendingActions: {},
    users: [
      {
        id: 1,
        username: 'admin',
        password: '123456_placeholder_overridden_below',
        name: '管理员',
        role: 'admin',
        email: 'admin@lab-demo.local',
        phone: '13800000001',
        avatar: '',
        status: 1,
        token_version: 1
      },
      {
        id: 2,
        username: 'student',
        password: '123456_placeholder_overridden_below',
        name: '测试学生',
        role: 'student',
        email: 'student@lab-demo.local',
        phone: '13800000002',
        avatar: '',
        status: 1,
        token_version: 1
      }
    ].map((u) => ({
      ...u,
      password: u.username === 'admin' ? 'admin123' : '123456'
    })),
    labs: [
      {
        id: 1,
        name: '计算机实验室',
        location: '信息楼 A301',
        capacity: 40,
        open_time: '08:00',
        close_time: '21:00',
        img: '',
        description: '配备高性能 GPU 工作站与深度学习实验环境，适合 AI 算法与软件工程实验。',
        status: 1
      },
      {
        id: 2,
        name: '化学实验室',
        location: '理学楼 B205',
        capacity: 24,
        open_time: '08:30',
        close_time: '18:00',
        img: '',
        description: '基础有机与分析化学实验空间，进入须穿实验服并佩戴护目镜。',
        status: 1
      },
      {
        id: 3,
        name: '物理实验室',
        location: '实验楼 C102',
        capacity: 30,
        open_time: '08:00',
        close_time: '20:00',
        img: '',
        description: '光学、电磁学与精密测量综合实验室，配备高精度数字示波器与显微观测仪。',
        status: 1
      }
    ],
    equipments: [
      {
        id: 1,
        lab_id: 1,
        name: '高性能 GPU 工作站',
        spec: 'RTX 4090 / 64GB RAM',
        quantity: 4,
        status: 1,
        img: '',
        description: '支持本地大模型推理与深度学习训练'
      },
      {
        id: 2,
        lab_id: 1,
        name: '树莓派物联网套件',
        spec: 'Raspberry Pi 5 8GB',
        quantity: 10,
        status: 1,
        img: '',
        description: '用于嵌入式与边缘计算课程实验'
      },
      {
        id: 3,
        lab_id: 2,
        name: '紫外可见分光光度计',
        spec: 'UV-2600i',
        quantity: 2,
        status: 1,
        img: '',
        description: '用于溶液吸光度与浓度定量分析'
      },
      {
        id: 4,
        lab_id: 2,
        name: '精密分析天平',
        spec: '万分之一 0.1mg',
        quantity: 5,
        status: 1,
        img: '',
        description: '使用前需调平并关闭防风罩'
      },
      {
        id: 5,
        lab_id: 3,
        name: '电子显微镜',
        spec: 'JSM-7900F',
        quantity: 1,
        status: 1,
        img: '',
        description: '使用前先检查镜头和样品台，结束后填写使用登记'
      },
      {
        id: 6,
        lab_id: 3,
        name: '数字存储示波器',
        spec: 'DSOX1204G 200MHz',
        quantity: 6,
        status: 1,
        img: '',
        description: '四通道高速波形采集与信号分析'
      }
    ],
    reservations: [
      {
        id: 1,
        user_id: 2,
        lab_id: 2,
        equipment_id: null,
        date: dayAfter,
        start_time: '14:00',
        end_time: '16:00',
        remark: '分析化学滴定实验（示例待审核预约）',
        status: 0,
        create_time: created
      },
      {
        id: 2,
        user_id: 2,
        lab_id: 3,
        equipment_id: 5,
        date: tomorrow,
        start_time: '14:00',
        end_time: '15:30',
        remark: '材料表面形貌电镜观测（示例已通过预约）',
        status: 1,
        create_time: created
      }
    ]
  }
}

/** 判断一条预约是否已经过结束时间（本地时间 YYYY-MM-DDTHH:MM 字典序比较） */
function reservationHasEnded(reservation, now = nowIso().slice(0, 16)) {
  return `${reservation.date}T${reservation.end_time}` <= now
}

/** 判断一条预约是否仍处于有效占用状态（待审核/已通过且未结束） */
function isActiveReservation(reservation, now = nowIso().slice(0, 16)) {
  return [0, 1].includes(reservation.status) && !reservationHasEnded(reservation, now)
}

/** 读取演示数据库（自动清理过期确认单与已过结束时间的待审核预约） */
function loadDb() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (raw) {
      const parsed = JSON.parse(raw)
      if (parsed && Array.isArray(parsed.users) && Array.isArray(parsed.labs)) {
        if (!parsed.pendingActions) parsed.pendingActions = {}
        const now = nowIso().slice(0, 16)
        const timestamp = Date.now()
        let changed = false
        // 与后端 60 秒过期扫描对齐：自动释放已过结束时间的待审核预约
        if (Array.isArray(parsed.reservations)) {
          for (const reservation of parsed.reservations) {
            if (reservation.status === 0 && reservationHasEnded(reservation, now)) {
              reservation.status = 3
              changed = true
            }
          }
        }
        // 清理已过 5 分钟有效期的待确认草案
        for (const [key, action] of Object.entries(parsed.pendingActions)) {
          if (!(action?.expires_at > timestamp)) {
            delete parsed.pendingActions[key]
            changed = true
          }
        }
        if (changed) saveDb(parsed)
        return parsed
      }
    }
  } catch {
    // 忽略解析异常，回退初始化
  }
  const seed = createSeedDatabase()
  saveDb(seed)
  return seed
}

function saveDb(db) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(db))
}

/** 一键重置演示数据，供顶部横幅按钮调用 */
export function resetDemoDatabase() {
  const seed = createSeedDatabase()
  saveDb(seed)
  return seed
}

/** 构造前端展示用脱敏用户对象 */
function sanitizeUser(u) {
  return {
    id: u.id,
    username: u.username,
    name: u.name,
    role: u.role,
    email: u.email || '',
    phone: u.phone || '',
    avatar: u.avatar || '',
    status: u.status
  }
}

/** 解析预约展示对象（模拟三表 joinedload 补全中文名称） */
function enrichReservation(db, r) {
  const user = db.users.find((u) => u.id === r.user_id)
  const lab = db.labs.find((l) => l.id === r.lab_id)
  const eq = r.equipment_id ? db.equipments.find((e) => e.id === r.equipment_id) : null
  return {
    ...r,
    user_name: user?.name || '未知用户',
    lab_name: lab?.name || '未知实验室',
    equipment_name: eq?.name || null,
    type: r.equipment_id ? '设备' : '实验室'
  }
}

/** 统一构造成功 / 失败响应（与 FastAPI 后端 Response 格式一致） */
function ok(data = null, message = '操作成功') {
  return { status: 200, data: { code: 200, message, data } }
}

function fail(message, code = 400, httpStatus = 200) {
  return { status: httpStatus, data: { code, message, data: null } }
}

/** 解析演示 Token 并校验会话版本号（模拟真实 token_version 撤销机制） */
function authenticate(db, headers = {}) {
  const authHeader = headers.Authorization || headers.authorization || ''
  if (!authHeader.startsWith('Bearer ')) {
    return null
  }
  const token = authHeader.slice(7).trim()
  const match = /^demo-(\d+)-(\d+)$/.exec(token)
  if (!match) return null

  const userId = Number(match[1])
  const tv = Number(match[2])
  const user = db.users.find((u) => u.id === userId)
  if (!user || user.status !== 1 || user.token_version !== tv) {
    return null
  }
  return user
}

function makeToken(user) {
  return `demo-${user.id}-${user.token_version}`
}

/** 预约创建前的全部合法性与半开区间互斥检查（与 reservation_service.py 一致） */
function validateAndCreateReservation(db, currentUser, payload, commit = true) {
  const labId = Number(payload.lab_id)
  const equipmentId = payload.equipment_id ? Number(payload.equipment_id) : null
  const date = (payload.date || '').trim()
  const startTime = (payload.start_time || '').trim()
  const endTime = (payload.end_time || '').trim()
  const remark = (payload.remark || '').trim() || null

  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return { error: '预约日期格式应为 YYYY-MM-DD' }
  if (!/^\d{2}:\d{2}$/.test(startTime) || !/^\d{2}:\d{2}$/.test(endTime)) {
    return { error: '预约时段格式应为 HH:MM' }
  }
  if (startTime >= endTime) return { error: '结束时间必须晚于开始时间' }

  const today = formatDateOffset(0)
  const now = new Date()
  const nowHHMM = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`
  if (date < today || (date === today && startTime < nowHHMM)) {
    return { error: '不能预约已经过去的日期或时段' }
  }

  const lab = db.labs.find((l) => l.id === labId)
  if (!lab) return { error: '目标实验室不存在', code: 404 }
  if (lab.status !== 1) return { error: `实验室「${lab.name}」当前未开放预约` }
  const error = hoursError(lab, date, startTime, endTime)
  if (error) {
    const options = availability(db, payload, nowIso())
    return { error: options.available === false ? error + '。' + describeOptions(options) : error }
  }

  let equipment = null
  if (equipmentId) {
    equipment = db.equipments.find((e) => e.id === equipmentId)
    if (!equipment || equipment.lab_id !== lab.id) {
      return { error: '所选设备不存在或不属于该实验室', code: 404 }
    }
    if (equipment.status !== 1) return { error: `设备「${equipment.name}」当前维修中，暂不可预约` }
  }

  const overlaps = db.reservations.filter(
    (r) =>
      [0, 1].includes(r.status) &&
      r.lab_id === lab.id &&
      r.date === date &&
      r.start_time < endTime &&
      r.end_time > startTime &&
      (!equipment || r.equipment_id == null || r.equipment_id === equipment.id)
  )
  if (
    overlaps.some((r) => !equipment || r.equipment_id == null) ||
    (equipment && peakUsage(overlaps) >= equipment.quantity)
  ) {
    const options = availability(db, payload, nowIso())
    return { error: '时段冲突。' + describeOptions(options), code: 409 }
  }

  if (!commit) {
    return { lab, equipment, date, startTime, endTime, remark }
  }

  const record = {
    id: db.nextReservationId++,
    user_id: currentUser.id,
    lab_id: lab.id,
    equipment_id: equipmentId,
    date,
    start_time: startTime,
    end_time: endTime,
    remark,
    status: 0,
    create_time: nowIso()
  }
  db.reservations.push(record)
  saveDb(db)
  return { record: enrichReservation(db, record) }
}

/** 分页切片辅助函数 */
function paginate(list, page = 1, pageSize = 10) {
  const p = Math.max(1, Number(page) || 1)
  const ps = Math.max(1, Number(pageSize) || 10)
  const start = (p - 1) * ps
  return {
    list: list.slice(start, start + ps),
    total: list.length
  }
}

/** 解析 Axios config 中的 body（可能为对象、JSON 字符串或 FormData） */
function parseBody(raw) {
  if (!raw) return {}
  if (typeof raw === 'string') {
    try {
      return JSON.parse(raw)
    } catch {
      return {}
    }
  }
  return raw
}

/**
 * 处理所有发往 /api/* 的 Axios 请求（Axios 自定义 adapter 调用）
 */
export async function handleDemoAxiosRequest(config) {
  const method = (config.method || 'get').toLowerCase()
  const rawUrl = (config.url || '').split('?')[0]
  const params = config.params || {}
  const body = parseBody(config.data)
  const db = loadDb()

  // 1. 公开认证接口
  if (method === 'post' && rawUrl === '/api/auth/login') {
    const username = (body.username || '').trim()
    const password = body.password || ''
    const user = db.users.find((u) => u.username === username)
    if (!user || user.password !== password) {
      return fail('账号或密码错误（演示账号：admin/admin123 或 student/123456）', 400)
    }
    if (user.status !== 1) {
      return fail('该账号已被管理员禁用', 403)
    }
    return ok({ token: makeToken(user), user: sanitizeUser(user) }, '登录成功（在线体验模式）')
  }

  if (method === 'post' && rawUrl === '/api/auth/register') {
    const username = (body.username || '').trim()
    const password = body.password || ''
    if (!username || username.length < 2) return fail('账号长度至少 2 个字符', 422)
    if (!password || password.length < 6) return fail('密码长度至少 6 位', 422)
    if (db.users.some((u) => u.username === username)) return fail('该账号已被注册', 400)

    const newUser = {
      id: db.nextUserId++,
      username,
      password,
      name: (body.name || username).trim(),
      role: 'student',
      email: '',
      phone: '',
      avatar: '',
      status: 1,
      token_version: 1
    }
    db.users.push(newUser)
    saveDb(db)
    return ok(sanitizeUser(newUser), '注册成功，请登录')
  }

  // 以下接口全部需要登录鉴权
  const currentUser = authenticate(db, config.headers)
  if (!currentUser) {
    return fail('登录已失效，请重新登录', 401, 401)
  }

  if (method === 'post' && rawUrl === '/api/auth/logout') {
    currentUser.token_version += 1
    saveDb(db)
    return ok(null, '已退出登录')
  }

  // 2. 首页统计看板
  if (method === 'get' && rawUrl === '/api/dashboard/stats') {
    const isAdmin = currentUser.role === 'admin'
    const scopedRes = isAdmin
      ? db.reservations
      : db.reservations.filter((r) => r.user_id === currentUser.id)
    const recent = [...scopedRes]
      .sort((a, b) => b.id - a.id)
      .slice(0, 5)
      .map((r) => enrichReservation(db, r))

    return ok({
      role: currentUser.role,
      open_lab_count: db.labs.filter((l) => l.status === 1).length,
      total_lab_count: db.labs.length,
      normal_equipment_count: db.equipments.filter((e) => e.status === 1).length,
      total_equipment_count: db.equipments.length,
      pending_reservation_count: scopedRes.filter((r) => r.status === 0).length,
      approved_reservation_count: scopedRes.filter((r) => r.status === 1).length,
      total_reservation_count: scopedRes.length,
      user_count: isAdmin ? db.users.length : null,
      ai_configured: true,
      recent_reservations: recent
    })
  }

  // 3. 个人中心
  if (method === 'get' && rawUrl === '/api/user/me') {
    return ok(sanitizeUser(currentUser))
  }

  if (method === 'put' && rawUrl === '/api/user/me') {
    if (body.name !== undefined) currentUser.name = String(body.name).trim() || currentUser.name
    if (body.email !== undefined) currentUser.email = body.email
    if (body.phone !== undefined) currentUser.phone = body.phone
    if (body.avatar !== undefined) currentUser.avatar = body.avatar
    saveDb(db)
    return ok(sanitizeUser(currentUser), '个人资料已更新')
  }

  if (method === 'put' && rawUrl === '/api/user/password') {
    if (body.old_password !== currentUser.password) return fail('原密码输入有误', 400)
    if (!body.new_password || body.new_password.length < 6) return fail('新密码至少 6 位', 422)
    currentUser.password = body.new_password
    currentUser.token_version += 1
    saveDb(db)
    return ok(null, '密码修改成功，请重新登录')
  }

  // 4. 文件上传（纯前端转 DataURL，支持本地即时预览）
  if (method === 'post' && rawUrl === '/api/files/upload' && config.data instanceof FormData) {
    const file = config.data.get('file')
    if (!file) return fail('未检测到上传文件', 400)
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(reader.result)
      reader.onerror = () => reject(new Error('文件读取失败'))
      reader.readAsDataURL(file)
    })
    return ok(
      { url: dataUrl, filename: file.name || 'demo-image.png' },
      '图片已加载（本地浏览器预览）'
    )
  }

  // 5. 实验室管理与查询
  if (method === 'get' && rawUrl === '/api/lab/list') {
    const kw = (params.keywords || '').trim().toLowerCase()
    const statusFilter =
      params.status !== undefined && params.status !== null && params.status !== ''
        ? Number(params.status)
        : null
    const filtered = db.labs
      .filter((l) => {
        if (statusFilter !== null && l.status !== statusFilter) return false
        if (
          kw &&
          !l.name.toLowerCase().includes(kw) &&
          !(l.location || '').toLowerCase().includes(kw)
        ) {
          return false
        }
        return true
      })
      .sort((a, b) => b.id - a.id)
    return ok(paginate(filtered, params.page, params.page_size))
  }

  const labDetailMatch = /^\/api\/lab\/(\d+)$/.exec(rawUrl)
  if (labDetailMatch && method === 'get') {
    const lab = db.labs.find((l) => l.id === Number(labDetailMatch[1]))
    return lab ? ok(lab) : fail('实验室不存在', 404)
  }

  if (rawUrl === '/api/lab' && method === 'post') {
    if (currentUser.role !== 'admin') return fail('仅管理员可新增实验室', 403, 403)
    const name = (body.name || '').trim()
    if (!name) return fail('实验室名称不能为空', 422)
    if (db.labs.some((l) => l.name === name)) return fail('实验室名称已存在', 400)
    const lab = {
      id: db.nextLabId++,
      name,
      location: body.location || '',
      capacity: Number(body.capacity) || 30,
      open_time: body.open_time || '08:00',
      close_time: body.close_time || '21:00',
      img: body.img || '',
      description: body.description || '',
      status: body.status ?? 1
    }
    db.labs.push(lab)
    saveDb(db)
    return ok(lab, '新增实验室成功')
  }

  if (labDetailMatch && method === 'put') {
    if (currentUser.role !== 'admin') return fail('仅管理员可更新实验室', 403, 403)
    const lab = db.labs.find((l) => l.id === Number(labDetailMatch[1]))
    if (!lab) return fail('实验室不存在', 404)
    const targetStatus = body.status ?? lab.status
    const nextOpen = body.open_time ?? lab.open_time
    const nextClose = body.close_time ?? lab.close_time
    if (nextOpen && nextClose && nextOpen >= nextClose) {
      return fail('实验室关闭时间必须晚于开放时间')
    }
    const now = nowIso().slice(0, 16)
    const active = db.reservations.filter(
      (r) => r.lab_id === lab.id && isActiveReservation(r, now)
    )
    if (targetStatus === 0 && lab.status !== 0 && active.length) {
      return fail('该实验室存在未完成的有效预约，暂不允许关闭', 409)
    }
    // 仅在实际缩窄开放时段时校验，放宽时间不会误拦已有预约
    const shrinksHours =
      (nextOpen && (!lab.open_time || nextOpen > lab.open_time)) ||
      (nextClose && (!lab.close_time || nextClose < lab.close_time))
    if (
      shrinksHours &&
      active.some((r) => (nextOpen && r.start_time < nextOpen) || (nextClose && r.end_time > nextClose))
    ) {
      return fail('缩窄开放时段与现有有效预约冲突，请先处理相关预约', 409)
    }
    Object.assign(lab, {
      name: body.name ?? lab.name,
      location: body.location ?? lab.location,
      capacity: body.capacity ?? lab.capacity,
      open_time: nextOpen,
      close_time: nextClose,
      img: body.img ?? lab.img,
      description: body.description ?? lab.description,
      status: targetStatus
    })
    saveDb(db)
    return ok(lab, '更新实验室成功')
  }

  if (labDetailMatch && method === 'delete') {
    if (currentUser.role !== 'admin') return fail('仅管理员可删除实验室', 403, 403)
    const id = Number(labDetailMatch[1])
    if (db.equipments.some((e) => e.lab_id === id))
      return fail('请先删除或迁移该实验室下属设备', 400)
    // 与后端外键语义对齐：存在任何关联预约记录（含历史记录）均禁止删除
    if (db.reservations.some((r) => r.lab_id === id)) {
      return fail('存在关联预约记录，无法删除该实验室', 400)
    }
    db.labs = db.labs.filter((l) => l.id !== id)
    saveDb(db)
    return ok(null, '删除实验室成功')
  }

  // 6. 设备管理与查询
  if (method === 'get' && rawUrl === '/api/equipment/list') {
    const kw = (params.keywords || '').trim().toLowerCase()
    const labFilter = params.lab_id ? Number(params.lab_id) : null
    const statusFilter =
      params.status !== undefined && params.status !== null && params.status !== ''
        ? Number(params.status)
        : null
    const filtered = db.equipments
      .filter((e) => {
        if (labFilter && e.lab_id !== labFilter) return false
        if (statusFilter !== null && e.status !== statusFilter) return false
        if (
          kw &&
          !e.name.toLowerCase().includes(kw) &&
          !(e.spec || '').toLowerCase().includes(kw)
        ) {
          return false
        }
        return true
      })
      .sort((a, b) => b.id - a.id)
      .map((e) => ({
        ...e,
        lab_name: db.labs.find((l) => l.id === e.lab_id)?.name || '未知实验室'
      }))
    return ok(paginate(filtered, params.page, params.page_size))
  }

  if (rawUrl === '/api/equipment' && method === 'post') {
    if (currentUser.role !== 'admin') return fail('仅管理员可新增设备', 403, 403)
    const quantity = Number(body.quantity ?? 1)
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 1000)
      return fail('设备数量无效', 422)
    const eq = {
      id: db.nextEquipmentId++,
      lab_id: Number(body.lab_id),
      name: (body.name || '').trim(),
      spec: body.spec || '',
      quantity,
      status: body.status ?? 1,
      img: body.img || '',
      description: body.description || ''
    }
    db.equipments.push(eq)
    saveDb(db)
    return ok(eq, '新增设备成功')
  }

  const eqDetailMatch = /^\/api\/equipment\/(\d+)$/.exec(rawUrl)
  if (eqDetailMatch && method === 'put') {
    if (currentUser.role !== 'admin') return fail('仅管理员可更新设备', 403, 403)
    const eq = db.equipments.find((e) => e.id === Number(eqDetailMatch[1]))
    if (!eq) return fail('设备不存在', 404)
    const quantity = Number(body.quantity ?? eq.quantity)
    if (!Number.isInteger(quantity) || quantity < 1 || quantity > 1000)
      return fail('设备数量无效', 422)
    const now = nowIso().slice(0, 16)
    const active = db.reservations.filter(
      (r) =>
        r.equipment_id === eq.id && [0, 1].includes(r.status) && r.date + 'T' + r.end_time > now
    )
    if (active.length && (body.status === 0 || Number(body.lab_id ?? eq.lab_id) !== eq.lab_id)) {
      return fail('该设备存在有效预约，无法停用或迁移', 409)
    }
    if (peakUsage(active) > quantity) return fail('设备数量不能低于已有预约的同时占用量', 409)
    Object.assign(eq, {
      lab_id: body.lab_id ?? eq.lab_id,
      name: body.name ?? eq.name,
      spec: body.spec ?? eq.spec,
      quantity,
      status: body.status ?? eq.status,
      img: body.img ?? eq.img,
      description: body.description ?? eq.description
    })
    saveDb(db)
    return ok(eq, '更新设备成功')
  }

  if (eqDetailMatch && method === 'delete') {
    if (currentUser.role !== 'admin') return fail('仅管理员可删除设备', 403, 403)
    const id = Number(eqDetailMatch[1])
    if (db.reservations.some((r) => r.equipment_id === id)) {
      return fail('该设备存在关联预约记录，无法删除', 400)
    }
    db.equipments = db.equipments.filter((e) => e.id !== id)
    saveDb(db)
    return ok(null, '删除设备成功')
  }

  // 7. 预约提交 / 列表 / 取消 / 审核
  if (rawUrl === '/api/reservation/availability' && method === 'get') {
    const result = availability(db, params, nowIso())
    return result.error ? fail(result.error) : ok(result)
  }
  if (rawUrl === '/api/reservation/list' && method === 'get') {
    const onlyMine = params.only_mine === true || params.only_mine === 'true'
    const statusFilter =
      params.status !== undefined && params.status !== null && params.status !== ''
        ? Number(params.status)
        : null
    const labFilter = params.lab_id ? Number(params.lab_id) : null
    const filtered = db.reservations
      .filter((r) => {
        if (currentUser.role !== 'admin' || onlyMine) {
          if (r.user_id !== currentUser.id) return false
        }
        if (statusFilter !== null && r.status !== statusFilter) return false
        if (labFilter && r.lab_id !== labFilter) return false
        return true
      })
      .sort((a, b) => b.id - a.id)
      .map((r) => enrichReservation(db, r))
    return ok(paginate(filtered, params.page, params.page_size))
  }

  if (rawUrl === '/api/reservation' && method === 'post') {
    const res = validateAndCreateReservation(db, currentUser, body, true)
    if (res.error) return fail(res.error, res.code || 400)
    return ok(res.record, '预约已提交，请等待管理员审核')
  }

  const cancelMatch = /^\/api\/reservation\/(\d+)\/cancel$/.exec(rawUrl)
  if (cancelMatch && method === 'put') {
    const rec = db.reservations.find((r) => r.id === Number(cancelMatch[1]))
    if (!rec) return fail('预约记录不存在', 404)
    if (rec.user_id !== currentUser.id) return fail('只能取消自己的预约', 403, 403)
    if (rec.status !== 0) return fail('当前状态已不可取消', 400)
    rec.status = 3
    saveDb(db)
    return ok(enrichReservation(db, rec), '预约已取消')
  }

  const auditMatch = /^\/api\/reservation\/(\d+)\/audit$/.exec(rawUrl)
  if (auditMatch && method === 'put') {
    if (currentUser.role !== 'admin') return fail('仅管理员可审核预约', 403, 403)
    const rec = db.reservations.find((r) => r.id === Number(auditMatch[1]))
    if (!rec) return fail('预约记录不存在', 404)
    if (rec.status !== 0) return fail('该预约已审核过，不允许重复变更状态', 400)
    const targetStatus = Number(body.status)
    if (![1, 2].includes(targetStatus)) return fail('非法审核状态', 422)
    if (targetStatus === 1) {
      const lab = db.labs.find((l) => l.id === rec.lab_id)
      if (lab?.status !== 1) return fail('目标实验室当前不可用，无法审核通过')
      if (rec.date + 'T' + rec.end_time <= nowIso().slice(0, 16)) {
        rec.status = 3
        saveDb(db)
        return fail('该预约时段已过期，无法审核通过')
      }
      const reason = hoursError(lab, rec.date, rec.start_time, rec.end_time)
      if (reason) return fail(reason)
      // 补齐设备归属、状态及并发容量复核（整合 PR #1）
      if (rec.equipment_id !== null) {
        const equipment = db.equipments.find((item) => item.id === rec.equipment_id)
        if (equipment?.status !== 1 || equipment.lab_id !== rec.lab_id) {
          return fail('目标设备当前不可用或已迁移，无法审核通过')
        }
        const overlaps = db.reservations.filter(
          (r) =>
            r.id !== rec.id &&
            [0, 1].includes(r.status) &&
            r.lab_id === rec.lab_id &&
            r.date === rec.date &&
            r.start_time < rec.end_time &&
            r.end_time > rec.start_time &&
            (r.equipment_id == null || r.equipment_id === equipment.id)
        )
        if (overlaps.some((r) => r.equipment_id == null) || peakUsage(overlaps) >= equipment.quantity) {
          return fail('目标时段已被占用或超出设备可用数量，无法审核通过', 409)
        }
      }
    }
    rec.status = targetStatus
    if (body.audit_remark !== undefined) {
      rec.audit_remark = String(body.audit_remark || '').trim() || null
    }
    saveDb(db)
    return ok(enrichReservation(db, rec), targetStatus === 1 ? '审核已通过' : '已拒绝该预约申请')
  }

  // 8. 管理员用户管理 CRUD
  if (rawUrl === '/api/user/admin-check' && method === 'get') {
    return currentUser.role === 'admin' ? ok({ ok: true }) : fail('无权限', 403, 403)
  }

  if (rawUrl === '/api/user/list' && method === 'get') {
    if (currentUser.role !== 'admin') return fail('仅管理员可查看用户列表', 403, 403)
    const kw = (params.keywords || '').trim().toLowerCase()
    const filtered = db.users
      .filter(
        (u) =>
          !kw || u.username.toLowerCase().includes(kw) || (u.name || '').toLowerCase().includes(kw)
      )
      .sort((a, b) => b.id - a.id)
      .map(sanitizeUser)
    return ok(paginate(filtered, params.page, params.page_size))
  }

  if (rawUrl === '/api/user' && method === 'post') {
    if (currentUser.role !== 'admin') return fail('仅管理员可新增用户', 403, 403)
    const username = (body.username || '').trim()
    if (!username) return fail('账号不能为空', 422)
    if (db.users.some((u) => u.username === username)) return fail('账号已存在', 400)
    const newUser = {
      id: db.nextUserId++,
      username,
      password: body.password || '123456',
      name: (body.name || username).trim(),
      role: body.role === 'admin' ? 'admin' : 'student',
      email: body.email || '',
      phone: body.phone || '',
      avatar: '',
      status: body.status ?? 1,
      token_version: 1
    }
    db.users.push(newUser)
    saveDb(db)
    return ok(sanitizeUser(newUser), '新增用户成功')
  }

  const userResetMatch = /^\/api\/user\/(\d+)\/reset-password$/.exec(rawUrl)
  if (userResetMatch && method === 'put') {
    if (currentUser.role !== 'admin') return fail('仅管理员可重置密码', 403, 403)
    const target = db.users.find((u) => u.id === Number(userResetMatch[1]))
    if (!target) return fail('用户不存在', 404)
    target.password = '123456'
    target.token_version += 1
    saveDb(db)
    return ok(null, `已将 ${target.username} 的密码重置为 123456`)
  }

  const userDetailMatch = /^\/api\/user\/(\d+)$/.exec(rawUrl)
  if (userDetailMatch && method === 'put') {
    if (currentUser.role !== 'admin') return fail('仅管理员可编辑用户', 403, 403)
    const target = db.users.find((u) => u.id === Number(userDetailMatch[1]))
    if (!target) return fail('用户不存在', 404)
    if (target.id === currentUser.id && body.status === 0) {
      return fail('不能禁用当前正在使用的管理员账号', 400)
    }
    Object.assign(target, {
      name: body.name ?? target.name,
      role: body.role ?? target.role,
      email: body.email ?? target.email,
      phone: body.phone ?? target.phone,
      status: body.status ?? target.status
    })
    saveDb(db)
    return ok(sanitizeUser(target), '更新用户成功')
  }

  if (userDetailMatch && method === 'delete') {
    if (currentUser.role !== 'admin') return fail('仅管理员可删除用户', 403, 403)
    const targetId = Number(userDetailMatch[1])
    if (targetId === currentUser.id) return fail('不能删除当前登录账号', 400)
    db.users = db.users.filter((u) => u.id !== targetId)
    saveDb(db)
    return ok(null, '删除用户成功')
  }

  // 9. AI 写操作一次性确认、放弃、回执与个人配额（与真实后端接口对齐）
  if (rawUrl === '/api/ai/quota' && method === 'get') {
    return ok({
      used_today: 0,
      daily_limit: 60,
      remaining_today: 60,
      rpm_limit: 6,
      mode: 'demo_local'
    })
  }

  const receiptMatch = /^\/api\/ai\/actions\/([^/]+)\/receipt$/.exec(rawUrl)
  if (receiptMatch && method === 'get') {
    const rec = (db.aiReceipts || {})[receiptMatch[1]]
    if (!rec || rec.user_id !== currentUser.id || rec.token_version !== currentUser.token_version) {
      return ok({ confirmed: false })
    }
    const verb = rec.cancelled ? '已取消' : '已提交'
    return ok({
      confirmed: true,
      reservation_id: rec.reservation_id,
      message: `已核实，预约 #${rec.reservation_id} ${verb}。`
    })
  }

  const confirmMatch = /^\/api\/ai\/actions\/([^/]+)\/confirm$/.exec(rawUrl)
  if (confirmMatch && method === 'post') {
    const actionId = confirmMatch[1]
    const action = db.pendingActions[actionId]
    if (!action) return fail('确认单不存在、已过期或已被使用，请重新发起', 404)
    if (action.user_id !== currentUser.id) return fail('无权确认他人待办操作', 403, 403)
    if (action.token_version !== currentUser.token_version) return fail('登录会话已过期', 404)
    delete db.pendingActions[actionId]
    if (!db.aiReceipts) db.aiReceipts = {}

    if (action.action_type === 'create_reservation') {
      const res = validateAndCreateReservation(db, currentUser, action.payload, true)
      if (res.error) {
        saveDb(db)
        return fail(res.error, res.code || 400)
      }
      db.aiReceipts[actionId] = {
        user_id: currentUser.id,
        token_version: currentUser.token_version,
        reservation_id: res.record.id,
        cancelled: false
      }
      saveDb(db)
      return ok(
        res.record,
        `✅ 预约已正式提交（编号 #${res.record.id}），当前状态为「待审核」，可到「我的预约」查看`
      )
    }

    if (action.action_type === 'cancel_reservation') {
      const rec = db.reservations.find((r) => r.id === Number(action.payload.reservation_id))
      if (!rec || rec.user_id !== currentUser.id || rec.status !== 0) {
        saveDb(db)
        return fail('预约状态已变化，当前不可取消', 400)
      }
      rec.status = 3
      db.aiReceipts[actionId] = {
        user_id: currentUser.id,
        token_version: currentUser.token_version,
        reservation_id: rec.id,
        cancelled: true
      }
      saveDb(db)
      return ok(enrichReservation(db, rec), `✅ 预约 #${rec.id} 已成功取消`)
    }
    return fail('未知操作类型', 400)
  }

  const rejectMatch = /^\/api\/ai\/actions\/([^/]+)\/reject$/.exec(rawUrl)
  if (rejectMatch && method === 'post') {
    const actionId = rejectMatch[1]
    const action = db.pendingActions[actionId]
    if (!action) return fail('确认单不存在或已处理', 404)
    if (action.user_id !== currentUser.id) return fail('无权操作他人草案', 403, 403)
    delete db.pendingActions[actionId]
    saveDb(db)
    return ok(null, '已放弃该操作草案（数据库未写入）')
  }

  return fail(`演示模式暂未实现接口：${method.toUpperCase()} ${rawUrl}`, 404, 404)
}

/** 轻量延时工具，支持 AbortSignal 立即中断模拟 SSE 打字流 */
function sleepWithSignal(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Aborted', 'AbortError'))
      return
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    function onAbort() {
      clearTimeout(timer)
      reject(new DOMException('Aborted', 'AbortError'))
    }
    signal?.addEventListener('abort', onAbort, { once: true })
  })
}

/**
 * 纯前端演示模式 AI 流式对话（复刻 SSE 事件帧：status -> tool_start/tool_end -> action_confirm -> token -> done）
 */
export async function handleDemoChatStream(messages, { onEvent, signal, headers }) {
  const db = loadDb()
  const currentUser = authenticate(db, headers)
  if (!currentUser) {
    throw new Error('登录已失效，请重新登录')
  }

  const userTurns = messages.filter((m) => m.role === 'user')
  const q = (userTurns.at(-1)?.content || '').trim()

  onEvent?.({ type: 'status', message: '正在连接演示智能体（本地规则 + 浏览器存储模拟）...' })
  await sleepWithSignal(220, signal)

  const emitTool = async (name, label, preview, sources) => {
    onEvent?.({ type: 'tool_start', name, label })
    await sleepWithSignal(360, signal)
    onEvent?.({ type: 'tool_end', name, label, preview, ...(sources?.length && { sources }) })
    await sleepWithSignal(160, signal)
  }

  let replyText = ''

  async function offer(type, payload, summary) {
    const tool =
      type === 'cancel_reservation' ? 'prepare_cancel_reservation' : 'prepare_lab_reservation'
    await emitTool(tool, summary.title, '待用户确认')
    const latest = loadDb()
    const user = authenticate(latest, headers)
    if (!user) throw new Error('登录已失效，请重新登录')
    const id = 'demo-' + crypto.randomUUID()
    latest.pendingActions[id] = {
      user_id: user.id,
      token_version: user.token_version,
      action_type: type,
      expires_at: Date.now() + ACTION_TTL * 1000,
      payload
    }
    saveDb(latest)
    onEvent?.({
      type: 'action_confirm',
      action_id: id,
      action_type: type,
      expires_in: ACTION_TTL,
      title: summary.title,
      summary
    })
  }

  const policy = demoPolicyAnswer(q)
  const asksAboutReservations = q.includes('我的预约') || (q.includes('查') && q.includes('预约'))
  const draft = requestedDraft(q)
  const mentionsCancellation =
    q.includes('取消') && (q.includes('预约') || /[#＃编号]/.test(q)) && !q.includes('查')
  const availabilityQuestion = /空闲|空档|有空|可用时段|可约|能约|(?:能否|能|可以|可否|可)\s*预约|预约.*(?:行吗|可以吗|可不可以)|还有空|余量|剩余|空余/
  const asksForAvailability = availabilityQuestion.test(q)

  // 草案始终使用明确的预约编号或完整的预约参数；且流式期间保存前会重新读取最新 localStorage
  if (policy) {
    await emitTool(
      'search_lab_docs',
      '查询演示规章',
      policy.sources.length ? '已找到相关规章资料' : '未找到相关规章资料',
      policy.sources
    )
    replyText = policy.text
  } else if (mentionsCancellation && draft !== 'cancel') {
    replyText = '本次没有发起取消，预约保持原状。'
  } else if (mentionsCancellation) {
    await emitTool('list_my_reservations', '查询我的预约', '查询可取消的预约')
    const latestDb = loadDb()
    const latestUser = authenticate(latestDb, headers)
    if (!latestUser) throw new Error('登录已失效，请重新登录')
    const pending = latestDb.reservations.filter(
      (r) => r.user_id === latestUser.id && r.status === 0
    )
    const { target, error } = cancellationTarget(pending, q)
    if (error) replyText = error
    else {
      const r = enrichReservation(latestDb, target)
      const title = '确认取消预约 #' + r.id
      const summary = {
        title,
        reservation_id: r.id,
        lab_name: r.lab_name,
        equipment_name: r.equipment_name,
        date: r.date,
        start_time: r.start_time,
        end_time: r.end_time,
        remark: r.remark
      }
      await offer('cancel_reservation', { reservation_id: r.id }, summary)
      replyText = '请核对取消对象 #' + r.id + '。只有点击确认执行后才会取消。'
    }
  } else if (asksForAvailability) {
    // 仅限明确改时段的只读追问，不从助手回答或旧草案推断新的预约请求。
    const timeOnly = /^(?:那|改成|改为|换成|换到|再查)[上午早中下晚凌晨零一二两三四五六七八九十\d:：点时分半到至~～—–-]+[，,]?(?:还是|先)?(?:只查|查一下|查)?(?:空档|有空|有空档|还有空|能约|能预约|可约)(?:吗|呢)?[?？。!！]?$/
    let query = q
    if (userTurns.length > 1 && timeOnly.test(q.replace(/\s/g, ''))) {
      const previous = userTurns.at(-2).content || ''
      const prior = parseBookingIntent(db, previous, formatDateOffset, true).payload
      if (prior && availabilityQuestion.test(previous)) {
        const lab = db.labs.find((l) => l.id === prior.lab_id)
        const device = db.equipments.find((e) => e.id === prior.equipment_id)
        if (lab && (!prior.equipment_id || device)) {
          query = [prior.date, lab.name, device?.name, q].join(' ')
        }
      }
    }
    const { payload, error } = parseBookingIntent(db, query, formatDateOffset, true)
    if (error) replyText = error
    else {
      await emitTool('get_availability', '查询可用时段', '读取当前演示数据')
      const result = availability(loadDb(), payload, nowIso())
      const scope = query !== q && !result.error
        ? [result.date, result.lab_name, result.equipment_name, payload.start_time + '–' + payload.end_time]
            .filter(Boolean).join(' ') + '，'
        : ''
      replyText = scope + describeOptions(result)
    }
  } else if (!asksAboutReservations && q.includes('预约') && draft !== 'create') {
    replyText = '本次没有发起预约。想查空档，可以问“明天物理实验室有哪些空闲时段？”'
  } else if (!asksAboutReservations && q.includes('预约')) {
    await emitTool('list_open_labs', '查询开放实验室列表', `共读取到 ${db.labs.length} 间实验室`)
    const latestDb = loadDb()
    const latestUser = authenticate(latestDb, headers)
    if (!latestUser) throw new Error('登录已失效，请重新登录')
    const { payload, error } = parseBookingIntent(latestDb, q, formatDateOffset)
    if (error) replyText = error
    else {
      const check = validateAndCreateReservation(latestDb, latestUser, payload, false)
      if (check.error) replyText = '无法生成确认单。' + check.error
      else {
        const { lab, equipment } = check
        const summary = {
          ...payload,
          lab_name: lab.name,
          equipment_name: equipment?.name ?? null,
          title: equipment ? '确认提交设备预约' : '确认提交实验室预约'
        }
        await offer('create_reservation', payload, summary)
        replyText =
          '已通过演示版本地检查。请核对' +
          lab.name +
          '（' +
          (equipment?.name || '整间') +
          '）' +
          payload.date +
          ' ' +
          payload.start_time +
          '~' +
          payload.end_time +
          '，确认后才会提交。'
      }
    }
  }
  // 场景 C：查当前开放实验室与设备
  else if (
    !asksAboutReservations &&
    (q.includes('开放') || q.includes('实验室') || q.includes('设备') || q.includes('几点'))
  ) {
    await emitTool('list_open_labs', '查询开放实验室列表', '读取本地演示库实验室状态')
    const openLabs = db.labs.filter((l) => l.status === 1)
    const rows = openLabs
      .map(
        (l) =>
          `| ${l.id} | ${l.name} | ${l.location} | ${l.open_time}~${l.close_time} | ${l.capacity} 人 |`
      )
      .join('\n')
    const eqCount = db.equipments.filter((e) => e.status === 1).length
    replyText =
      `### 当前开放中的实验室（共 ${openLabs.length} 间）\n\n` +
      `| ID | 实验室 | 位置 | 开放时间 | 容量 |\n|---|---|---|---|---|\n${rows}\n\n` +
      `目前全站共有 **${eqCount} 台** 正常可预约设备。你可以直接说 **「帮我预约明天 09:00-10:00 的物理实验室，备注做光学实验」** 来体验预约确认卡片！`
  }
  // 场景 D：查我的预约
  else if (asksAboutReservations) {
    const mine = db.reservations
      .filter((r) => r.user_id === currentUser.id)
      .sort((a, b) => b.id - a.id)
      .map((r) => enrichReservation(db, r))
    await emitTool('get_my_reservations', '查询我的预约', `找到 ${mine.length} 条预约记录`)
    const statusLabel = { 0: '待审核', 1: '已通过', 2: '已拒绝', 3: '已取消' }
    if (mine.length === 0) {
      replyText = '你名下暂时还没有预约记录，可以直接告诉我日期和时段发起预约！'
    } else {
      const rows = mine
        .map(
          (r) =>
            `| #${r.id} | ${r.lab_name} | ${r.equipment_name || '整间实验室'} | ${r.date} ${r.start_time}~${r.end_time} | ${statusLabel[r.status]} |`
        )
        .join('\n')
      replyText =
        `### 你的预约记录（共 ${mine.length} 条）\n\n` +
        `| 编号 | 实验室 | 设备 | 时段 | 状态 |\n|---|---|---|---|---|\n${rows}`
    }
  }
  // 默认引导回复
  else {
    replyText =
      `你好 **${currentUser.name}**！当前为 **GitHub Pages 纯前端交互体验模式**（无需真实大模型 Key 即可演示完整 SSE 流程与确认卡片）。\n\n` +
      `你可以试着对我说：\n` +
      `- \`现在有哪些开放中的实验室？各自几点开关门？\`\n` +
      `- \`帮我预约明天 09:00-10:00 的物理实验室，备注做光学实验\`\n` +
      `- \`帮我查一下我目前的预约记录\`\n` +
      `- \`化学实验室周末开不开门？能不能带零食进去？\``
  }

  // 逐小段模拟 SSE 打字机输出，保留真实「停止生成」中断体验
  const chunkSize = 6
  for (let i = 0; i < replyText.length; i += chunkSize) {
    const chunk = replyText.slice(i, i + chunkSize)
    onEvent?.({ type: 'token', content: chunk })
    await sleepWithSignal(22, signal)
  }

  onEvent?.({ type: 'done', model: 'demo-preview-simulator' })
}

/**
 * 全栈端到端验收测试（桌面 1440×900）
 *
 * 被替换部分：仅在 LLM HTTP 接口（/v1/chat/completions）使用确定性本地替身（e2e_mock_llm_server.py）。
 * 真实保留：Vue 3 前端、FastAPI 后端、LangGraph StateGraph、8 个业务工具、专用隔离 MySQL（lab_agent_e2e_*）、
 * 服务端二次确认闸门（Nonce）、持久化回执（AIReceipt）与权限隔离。
 *
 * 所有权与清理保证：
 * - 启动前先校验显式 E2E_DATABASE_URL 与 E2E_DB_OWNER_TOKEN（禁止回退默认库）；
 * - 将可读 run_id 与本轮独立随机 run_nonce 分离，每条预约均携带精确令牌；
 * - 每个用例 beforeEach 采集创建前基线，发起写操作前登记业务意图并同步落盘到可选的所有权日志；
 * - 优先登记 HTTP 响应返回的精确预约 ID；若响应丢失或登记前抛错，afterEach 仅按
 *   「基线之后新行 + 本轮随机 run_nonce + 全部精确业务字段」交叉核对，归属不明一律保留并报错；
 * - 删除在单一数据库事务内复核锁行、实际删除条数及回执级联结果，绝不按子串扩大删除范围。
 */
import fs from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'
import {
  buildOwnedRemark,
  generateRunNonce,
  parseAndValidateDbUrl,
  validateOwnerToken,
  validateRunId,
  validateRunNonce
} from './db-guard.mjs'
import {
  OwnershipAmbiguityError,
  captureReservationBaseline,
  cleanupOwnedReservations,
  countReceiptsForReservations,
  queryReservationsExact,
  reconcileOwnedReservations
} from './db-helper.mjs'

// 模块加载阶段立即校验数据库配置与标识，失败时零写库安全退出
parseAndValidateDbUrl(process.env.E2E_DATABASE_URL)
validateOwnerToken(process.env.E2E_DB_OWNER_TOKEN)

const SCREENSHOT_DIR = path.resolve(process.env.E2E_SCREENSHOT_DIR || 'e2e-artifacts/screenshots')
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })

const API_BASE = process.env.E2E_API_URL || 'http://127.0.0.1:18001'
const RUN_ID = validateRunId(process.env.E2E_RUN_ID || `pw-${Date.now()}`)
const RUN_NONCE = validateRunNonce(process.env.E2E_RUN_NONCE || generateRunNonce(), RUN_ID)
const ACTION_TTL_SECONDS = Number(process.env.E2E_ACTION_TTL_SECONDS || '300')
const JOURNAL_PATH = process.env.E2E_OWNERSHIP_JOURNAL || ''

// 每个测试用例独立维护基线、预期写入意图与已确认登记的精确记录
let currentBaseline = null
let knownRecords = []
let intents = []

/** 将本轮所有权上下文实时持久化到日志文件，供进程强制退出（taskkill / SIGKILL）后恢复清理。 */
function flushJournal() {
  if (!JOURNAL_PATH || !currentBaseline) return
  fs.mkdirSync(path.dirname(path.resolve(JOURNAL_PATH)), { recursive: true })
  const payload = {
    runId: RUN_ID,
    runNonce: RUN_NONCE,
    baselineMaxId: currentBaseline.maxId,
    baselineIds: currentBaseline.existingIds,
    knownRecords,
    intents
  }
  const tmpPath = `${JOURNAL_PATH}.tmp`
  fs.writeFileSync(tmpPath, JSON.stringify(payload, null, 2), 'utf-8')
  fs.renameSync(tmpPath, JOURNAL_PATH)
}

/** 在真正发起写请求之前登记业务意图（确保响应丢失或登记前抛错时可严格交叉核对）。 */
function recordIntent({ labId, date, startTime, endTime, exactRemark, userId = null }) {
  intents.push({
    labId: Number(labId),
    date,
    startTime,
    endTime,
    exactRemark,
    userId: userId == null ? null : Number(userId)
  })
  flushJournal()
}

/** 登记服务端响应返回的精确预约记录。 */
function recordKnown(reservation) {
  if (!reservation || !reservation.id) return
  const id = Number(reservation.id)
  if (knownRecords.some((r) => r.id === id)) return
  knownRecords.push({
    id,
    user_id: reservation.user_id == null ? null : Number(reservation.user_id),
    lab_id: Number(reservation.lab_id),
    date: reservation.date,
    start_time: reservation.start_time,
    end_time: reservation.end_time,
    remark: reservation.remark
  })
  flushJournal()
}

function nextWeekday(offsetDays = 14) {
  if (process.env.E2E_TARGET_DATE) return process.env.E2E_TARGET_DATE
  const d = new Date()
  d.setDate(d.getDate() + offsetDays)
  while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1)
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

async function loginUI(page, username, password) {
  await page.goto('/login')
  await page.getByPlaceholder(/请输入账号/).fill(username)
  await page.getByPlaceholder(/请输入密码/).fill(password)
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await page.waitForURL(/\/manager\/home/)
}

// Element Plus el-time-select 稳定选择：避免 popper 动画期元素 detached/invisible
async function pickTimeOption(page, dialog, label, value) {
  const wrapper = dialog.locator('.el-form-item').filter({ hasText: label }).locator('.el-select__wrapper')
  await wrapper.click()
  const dropdown = page.locator('.el-select__popper:visible').last()
  await dropdown.waitFor({ state: 'visible', timeout: 5000 })
  await dropdown.getByRole('option', { name: value, exact: true }).click()
  await dropdown.waitFor({ state: 'hidden', timeout: 5000 }).catch(() => {})
}

async function apiLogin(request, username, password) {
  const resp = await request.post(`${API_BASE}/api/auth/login`, { data: { username, password } })
  expect(resp.status()).toBe(200)
  const json = await resp.json()
  expect(json.code).toBe(200)
  return json.data.token
}

async function getLabsByName(request, token) {
  const resp = await request.get(`${API_BASE}/api/lab/list?status=1`, {
    headers: { Authorization: `Bearer ${token}` }
  })
  expect(resp.status()).toBe(200)
  const json = await resp.json()
  expect(json.code).toBe(200)
  const map = new Map()
  for (const lab of json.data.list) map.set(lab.name, lab.id)
  return map
}

function attachErrorGuards(page) {
  const errors = []
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`))
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      const text = msg.text()
      // 忽略我们刻意用 page.route 模拟的断网错误日志与 403/429 预期接口提示（不再吞掉意外的 404 静态资源）
      if (/net::ERR_FAILED|AxiosError|status of 403|status of 429/.test(text)) return
      if (/Failed to load resource.*(?:403|429|ERR_FAILED)/.test(text)) return
      errors.push(`console.error: ${text}`)
    }
  })
  return errors
}

test.beforeEach(() => {
  // 每个用例开始前采集数据库基线并重置本用例意图与已登记记录
  currentBaseline = captureReservationBaseline()
  knownRecords = []
  intents = []
  flushJournal()
})

test.afterEach(() => {
  if (!currentBaseline) return
  const reconciled = reconcileOwnedReservations({
    runId: RUN_ID,
    runNonce: RUN_NONCE,
    baselineMaxId: currentBaseline.maxId,
    baselineIds: currentBaseline.existingIds,
    knownRecords,
    intents
  })
  // 只要存在无法证明归属本轮的记录，保留现场并显式失败，绝不扩大删除集合
  if (reconciled.ambiguousRows.length > 0) {
    throw new OwnershipAmbiguityError(
      `清理中断：检测到 ${reconciled.ambiguousRows.length} 条归属不明记录，已全部保留`,
      { ambiguousIds: reconciled.ambiguousRows.map((x) => x.row?.id) }
    )
  }
  if (reconciled.verifiedRecords.length > 0) {
    cleanupOwnedReservations({
      runId: RUN_ID,
      runNonce: RUN_NONCE,
      verifiedRecords: reconciled.verifiedRecords
    })
  }
})

test('student manual booking, duplicate submit dedup, DB count check and cancel', async ({ page, request }) => {
  const errors = attachErrorGuards(page)
  const targetDay = nextWeekday(12)
  const remark = buildOwnedRemark('E2E-手动预约幂等', RUN_ID, RUN_NONCE, 'manual-ui')

  const studentToken = await apiLogin(request, 'student', '123456')
  const labMap = await getLabsByName(request, studentToken)
  const physicsLabId = labMap.get('物理实验室')
  expect(physicsLabId).toBeTruthy()

  await loginUI(page, 'student', '123456')
  await page.getByRole('menuitem', { name: '实验室列表' }).click()
  await page.waitForURL(/\/manager\/lablist/)
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-lab-list.png'), fullPage: false })

  const labCard = page.locator('.el-row .el-card').filter({ hasText: '物理实验室' }).first()
  await labCard.getByRole('button', { name: '预约实验室' }).click()
  const dialog = page.locator('.el-dialog').filter({ hasText: '预约实验室' })
  await expect(dialog).toBeVisible()

  await dialog.getByPlaceholder('请选择预约日期').fill(targetDay)
  await dialog.getByPlaceholder('请选择预约日期').press('Enter')
  await dialog.locator('.slot-panel').waitFor({ state: 'visible', timeout: 5000 })
  await pickTimeOption(page, dialog, '开始时间', '09:00')
  await pickTimeOption(page, dialog, '结束时间', '10:00')
  await dialog.locator('textarea').fill(remark)

  // 在发起提交前登记精确业务意图（供断网/强杀/登记前抛错后交叉核对）
  recordIntent({
    labId: physicsLabId,
    date: targetDay,
    startTime: '09:00',
    endTime: '10:00',
    exactRemark: remark
  })

  // 连点提交两次，验证 Idempotency-Key + 防抖保证隔离库严格落库 1 条
  const submitRespPromise = page.waitForResponse(
    (resp) => resp.url().includes('/api/reservation') && resp.request().method() === 'POST'
  )
  const submitBtn = dialog.getByRole('button', { name: /提交预约|确\s*定/ })
  await submitBtn.click()
  await submitBtn.click({ force: true, timeout: 500 }).catch(() => {})
  const submitResp = await submitRespPromise
  expect(submitResp.status()).toBe(200)
  const submitJson = await submitResp.json()
  expect(submitJson.code).toBe(200)

  // 故意在登记精确 ID 前抛错的测试钩子：验证 afterEach 仅靠「基线 + nonce + 精确业务字段」即可回收
  if (process.env.E2E_THROW_BEFORE_REGISTER === '1') {
    throw new Error('INTENTIONAL_THROW_BEFORE_REGISTER')
  }

  recordKnown(submitJson.data)
  await expect(dialog).toBeHidden({ timeout: 10_000 })

  const dbCheck = queryReservationsExact(remark)
  expect(dbCheck.count).toBe(1)
  expect(dbCheck.rows[0].status).toBe(0)
  const createdId = dbCheck.rows[0].id

  // 进程强制退出测试钩子：写入已落库标记后原地等待外部 taskkill /F（此时 afterEach 不会执行！）
  if (process.env.E2E_HOLD_FOR_KILL_FILE) {
    fs.writeFileSync(
      process.env.E2E_HOLD_FOR_KILL_FILE,
      JSON.stringify({ pid: process.pid, createdId, runId: RUN_ID, runNonce: RUN_NONCE }),
      'utf-8'
    )
    await page.waitForTimeout(30_000)
  }

  // 前往我的预约并取消（验证 UI 与 DB 状态一致）
  await page.getByRole('menuitem', { name: '我的预约' }).click()
  await page.waitForURL(/\/manager\/my-reservation/)
  const rowLoc = page.locator('.el-table__row').filter({ hasText: remark }).first()
  await expect(rowLoc).toContainText('待审核')
  await rowLoc.getByRole('button', { name: '取消预约' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: /确\s*定|确认/ }).click()
  await expect(rowLoc).toContainText('已取消')

  const afterCancel = queryReservationsExact(remark)
  expect(afterCancel.count).toBe(1)
  expect(afterCancel.rows[0].id).toBe(createdId)
  expect(afterCancel.rows[0].status).toBe(3)

  // 故意中断钩子：用于单独验证“测试抛错后 afterEach 精准清理并恢复”的场景
  if (process.env.E2E_FORCE_FAIL_AFTER_CREATE === '1') {
    throw new Error('INTENTIONAL_INTERRUPT_FOR_RECOVERY_TEST')
  }

  expect(errors, errors.join('\n')).toEqual([])
})

test('AI clarification, abandon, auto & manual receipt reconciliation across real page.reload, credential states and isolation', async ({ page, request }) => {
  const errors = attachErrorGuards(page)
  const targetDay = nextWeekday(15)
  const studentToken = await apiLogin(request, 'student', '123456')
  const labMap = await getLabsByName(request, studentToken)
  const physicsLabId = labMap.get('物理实验室')
  expect(physicsLabId).toBeTruthy()

  // 与 e2e_mock_llm_server.py 生成的精确备注格式保持完全一致
  const remarkAbandon = buildOwnedRemark('E2E确认测试', RUN_ID, RUN_NONCE, 'abandon')
  const remarkAuto = buildOwnedRemark('E2E确认测试', RUN_ID, RUN_NONCE, 'auto')
  const remarkManual = buildOwnedRemark('E2E确认测试', RUN_ID, RUN_NONCE, 'manual')

  await loginUI(page, 'student', '123456')
  await page.getByRole('menuitem', { name: 'AI 智能助手' }).click()
  await page.waitForURL(/\/manager\/ai-chat/)
  await expect(page.getByText(/今日剩余/)).toBeVisible()

  const textarea = page.locator('textarea')

  // 1. 缺时间追问：0 张确认卡、DB 0 写入
  await textarea.fill('帮我预约物理实验室')
  await textarea.press('Enter')
  await expect(page.getByText(/哪一天/)).toBeVisible()
  expect(queryReservationsExact(remarkAbandon).count).toBe(0)

  // 2. 完整信息生成第一张确认卡 -> 点击前 DB 0 写 -> 放弃销毁（DB 仍为 0）
  await textarea.fill(
    `E2E确认 [run=${RUN_ID}] [nonce=${RUN_NONCE}] [tag=abandon] lab_id=${physicsLabId} 预约物理实验室 ${targetDay} 09:00-10:00`
  )
  await textarea.press('Enter')
  const abandonCard = page.locator('.confirm-card').first()
  await expect(abandonCard).toBeVisible({ timeout: 15_000 })
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-ai-confirm-card.png'), fullPage: false })
  expect(queryReservationsExact(remarkAbandon).count).toBe(0)

  await abandonCard.getByRole('button', { name: '放弃' }).click()
  await expect(abandonCard).toContainText('已取消')
  expect(queryReservationsExact(remarkAbandon).count).toBe(0)

  // 3. 路径 A：后端已成功写库但前端未收到响应 -> 自动查回执恢复 -> 真正执行 page.reload()
  await page.getByRole('button', { name: '新对话' }).click()
  await expect(page.locator('.confirm-card')).toHaveCount(0)
  const autoSessionId = await page.locator('.chat-card').getAttribute('data-session-id')
  expect(autoSessionId).toBeTruthy()

  await textarea.fill(
    `E2E确认 [run=${RUN_ID}] [nonce=${RUN_NONCE}] [tag=auto] lab_id=${physicsLabId} 预约物理实验室 ${targetDay} 10:00-11:00`
  )
  await textarea.press('Enter')
  const autoCard = page.locator('.confirm-card').first()
  await expect(autoCard).toBeVisible({ timeout: 15_000 })
  const autoActionId = await autoCard.getAttribute('data-action-id')
  expect(autoActionId).toBeTruthy()
  expect(queryReservationsExact(remarkAuto).count).toBe(0)

  recordIntent({
    labId: physicsLabId,
    date: targetDay,
    startTime: '10:00',
    endTime: '11:00',
    exactRemark: remarkAuto
  })

  let autoConfirmWriteCalls = 0
  await page.route('**/api/ai/actions/*/confirm', async (route) => {
    autoConfirmWriteCalls += 1
    // 仅第一次让真实后端提交落库并中止响应模拟断网；后续若误发则继续计数并中止，确保 reload 期间绝不漏计
    if (autoConfirmWriteCalls === 1) {
      const realResp = await route.fetch()
      expect(realResp.status()).toBe(200)
      const realJson = await realResp.json()
      expect(realJson.code).toBe(200)
      recordKnown(realJson.data?.reservation)
    }
    await route.abort('failed')
  })

  await autoCard.getByRole('button', { name: '确认执行' }).click()
  await expect(autoCard).toContainText('已核实', { timeout: 10_000 })
  await expect(autoCard).toContainText('已确认执行')
  expect(autoConfirmWriteCalls).toBe(1)

  const autoDbBeforeReload = queryReservationsExact(remarkAuto)
  expect(autoDbBeforeReload.count).toBe(1)
  const autoResId = autoDbBeforeReload.rows[0].id
  recordKnown(autoDbBeforeReload.rows[0])
  expect(countReceiptsForReservations([autoResId])).toBe(1)

  // 真正刷新页面，重新定位原会话与原卡片，确认状态持久化且无重复提交按钮（此时拦截器仍保持挂载以捕获误发！）
  await page.reload()
  await page.waitForURL(/\/manager\/ai-chat/)
  expect(await page.locator('.chat-card').getAttribute('data-session-id')).toBe(autoSessionId)
  const autoCardReloaded = page.locator(`.confirm-card[data-action-id="${autoActionId}"]`)
  await expect(autoCardReloaded).toBeVisible()
  await expect(autoCardReloaded).toContainText('已确认执行')
  await expect(autoCardReloaded).toContainText('已核实')
  await expect(autoCardReloaded.getByRole('button', { name: '确认执行' })).toHaveCount(0)
  expect(autoConfirmWriteCalls).toBe(1)
  expect(queryReservationsExact(remarkAuto).count).toBe(1)
  await page.unroute('**/api/ai/actions/*/confirm')

  // 4. 路径 B：confirm 写库后断网且 receipt 也暂不可用 -> 停在「结果待核实」-> page.reload() -> 手动查询恢复
  await page.getByRole('button', { name: '新对话' }).click()
  await expect(page.locator('.confirm-card')).toHaveCount(0)
  const manualSessionId = await page.locator('.chat-card').getAttribute('data-session-id')
  expect(manualSessionId).toBeTruthy()
  expect(manualSessionId).not.toBe(autoSessionId)

  await textarea.fill(
    `E2E确认 [run=${RUN_ID}] [nonce=${RUN_NONCE}] [tag=manual] lab_id=${physicsLabId} 预约物理实验室 ${targetDay} 11:00-12:00`
  )
  await textarea.press('Enter')
  const manualCard = page.locator('.confirm-card').first()
  await expect(manualCard).toBeVisible({ timeout: 15_000 })
  const manualActionId = await manualCard.getAttribute('data-action-id')
  expect(manualActionId).toBeTruthy()

  recordIntent({
    labId: physicsLabId,
    date: targetDay,
    startTime: '11:00',
    endTime: '12:00',
    exactRemark: remarkManual
  })

  let manualConfirmWriteCalls = 0
  let receiptBlocked = true
  await page.route('**/api/ai/actions/*/confirm', async (route) => {
    manualConfirmWriteCalls += 1
    if (manualConfirmWriteCalls === 1) {
      const realResp = await route.fetch()
      expect(realResp.status()).toBe(200)
      const realJson = await realResp.json()
      expect(realJson.code).toBe(200)
      recordKnown(realJson.data?.reservation)
    }
    await route.abort('failed')
  })
  await page.route('**/api/ai/actions/*/receipt', async (route) => {
    if (receiptBlocked) {
      receiptBlocked = false
      await route.abort('failed')
      return
    }
    await route.continue()
  })

  await manualCard.getByRole('button', { name: '确认执行' }).click()
  await expect(manualCard).toContainText('结果待核实', { timeout: 10_000 })
  expect(manualConfirmWriteCalls).toBe(1)

  const manualDbMid = queryReservationsExact(remarkManual)
  expect(manualDbMid.count).toBe(1)
  recordKnown(manualDbMid.rows[0])

  // 刷新页面：必须仍停留在「结果待核实」且绝不自动重发 confirm 写请求！
  await page.reload()
  await page.waitForURL(/\/manager\/ai-chat/)
  expect(await page.locator('.chat-card').getAttribute('data-session-id')).toBe(manualSessionId)
  const manualCardReloaded = page.locator(`.confirm-card[data-action-id="${manualActionId}"]`)
  await expect(manualCardReloaded).toContainText('结果待核实')
  await expect(manualCardReloaded.getByRole('button', { name: '确认执行' })).toHaveCount(0)
  expect(manualConfirmWriteCalls).toBe(1)

  // 恢复网络后只能手动查询执行结果，绝不增加 confirm 写请求
  await manualCardReloaded.getByRole('button', { name: '查询执行结果' }).click()
  await expect(manualCardReloaded).toContainText('已核实', { timeout: 10_000 })
  await expect(manualCardReloaded).toContainText('已确认执行')
  expect(manualConfirmWriteCalls).toBe(1)
  expect(queryReservationsExact(remarkManual).count).toBe(1)

  // 再次刷新页面验证手动核实结果同样持久化
  await page.reload()
  await page.waitForURL(/\/manager\/ai-chat/)
  const manualCardFinal = page.locator(`.confirm-card[data-action-id="${manualActionId}"]`)
  await expect(manualCardFinal).toContainText('已确认执行')
  await expect(manualCardFinal).toContainText('已核实')
  await page.unroute('**/api/ai/actions/*/confirm')
  await page.unroute('**/api/ai/actions/*/receipt')

  // 5. 三类凭证状态分开验证：
  // (a) 从未存在的凭证 -> HTTP 200 + 响应体 code=404，DB 无新增
  const nonexistentResp = await request.post(`${API_BASE}/api/ai/actions/never-existed-${RUN_ID}/confirm`, {
    headers: { Authorization: `Bearer ${studentToken}` }
  })
  expect(nonexistentResp.status()).toBe(200)
  expect((await nonexistentResp.json()).code).toBe(404)
  expect(queryReservationsExact(remarkManual).count).toBe(1)

  // (b) 已成功消费的同一凭证再次提交 -> HTTP 200 + 响应体 code=404，DB 仍严格 1 条
  const replayResp = await request.post(`${API_BASE}/api/ai/actions/${manualActionId}/confirm`, {
    headers: { Authorization: `Bearer ${studentToken}` }
  })
  expect(replayResp.status()).toBe(200)
  expect((await replayResp.json()).code).toBe(404)
  expect(queryReservationsExact(remarkManual).count).toBe(1)

  // 6. 切换历史会话：切回自动核实会话与放弃会话均可正确定位原卡片状态
  await page.locator('.chat-header-actions .el-select').click()
  await page.locator('.el-select-dropdown__item:visible').nth(1).click()
  await expect(page.locator(`.confirm-card[data-action-id="${autoActionId}"]`)).toContainText('已确认执行')

  await page.locator('.chat-header-actions .el-select').click()
  await page.locator('.el-select-dropdown__item:visible').last().click()
  await expect(page.locator('.confirm-card').first()).toContainText('已取消')

  // 7. 前端拦截模拟 429 的 UI 错误气泡提示验证（注意：与后端真实限额 429 用例区分开）
  await page.route('**/api/ai/chat/stream', async (route) => {
    await route.fulfill({
      status: 429,
      contentType: 'application/json',
      body: JSON.stringify({ code: 429, message: '模拟限流：提问过于频繁，请稍后再试' })
    })
  })
  await textarea.fill('前端拦截模拟429测试')
  await textarea.press('Enter')
  await expect(page.locator('.error-bubble').last()).toContainText(/模拟限流|频繁|429/)
  await page.unroute('**/api/ai/chat/stream')

  // 8. 退出登录切换管理员账号：看不到学生的确认卡，且调原 action_id 回执返回 confirmed=false
  await page.locator('.header-user .el-dropdown').click()
  await page.getByRole('menuitem', { name: '退出登录' }).click()
  await page.waitForURL(/\/login/)
  await loginUI(page, 'admin', 'admin123')
  await page.getByRole('menuitem', { name: 'AI 智能助手' }).click()
  await page.waitForURL(/\/manager\/ai-chat/)
  await expect(page.locator('.confirm-card')).toHaveCount(0)
  await expect(page.locator('.chat-messages')).not.toContainText(RUN_ID)

  const adminToken = await apiLogin(request, 'admin', 'admin123')
  const adminReceipt = await request.get(`${API_BASE}/api/ai/actions/${manualActionId}/receipt`, {
    headers: { Authorization: `Bearer ${adminToken}` }
  })
  expect(adminReceipt.status()).toBe(200)
  const adminReceiptJson = await adminReceipt.json()
  expect(adminReceiptJson.code).toBe(200)
  expect(adminReceiptJson.data.confirmed).toBe(false)

  expect(errors, errors.join('\n')).toEqual([])
})

test('short TTL real server expiration returns body code 404 with zero write', async ({ page, request }) => {
  // 仅当以短 TTL 启动隔离后端时执行真实等待过期（避免常规 300s 模式长时间阻塞）
  test.skip(ACTION_TTL_SECONDS > 5, `当前后端 AI_ACTION_TTL_SECONDS=${ACTION_TTL_SECONDS}，短 TTL 实测在专项轮次中以 2s 启动`)
  const errors = attachErrorGuards(page)
  const targetDay = nextWeekday(16)
  const remarkExpire = buildOwnedRemark('E2E确认测试', RUN_ID, RUN_NONCE, 'expiry')
  const studentToken = await apiLogin(request, 'student', '123456')
  const labMap = await getLabsByName(request, studentToken)
  const physicsLabId = labMap.get('物理实验室')

  await loginUI(page, 'student', '123456')
  await page.getByRole('menuitem', { name: 'AI 智能助手' }).click()
  await page.waitForURL(/\/manager\/ai-chat/)
  const textarea = page.locator('textarea')
  await textarea.fill(
    `E2E确认 [run=${RUN_ID}] [nonce=${RUN_NONCE}] [tag=expiry] lab_id=${physicsLabId} 预约物理实验室 ${targetDay} 13:00-14:00`
  )
  await textarea.press('Enter')
  const card = page.locator('.confirm-card').first()
  await expect(card).toBeVisible({ timeout: 15_000 })
  const actionId = await card.getAttribute('data-action-id')
  expect(actionId).toBeTruthy()

  // 等待超过真实服务端/Redis TTL
  await page.waitForTimeout((ACTION_TTL_SECONDS + 1) * 1000)
  const expResp = await request.post(`${API_BASE}/api/ai/actions/${actionId}/confirm`, {
    headers: { Authorization: `Bearer ${studentToken}` }
  })
  expect(expResp.status()).toBe(200)
  expect((await expResp.json()).code).toBe(404)
  expect(queryReservationsExact(remarkExpire).count).toBe(0)
  expect(errors, errors.join('\n')).toEqual([])
})

test('conflict alternative labs, admin reject reason visible to student, approved cannot cancel, and role isolation', async ({ page, request }) => {
  const errors = attachErrorGuards(page)
  const targetDay = nextWeekday(18)
  const studentToken = await apiLogin(request, 'student', '123456')
  const labMap = await getLabsByName(request, studentToken)
  const csLabId = labMap.get('计算机实验室')
  const chemLabId = labMap.get('化学实验室')
  const phyLabId = labMap.get('物理实验室')
  expect(csLabId && chemLabId && phyLabId).toBeTruthy()

  const rConflict = buildOwnedRemark('E2E-冲突占位', RUN_ID, RUN_NONCE, 'conflict')
  const rReject = buildOwnedRemark('E2E-待拒绝', RUN_ID, RUN_NONCE, 'reject')
  const rApprove = buildOwnedRemark('E2E-待通过', RUN_ID, RUN_NONCE, 'approve')

  const mk = async (lab_id, start_time, end_time, remark) => {
    recordIntent({ labId: lab_id, date: targetDay, startTime: start_time, endTime: end_time, exactRemark: remark })
    const r = await request.post(`${API_BASE}/api/reservation`, {
      headers: { Authorization: `Bearer ${studentToken}` },
      data: { lab_id, date: targetDay, start_time, end_time, remark }
    })
    expect(r.status()).toBe(200)
    const j = await r.json()
    expect(j.code).toBe(200)
    recordKnown(j.data)
    return j.data.id
  }
  const conflictId = await mk(csLabId, '14:00', '15:00', rConflict)
  const rejectId = await mk(chemLabId, '09:00', '10:00', rReject)
  const approveId = await mk(phyLabId, '10:00', '11:00', rApprove)
  expect(conflictId && rejectId && approveId).toBeTruthy()

  // 1. 冲突弹窗看到替代时段与替代实验室，点击推荐项回填并消除冲突提示
  await loginUI(page, 'student', '123456')
  await page.getByRole('menuitem', { name: '实验室列表' }).click()
  await page.waitForURL(/\/manager\/lablist/)
  const csCard = page.locator('.el-row .el-card').filter({ hasText: '计算机实验室' }).first()
  await csCard.getByRole('button', { name: '预约实验室' }).click()
  const dialog = page.locator('.el-dialog').filter({ hasText: '预约实验室' })
  await expect(dialog).toBeVisible()
  await dialog.getByPlaceholder('请选择预约日期').fill(targetDay)
  await dialog.getByPlaceholder('请选择预约日期').press('Enter')
  await dialog.locator('.slot-panel').waitFor({ state: 'visible', timeout: 5000 })
  await pickTimeOption(page, dialog, '开始时间', '14:00')
  await pickTimeOption(page, dialog, '结束时间', '15:00')
  await expect(dialog).toContainText('同时段其他可用实验室')
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-conflict-recommendations.png'), fullPage: false })
  await dialog.locator('.slot-panel .el-button--primary.is-plain').first().click()
  await expect(dialog).not.toContainText('同时段其他可用实验室')
  await dialog.getByRole('button', { name: '取消' }).click()

  // 2. 普通学生无法直达 /manager/ai-usage，API 返回 HTTP 403
  await page.goto('/manager/ai-usage')
  await page.waitForURL(/\/manager\/home/)
  const usageResp = await request.get(`${API_BASE}/api/ai/usage`, {
    headers: { Authorization: `Bearer ${studentToken}` }
  })
  expect(usageResp.status()).toBe(403)

  // 3. 退出切换管理员审核拒绝与通过
  await page.locator('.header-user .el-dropdown').click()
  await page.getByRole('menuitem', { name: '退出登录' }).click()
  await page.waitForURL(/\/login/)

  await loginUI(page, 'admin', 'admin123')
  await page.getByRole('menuitem', { name: '预约审核管理' }).click()
  await page.waitForURL(/\/manager\/reservation-audit/)

  const rejRow = page.locator('.el-table__row').filter({ hasText: rReject }).first()
  await rejRow.getByRole('button', { name: '拒绝' }).click()
  const promptBox = page.locator('.el-message-box')
  await promptBox.locator('input').fill('设备例行安全校准')
  await promptBox.getByRole('button', { name: /确认拒绝|确\s*定/ }).click()
  await expect(rejRow).toContainText('已拒绝')
  await expect(rejRow).toContainText('设备例行安全校准')

  const appRow = page.locator('.el-table__row').filter({ hasText: rApprove }).first()
  await appRow.getByRole('button', { name: '通过' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: /确认通过|确\s*定/ }).click()
  await expect(appRow).toContainText('已通过')
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-admin-audit.png'), fullPage: false })

  await page.getByRole('menuitem', { name: 'AI 用量统计' }).click()
  await page.waitForURL(/\/manager\/ai-usage/)
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-admin-ai-usage.png'), fullPage: false })

  // 4. 切回学生：可见同一拒绝原因，已通过不可由学生取消（UI 与后端规则双重核实！）
  await page.locator('.header-user .el-dropdown').click()
  await page.getByRole('menuitem', { name: '退出登录' }).click()
  await page.waitForURL(/\/login/)
  await loginUI(page, 'student', '123456')
  await page.getByRole('menuitem', { name: '我的预约' }).click()
  await page.waitForURL(/\/manager\/my-reservation/)

  const stuRejRow = page.locator('.el-table__row').filter({ hasText: rReject }).first()
  await expect(stuRejRow).toContainText('已拒绝')
  await expect(stuRejRow).toContainText('设备例行安全校准')

  const stuAppRow = page.locator('.el-table__row').filter({ hasText: rApprove }).first()
  await expect(stuAppRow).toContainText('已通过')
  await expect(stuAppRow).toContainText('不可操作')
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'desktop-student-my-reservations.png'), fullPage: false })

  // 严格证明业务规则未放宽：先确认退出前的旧 Token 已因 token_version 递增而失效（401），
  // 再用新登录的 Token 调用取消已通过预约，必须被业务规则拒绝（HTTP 200 + code=400）
  const staleCancel = await request.put(`${API_BASE}/api/reservation/${approveId}/cancel`, {
    headers: { Authorization: `Bearer ${studentToken}` }
  })
  expect(staleCancel.status()).toBe(401)
  const freshStudentToken = await apiLogin(request, 'student', '123456')
  const forbidCancel = await request.put(`${API_BASE}/api/reservation/${approveId}/cancel`, {
    headers: { Authorization: `Bearer ${freshStudentToken}` }
  })
  expect(forbidCancel.status()).toBe(200)
  expect((await forbidCancel.json()).code).toBe(400)

  expect(errors, errors.join('\n')).toEqual([])
})

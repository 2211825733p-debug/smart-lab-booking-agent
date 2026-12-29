/**
 * 全栈 E2E 数据库安全校验、标识合法性校验与日志脱敏单一真源（frontend/e2e/db-guard.mjs）。
 *
 * 设计目的：
 * 1. 同时被 run-e2e-fullstack.mjs、db-helper.mjs 和 recover-cleanup.mjs 复用，避免各处规则漂移；
 * 2. 彻底禁止回退到任何固定本机库，也绝不只排除单个库名——要求显式传入符合专用前缀白名单的隔离库；
 * 3. 对所有连接串、密码与令牌进行脱敏，杜绝报错信息或日志泄露真实凭据。
 */
import crypto from 'node:crypto'

/** 允许的本机回环主机名。 */
export const ALLOWED_LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost'])

/** 专用隔离 E2E 数据库白名单正则：必须以 lab_agent_e2e_ 开头，防止误连业务库或任意既有库。 */
export const ISOLATED_DB_NAME_RE = /^lab_agent_e2e_[a-z0-9][a-z0-9_]{2,47}$/

/** 可读 run_id 校验正则：仅允许字母、数字与连字符，严禁 % _ * \ 引号或空白。 */
export const RUN_ID_RE = /^[A-Za-z0-9][A-Za-z0-9-]{2,47}$/

/** 本轮随机标识 run_nonce 校验正则：16~64 位十六进制随机串，与可读 run_id 分离。 */
export const RUN_NONCE_RE = /^[a-f0-9]{16,64}$/i

/** 隔离库所有权令牌校验正则：创建隔离库元数据表时写入并在每次启动/清理前核验。 */
export const OWNER_TOKEN_RE = /^[A-Za-z0-9_-]{12,64}$/

/** 隔离库元数据表固定用途标识。 */
export const ISOLATION_PURPOSE = 'smart-lab-e2e-isolated'

/**
 * 脱敏文本中的数据库连接串凭据、Redis 口令及显式指定的敏感令牌。
 * @param {unknown} input 原始日志或异常消息
 * @param {string[]} extraSecrets 需要额外掩码的敏感值列表
 * @returns {string} 脱敏后的安全文本
 */
export function sanitizeText(input, extraSecrets = []) {
  let text = String(input ?? '')
  // 掩码 mysql://、mysql+pymysql://、redis:// 等 URL 中的 user:pass@ 或 :pass@ 部分
  text = text.replace(/((?:mysql(?:\+pymysql)?|redis|rediss):\/\/)([^@\s/]+)@/gi, '$1***@')
  // 掩码常见键值对形式的口令与令牌
  text = text.replace(/((?:password|passwd|secret|token|owner_token|api_key)\s*[=:]\s*)([^\s,;'"&]+)/gi, '$1***')
  for (const secret of extraSecrets) {
    if (secret && String(secret).length >= 4) {
      text = text.split(String(secret)).join('***')
    }
  }
  return text
}

/** 生成 24 位十六进制本轮随机标识（与可读 run_id 完全分离）。 */
export function generateRunNonce() {
  return crypto.randomBytes(12).toString('hex')
}

/**
 * 校验可读 run_id 格式（拒绝空值、过短及任何 SQL 通配符或控制字符）。
 * @param {string} runId 本轮可读运行编号
 * @returns {string} 校验通过后的 runId
 */
export function validateRunId(runId) {
  const val = String(runId ?? '').trim()
  if (!RUN_ID_RE.test(val)) {
    throw new Error(
      `安全拦截：E2E_RUN_ID 非法（长度需 3~48 位，仅允许字母/数字/连字符，禁止通配符或空白）`
    )
  }
  return val
}

/**
 * 校验本轮随机标识 run_nonce，且确保其与可读 run_id 分离。
 * @param {string} runNonce 本轮随机十六进制标识
 * @param {string} [runId] 可选的可读 run_id，用于防混用校验
 * @returns {string} 小写化且校验通过的 runNonce
 */
export function validateRunNonce(runNonce, runId = '') {
  const val = String(runNonce ?? '').trim().toLowerCase()
  if (!RUN_NONCE_RE.test(val)) {
    throw new Error('安全拦截：E2E_RUN_NONCE 非法（必须为 16~64 位十六进制随机串）')
  }
  if (runId && val === String(runId).trim().toLowerCase()) {
    throw new Error('安全拦截：E2E_RUN_NONCE 不得与可读 E2E_RUN_ID 相同')
  }
  return val
}

/**
 * 校验隔离库所有权令牌（E2E_DB_OWNER_TOKEN）。
 * @param {string} ownerToken 所有权令牌
 * @returns {string} 校验通过的令牌
 */
export function validateOwnerToken(ownerToken) {
  const val = String(ownerToken ?? '').trim()
  if (!OWNER_TOKEN_RE.test(val)) {
    throw new Error(
      '安全拦截：缺少或非法的 E2E_DB_OWNER_TOKEN（需显式提供 12~64 位字母/数字/下划线/连字符）'
    )
  }
  return val
}

/**
 * 严格解析并校验隔离 E2E 数据库连接串。
 * 规则：
 * - 严禁缺失或回退到任何默认本机库；
 * - 报错信息绝不拼接原始 dbUrl（防止泄露账号密码）；
 * - 仅允许 mysql+pymysql:// 或 mysql:// 协议及 127.0.0.1 / localhost 回环地址；
 * - 库名必须匹配专用隔离白名单 /^lab_agent_e2e_[a-z0-9][a-z0-9_]{2,47}$/。
 * @param {string} rawDbUrl 原始 E2E_DATABASE_URL
 * @returns {{ dbUrl: string, host: string, port: string, dbName: string, sanitizedTarget: string }}
 */
export function parseAndValidateDbUrl(rawDbUrl) {
  if (!rawDbUrl || typeof rawDbUrl !== 'string' || !rawDbUrl.trim()) {
    throw new Error('安全拦截：必须显式设置 E2E_DATABASE_URL，禁止回退到任何默认本机数据库')
  }
  const dbUrl = rawDbUrl.trim()
  if (!/^mysql(?:\+pymysql)?:\/\//i.test(dbUrl)) {
    throw new Error('安全拦截：E2E_DATABASE_URL 协议非法（仅允许 mysql+pymysql:// 或 mysql://）')
  }

  let parsed
  try {
    parsed = new URL(dbUrl.replace(/^mysql\+pymysql:\/\//i, 'mysql://'))
  } catch {
    // 故意不拼接原始 dbUrl，避免密码或令牌泄露到报错与日志
    throw new Error('安全拦截：E2E_DATABASE_URL 格式无法解析（已隐藏原始连接串）')
  }

  const host = (parsed.hostname || '').toLowerCase()
  const port = parsed.port || '3306'
  const dbName = parsed.pathname.replace(/^\//, '').toLowerCase()

  if (!ALLOWED_LOOPBACK_HOSTS.has(host)) {
    throw new Error(`安全拦截：仅允许连接本机回环数据库，当前 host=${host || '<empty>'}`)
  }
  if (!dbName || dbName.includes('/') || !ISOLATED_DB_NAME_RE.test(dbName)) {
    throw new Error(
      `安全拦截：数据库名 '${dbName || '<empty>'}' 不符合专用 E2E 隔离库白名单（必须匹配 lab_agent_e2e_*）`
    )
  }

  return {
    dbUrl,
    host,
    port,
    dbName,
    sanitizedTarget: `${host}:${port}/${dbName}`
  }
}

/**
 * 构造无歧义的本轮预约备注，包含可读 run_id 与独立随机 run_nonce。
 * @param {string} baseLabel 业务描述前缀
 * @param {string} runId 可读运行编号
 * @param {string} runNonce 本轮随机标识
 * @param {string} [tag] 可选的用例标签（如 auto / manual / abandon / expiry）
 * @returns {string} 精确备注字符串
 */
export function buildOwnedRemark(baseLabel, runId, runNonce, tag = '') {
  const safeRunId = validateRunId(runId)
  const safeNonce = validateRunNonce(runNonce, safeRunId)
  const cleanTag = String(tag || '').trim()
  if (cleanTag && !/^[A-Za-z0-9-]{1,24}$/.test(cleanTag)) {
    throw new Error(`安全拦截：备注 tag 非法（仅允许字母/数字/连字符）`)
  }
  const marker = cleanTag
    ? `[e2e_run=${safeRunId};nonce=${safeNonce};tag=${cleanTag}]`
    : `[e2e_run=${safeRunId};nonce=${safeNonce}]`
  return `${baseLabel} ${marker}`
}

/** 判断备注文本是否精确携带指定随机标识令牌（避免前缀/子串重叠误匹配）。 */
export function hasExactNonceToken(remark, runNonce) {
  if (typeof remark !== 'string' || !runNonce) return false
  const target = `nonce=${runNonce.toLowerCase()}`
  const m = remark.match(/\[e2e_run=[A-Za-z0-9-]+;nonce=([a-f0-9]+)(?:;tag=[A-Za-z0-9-]+)?\]/i)
  return Boolean(m && `nonce=${m[1].toLowerCase()}` === target)
}

/** 判断备注文本是否精确携带指定可读 run_id 令牌（仅用于发现归属不明的可疑新记录）。 */
export function hasExactRunIdToken(remark, runId) {
  if (typeof remark !== 'string' || !runId) return false
  const m = remark.match(/\[e2e_run=([A-Za-z0-9-]+);nonce=[a-f0-9]+(?:;tag=[A-Za-z0-9-]+)?\]/i)
  return Boolean(m && m[1] === runId)
}

/**
 * 全栈 Playwright E2E 受控运行入口（frontend/scripts/run-e2e-fullstack.mjs）。
 *
 * 安全与设计原则：
 * 1. 可从任意干净副本直接启动：自动定位 backend/.venv Python 并显式设置 cwd=backend；
 * 2. 统一数据库安全门禁：调用 db-guard.mjs 严格校验显式 E2E_DATABASE_URL 与 E2E_DB_OWNER_TOKEN，
 *    禁止回退到任何固定本机库，也绝不只排除单个库名；所有报错均脱敏处理，不拼接原始连接串；
 * 3. 在执行 init_admin、init_demo_data、启动后端和清理前先核验 e2e_isolation_meta 所有权标记；
 * 4. 将可读 run_id 与独立随机标识 run_nonce 分离后传递给 Playwright 与后端替身；
 * 5. 无论成功、失败或中断均在 finally 中清理本脚本启动的全部子进程并原样传递退出码。
 */
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  generateRunNonce,
  parseAndValidateDbUrl,
  sanitizeText,
  validateOwnerToken,
  validateRunId,
  validateRunNonce
} from '../e2e/db-guard.mjs'
import { verifyAndEnsureIsolatedDb } from '../e2e/db-helper.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_DIR = path.resolve(__dirname, '..')
const REPO_ROOT = path.resolve(FRONTEND_DIR, '..')
const BACKEND_DIR = path.join(REPO_ROOT, 'backend')

/** 自动定位可用的后端 Python 解释器（兼容 Windows .venv / Linux .venv / E2E_PYTHON 覆盖）。 */
function findPython() {
  if (process.env.E2E_PYTHON && fs.existsSync(process.env.E2E_PYTHON)) {
    return process.env.E2E_PYTHON
  }
  const candidates = [
    path.join(BACKEND_DIR, '.venv', 'Scripts', 'python.exe'),
    path.join(BACKEND_DIR, '.venv', 'bin', 'python')
  ]
  for (const c of candidates) {
    if (fs.existsSync(c)) return c
  }
  return process.platform === 'win32' ? 'python' : 'python3'
}

/** 申请一个本机回环空闲端口。 */
function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const port = srv.address().port
      srv.close(() => resolve(port))
    })
  })
}

/** 轮询 HTTP 服务就绪（仅接受 2xx，且若子进程已提前退出则立即失败）。 */
async function waitForHttp(url, timeoutMs = 30_000, child = null) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (child && child.exitCode !== null) {
      throw new Error(`子进程已提前退出 (exit=${child.exitCode})，目标服务未就绪: ${url}`)
    }
    try {
      const resp = await fetch(url)
      if (resp.ok) return
    } catch {
      // 等待启动
    }
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`服务在 ${timeoutMs}ms 内未就绪: ${url}`)
}

const VITE_BIN = path.join(FRONTEND_DIR, 'node_modules', 'vite', 'bin', 'vite.js')
const PLAYWRIGHT_BIN = path.join(FRONTEND_DIR, 'node_modules', '@playwright', 'test', 'cli.js')

/** 跨平台温和结束子进程树（仅针对本脚本自己 spawn 的子进程）。 */
function stopChild(child) {
  if (!child || child.killed || child.exitCode !== null) return
  if (process.platform === 'win32') {
    spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
  } else {
    try {
      child.kill('SIGTERM')
    } catch {
      // 已退出
    }
  }
}

async function main() {
  const python = findPython()
  // 严禁任何默认本机库回退：必须显式提供专用隔离库 E2E_DATABASE_URL 与所有权令牌 E2E_DB_OWNER_TOKEN
  const dbInfo = parseAndValidateDbUrl(process.env.E2E_DATABASE_URL)
  const ownerToken = validateOwnerToken(process.env.E2E_DB_OWNER_TOKEN)
  const runId = validateRunId(process.env.E2E_RUN_ID || `run-${Date.now()}`)
  const runNonce = validateRunNonce(process.env.E2E_RUN_NONCE || generateRunNonce(), runId)

  // 在初始化账号、演示数据和启动后端之前先核验目标确实为空专用库或已登记本轮所有权标记
  const ownership = verifyAndEnsureIsolatedDb({
    allowInitEmpty: true,
    dbUrl: dbInfo.dbUrl,
    ownerToken
  })

  const llmPort = Number(process.env.E2E_LLM_PORT || (await getFreePort()))
  const apiPort = Number(process.env.E2E_API_PORT || (await getFreePort()))
  const webPort = Number(process.env.E2E_WEB_PORT || (await getFreePort()))

  const backendEnv = {
    ...process.env,
    APP_ENV: 'dev',
    DATABASE_URL: dbInfo.dbUrl,
    REDIS_URL: process.env.E2E_REDIS_URL ?? process.env.TEST_REDIS_URL ?? '',
    JWT_SECRET_KEY: process.env.E2E_JWT_SECRET_KEY || 'e2e-isolated-jwt-secret-key-at-least-32-chars',
    LLM_BASE_URL: `http://127.0.0.1:${llmPort}/v1`,
    LLM_API_KEY: 'e2e-stub-key',
    LLM_MODEL: 'e2e-deterministic-stub',
    LLM_ENABLED: 'true',
    LLM_USER_RPM: process.env.E2E_LLM_USER_RPM || '60',
    LLM_USER_DAILY_CALLS: process.env.E2E_LLM_USER_DAILY_CALLS || '200',
    LLM_DAILY_CALLS: process.env.E2E_LLM_DAILY_CALLS || '500',
    LLM_IP_RPM: process.env.E2E_LLM_IP_RPM || '200',
    AUTH_LOGIN_RPM: process.env.E2E_AUTH_LOGIN_RPM || '200',
    AUTH_LOGIN_ACCOUNT_RPM: process.env.E2E_AUTH_LOGIN_ACCOUNT_RPM || '200',
    RAG_WARMUP_ON_STARTUP: 'false',
    AI_ACTION_TTL_SECONDS: process.env.E2E_ACTION_TTL_SECONDS || '300',
    PYTHONUNBUFFERED: '1'
  }

  console.log(
    `[e2e-fullstack] run_id=${runId} nonce=${runNonce.slice(0, 8)}... target=${dbInfo.sanitizedTarget} ` +
      `meta_init=${ownership.initialized} ports=llm:${llmPort},api:${apiPort},web:${webPort}`
  )

  // 初始化测试账号与演示实验室/设备（幂等，仅在已通过隔离库核验后执行）
  const initAdmin = spawnSync(python, ['init_admin.py'], { cwd: BACKEND_DIR, env: backendEnv, stdio: 'inherit' })
  if (initAdmin.status !== 0) process.exit(initAdmin.status ?? 1)
  const initDemo = spawnSync(python, ['init_demo_data.py'], { cwd: BACKEND_DIR, env: backendEnv, stdio: 'inherit' })
  if (initDemo.status !== 0) process.exit(initDemo.status ?? 1)

  const children = []
  let exitCode = 1
  const cleanup = () => {
    for (const c of children.reverse()) stopChild(c)
  }
  process.on('SIGINT', () => { cleanup(); process.exit(130) })
  process.on('SIGTERM', () => { cleanup(); process.exit(143) })

  try {
    // 1. 启动确定性 OpenAI 兼容替身
    const llm = spawn(python, ['tests/e2e_mock_llm_server.py', String(llmPort)], {
      cwd: BACKEND_DIR,
      env: backendEnv,
      stdio: 'pipe'
    })
    children.push(llm)
    await waitForHttp(`http://127.0.0.1:${llmPort}/health`, 10_000, llm)

    // 2. 启动隔离 FastAPI 后端
    const api = spawn(
      python,
      ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(apiPort)],
      { cwd: BACKEND_DIR, env: backendEnv, stdio: 'pipe' }
    )
    children.push(api)
    await waitForHttp(`http://127.0.0.1:${apiPort}/api/health`, 30_000, api)

    // 3. 启动 Vite 前端（直接调用 vite.js，避免 Windows cmd/shell 异常退出）
    const web = spawn(
      process.execPath,
      [VITE_BIN, '--host', '127.0.0.1', '--port', String(webPort), '--strictPort'],
      {
        cwd: FRONTEND_DIR,
        env: {
          ...process.env,
          VITE_DEMO_MODE: 'false',
          VITE_BASE_PATH: '/',
          VITE_PROXY_TARGET: `http://127.0.0.1:${apiPort}`
        },
        stdio: 'pipe'
      }
    )
    children.push(web)
    await waitForHttp(`http://127.0.0.1:${webPort}/login`, 30_000, web)

    // 4. 运行 Playwright 全栈测试（直接调用 @playwright/test CLI）
    const extraArgs = process.argv.slice(2)
    const testArgs = extraArgs.length
      ? [PLAYWRIGHT_BIN, 'test', ...extraArgs]
      : [PLAYWRIGHT_BIN, 'test', '--project=fullstack-desktop', '--project=fullstack-mobile']

    exitCode = await new Promise((resolve, reject) => {
      const pw = spawn(process.execPath, testArgs, {
        cwd: FRONTEND_DIR,
        env: {
          ...process.env,
          E2E_BASE_URL: `http://127.0.0.1:${webPort}`,
          E2E_API_URL: `http://127.0.0.1:${apiPort}`,
          E2E_DATABASE_URL: dbInfo.dbUrl,
          E2E_DB_OWNER_TOKEN: ownerToken,
          E2E_PYTHON: python,
          E2E_RUN_ID: runId,
          E2E_RUN_NONCE: runNonce,
          E2E_ACTION_TTL_SECONDS: backendEnv.AI_ACTION_TTL_SECONDS
        },
        stdio: 'inherit'
      })
      pw.on('error', reject)
      pw.on('close', (code) => resolve(code ?? 1))
    })
  } finally {
    cleanup()
  }

  process.exit(exitCode)
}

main().catch((err) => {
  // 对顶层异常也做脱敏输出，确保原始连接串与令牌永不出现在日志中
  console.error(
    '[e2e-fullstack] FAILED:',
    sanitizeText(err?.message || err, [process.env.E2E_DB_OWNER_TOKEN, process.env.E2E_REDIS_URL])
  )
  process.exit(1)
})

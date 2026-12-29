/**
 * GitHub Pages 演示版 Playwright E2E 受控运行入口（frontend/scripts/run-e2e-demo.mjs）。
 *
 * 功能：
 * 1. 默认按与 Pages 完全一致的参数构建 dist/（传 E2E_SKIP_BUILD=1 时直接验证已有 dist/，保证“测试即发布”）；
 * 2. 启动轻量静态文件服务器，严格仅在 /smart-lab-booking-agent/ 子路径下提供服务，监听本机回环空闲端口；
 * 3. 等待服务就绪后运行 Playwright 的 demo-desktop 与 demo-mobile 项目；
 * 4. 无论成功或失败均在 finally 中关闭服务器并原样传递 Playwright 退出码。
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const FRONTEND_DIR = path.resolve(__dirname, '..')
const BASE_PATH = (process.env.VITE_BASE_PATH || '/smart-lab-booking-agent/').replace(/\/?$/, '/')
const DIST_DIR = path.resolve(process.env.E2E_DEMO_DIST || path.join(FRONTEND_DIR, 'dist'))

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ico': 'image/x-icon'
}

const VITE_BIN = path.join(FRONTEND_DIR, 'node_modules', 'vite', 'bin', 'vite.js')
const PLAYWRIGHT_BIN = path.join(FRONTEND_DIR, 'node_modules', '@playwright', 'test', 'cli.js')

/** 运行子进程并等待退出，原样返回退出码（直接调用 Node 入口避免 Windows shell 转义与 DEP0190）。 */
function runCommand(command, args, opts = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      cwd: FRONTEND_DIR,
      stdio: 'inherit',
      shell: false,
      ...opts
    })
    child.on('error', reject)
    child.on('close', (code) => resolve(code ?? 1))
  })
}

/** 在指定子路径下托管构建产物目录（严禁目录穿越）。 */
function startStaticServer(rootDir, basePath) {
  return new Promise((resolve, reject) => {
    const normalizedRoot = path.resolve(rootDir)
    const server = http.createServer((req, res) => {
      const reqUrl = new URL(req.url || '/', 'http://127.0.0.1')
      const pathname = decodeURIComponent(reqUrl.pathname)

      if (!pathname.startsWith(basePath)) {
        res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
        res.end('Not Found (outside base path)')
        return
      }

      const rel = pathname.slice(basePath.length) || 'index.html'
      const candidate = path.resolve(normalizedRoot, rel)
      if (!candidate.startsWith(normalizedRoot)) {
        res.writeHead(403)
        res.end('Forbidden')
        return
      }

      let filePath = candidate
      if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
        // 仅无扩展名路径兜底 index.html；静态资源缺失必须真实返回 404，防止误掩盖构建错误
        if (path.extname(rel)) {
          res.writeHead(404)
          res.end('Asset Not Found')
          return
        }
        filePath = path.join(normalizedRoot, 'index.html')
      }

      const ext = path.extname(filePath).toLowerCase()
      res.writeHead(200, { 'Content-Type': MIME_TYPES[ext] || 'application/octet-stream' })
      fs.createReadStream(filePath).pipe(res)
    })

    const port = Number(process.env.E2E_DEMO_PORT || 0)
    server.on('error', reject)
    server.listen(port, '127.0.0.1', () => {
      const addr = server.address()
      resolve({ server, url: `http://127.0.0.1:${addr.port}${basePath}` })
    })
  })
}

/** 轮询确认静态服务首页已就绪。 */
async function waitForReady(url, timeoutMs = 15_000) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url)
      if (resp.ok) return
    } catch {
      // 等待启动
    }
    await new Promise((r) => setTimeout(r, 200))
  }
  throw new Error(`演示静态服务在 ${timeoutMs}ms 内未就绪: ${url}`)
}

async function main() {
  if (process.env.E2E_SKIP_BUILD !== '1') {
    console.log(`[e2e-demo] Building demo bundle with VITE_BASE_PATH=${BASE_PATH}`)
    const buildCode = await runCommand(process.execPath, [VITE_BIN, 'build'], {
      env: {
        ...process.env,
        VITE_DEMO_MODE: 'true',
        VITE_BASE_PATH: BASE_PATH
      }
    })
    if (buildCode !== 0) process.exit(buildCode)
  }

  if (!fs.existsSync(path.join(DIST_DIR, 'index.html'))) {
    console.error(`[e2e-demo] 缺少演示构建产物: ${path.join(DIST_DIR, 'index.html')}`)
    process.exit(1)
  }

  const { server, url } = await startStaticServer(DIST_DIR, BASE_PATH)
  let exitCode = 1
  try {
    await waitForReady(url)
    console.log(`[e2e-demo] Serving ${DIST_DIR} at ${url}`)
    const extraArgs = process.argv.slice(2)
    exitCode = await runCommand(
      process.execPath,
      [PLAYWRIGHT_BIN, 'test', '--project=demo-desktop', '--project=demo-mobile', ...extraArgs],
      {
        env: {
          ...process.env,
          E2E_DEMO_URL: url
        }
      }
    )
  } finally {
    await new Promise((resolve) => server.close(() => resolve()))
  }
  process.exit(exitCode)
}

main().catch((err) => {
  console.error('[e2e-demo] FAILED:', err.message)
  process.exit(1)
})

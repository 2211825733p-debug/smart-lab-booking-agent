# Playwright 端到端测试运行说明

本目录包含两类自动化浏览器测试（桌面 `1440×900` 与手机 `390×844`）：

1. **纯前端演示版 E2E（`demo.spec.js`）**
   - 使用与 GitHub Pages 完全一致的 `VITE_DEMO_MODE=true VITE_BASE_PATH=/smart-lab-booking-agent/` 构建产物；
   - 由 `frontend/scripts/run-e2e-demo.mjs` 受控启动仅托管该子路径的轻量静态服务，验证零 `/api/` 请求、静态资源 200、Hash 路由刷新不 404 与零未捕获错误。
2. **全栈联调 E2E（`fullstack.spec.js`、`fullstack-mobile.spec.js`）**
   - **保留真实组件**：Vue 3 前端、FastAPI 后端、LangGraph `StateGraph`、8 个业务工具、隔离 MySQL 测试库（严禁 `lab_agent`）、二次确认闸门（Nonce）、`AIReceipt` 回执与权限隔离。
   - **被替换部分**：仅在 LLM HTTP 接口（`/v1/chat/completions`）使用本地确定性替身 `backend/tests/e2e_mock_llm_server.py`，零外网请求、零付费 API 调用。

## 一键运行命令

先设置 D 盘缓存（Windows PowerShell）：
```powershell
$env:TEMP = "D:\cache\tmp"; $env:TMP = "D:\cache\tmp"
$env:PLAYWRIGHT_BROWSERS_PATH = "D:\cache\playwright"
$env:npm_config_cache = "D:\cache\npm"
```

### 1. 演示版 E2E（自动构建 + 托管 + 运行 + 自动清理）
```powershell
cd frontend
npm run test:e2e:demo

# 若已在 CI/Pages 中构建好 frontend/dist，可直接测试同一份构建产物：
$env:E2E_SKIP_BUILD = "1"
npm run test:e2e:demo
```

### 2. 全栈 E2E（可从干净副本直接运行，自动起停替身/后端/前端）
```powershell
cd frontend
# 必须显式指定专用隔离库（库名须匹配 lab_agent_e2e_*）与所有权令牌（禁止回退默认库）
# 在独立测试终端注入 E2E_DATABASE_URL 和 E2E_DB_OWNER_TOKEN。
if (!$env:E2E_DATABASE_URL -or !$env:E2E_DB_OWNER_TOKEN) { throw "请先配置本机专用测试库和对应的所有权令牌" }
# 可选：接入隔离认证 Redis
# $env:E2E_REDIS_URL = "redis://:<RANDOM_PASSWORD>@127.0.0.1:16399/0"
# 可选：固定测试日期、可读运行 ID 与独立随机标识
# $env:E2E_TARGET_DATE = "2027-01-20"
# $env:E2E_RUN_ID = "round-1"
# $env:E2E_RUN_NONCE = "<24位十六进制随机串，留空自动生成>"
npm run test:e2e:fullstack
```

### 3. 短 TTL 真实服务端过期专项 E2E
```powershell
cd frontend
# 在独立测试终端注入 E2E_DATABASE_URL 和 E2E_DB_OWNER_TOKEN。
if (!$env:E2E_DATABASE_URL -or !$env:E2E_DB_OWNER_TOKEN) { throw "请先配置本机专用测试库和对应的所有权令牌" }
$env:E2E_ACTION_TTL_SECONDS = "2"
npm run test:e2e:fullstack -- --project=fullstack-desktop -g "short TTL"
```

## 安全与清理约定

- `db-guard.mjs` 为 `run-e2e-fullstack.mjs`、`db-helper.mjs` 和 `recover-cleanup.mjs` 的统一校验入口：强制要求显式 `E2E_DATABASE_URL`（仅本机回环且库名必须匹配 `lab_agent_e2e_*`）与 `E2E_DB_OWNER_TOKEN`，禁止回退到任何固定本机库，所有异常均脱敏输出。
- 在初始化账号、演示数据、启动后端和清理前，统一核验 `e2e_isolation_meta` 表；已存在其他表但缺少该标记的非专用库会被直接拒绝。
- 可读 `E2E_RUN_ID` 与随机 `E2E_RUN_NONCE` 分离；落库断言使用精确 `remark = :exact_remark`，绝不使用模糊 `LIKE` 子串扫描。
- 清理优先按响应返回的精确预约 ID；仅当响应丢失或登记前抛错时，才用「创建前基线 + 本轮随机 `run_nonce` + 全部精确业务字段」交叉核对。归属不明的记录一律保留并报错；删除在单一事务内锁行复核实际删除条数及回执级联结果。
- 进程强制退出（`taskkill /F` / `SIGKILL`）时 `afterEach` 不会运行，需使用所有权日志执行 `node e2e/recover-cleanup.mjs <journalPath>` 完成恢复清理。
- 报告与脱敏截图默认输出至 `frontend/e2e-artifacts/`（可通过 `PLAYWRIGHT_JSON_OUTPUT` 与 `E2E_SCREENSHOT_DIR` 指定独立路径，已 `.gitignore`）。

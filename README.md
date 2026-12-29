# 智能实验室预约系统 · Smart Lab Booking Agent

[![CI](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/ci.yml)
[![GitHub Pages](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/pages.yml/badge.svg)](https://2211825733p-debug.github.io/smart-lab-booking-agent/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**选实验室、查空档、预约设备。** 目标时段已满时，系统找出最多三个等长空档。学生核对时间和设备后确认提交，管理员在同一套系统中审核。

[打开在线演示](https://2211825733p-debug.github.io/smart-lab-booking-agent/) · [在 Codespaces 运行全栈](https://codespaces.new/2211825733p-debug/smart-lab-booking-agent?quickstart=1) · [系统架构与 ADR](docs/ARCHITECTURE.md) · [面试指南](docs/INTERVIEW_GUIDE.md) · [v0.3.0 候选版说明](docs/releases/v0.3.0.md) · [v0.2.0 更新说明](docs/releases/v0.2.0.md) · [评测报告](docs/evaluation/README.md)

## 试一次预约冲突

1. 打开演示，点击「一键体验学生端」，进入「AI 智能助手」。如果之前改动过示例数据，可以先重置。
2. 输入「明天的物理实验室有哪些空闲时段？」。初始数据中，明天 14:00 至 15:30 已有设备预约。
3. 输入「帮我预约明天 14:00-15:00 的物理实验室」。查看推荐时间，再选一个空档生成确认卡。只有点击「确认执行」才会提交。

| 运行方式 | 适合体验的内容 |
|---|---|
| GitHub Pages | 学生与管理员切换、时段冲突、审核和确认卡。数据保存在当前浏览器，助手按本地规则响应。 |
| Docker Compose / Codespaces | Vue 3、FastAPI、MySQL、Redis、LangGraph 与 ChromaDB。普通预约无需模型密钥，真实对话需配置模型服务。 |

## 工程重点

- **并发预约**。用 InnoDB 行锁串行化同一资源的写入，按时间区间内的同时占用峰值计算可用台数。相邻时段可以连续预约。
- **助手与确认**。8 个工具分别负责查询、知识库检索和生成草案。SSE 推送工具进度与回答。确认单绑定用户和登录会话，五分钟后失效。
- **可复现评测**。[24 项工具检查](docs/evaluation/tools.md)和[独立检索复核](docs/evaluation/holdout/rag.md)分别记录结果和耗时。真实模型的回答需要单独评测。

## 流程演示

以下录屏展示学生从对话生成草案到查看待审核记录的流程。

<p align="center">
  <img src="docs/screenshots/ai-booking-demo.gif" alt="AI 预约完整流程演示" width="88%" />
</p>

---

## 🚀 快速启动

> **大模型 API Key 与模型下载说明（必读）：**
> - **不填写 `LLM_API_KEY` 也能正常使用**：登录注册、个人中心、用户/实验室/设备管理、预约提交与冲突检测、取消/审核、首页看板等**全部传统业务功能均不依赖大模型 Key**。
> - **开启 AI 智能助手**：填入任意 OpenAI 兼容接口（如 DeepSeek、通义千问 DashScope、硅基流动等）的 `LLM_API_KEY`、`LLM_BASE_URL` 与 `LLM_MODEL` 即可。
> - **首次 RAG 向量模型下载**：后端启动后会在后台异步预热（不阻塞 `/api/health` 与传统预约登录），首次加载需联网下载 `BAAI/bge-small-zh-v1.5`（约 95 MB）并缓存至 `HF_HOME` 离线复用；如在离线或 CI 环境运行，可设 `RAG_WARMUP_ON_STARTUP=false` 延迟到首次检索时加载。

### 在线演示

无需注册登录 GitHub、无需等待容器启动，点击链接即可直接在浏览器体验全部界面、权限切换、时段冲突检测、预约审核与模拟 AI 对话确认卡片：

- **🌐 立即访问：[https://2211825733p-debug.github.io/smart-lab-booking-agent/](https://2211825733p-debug.github.io/smart-lab-booking-agent/)**
- **演示说明**：该站点通过 GitHub Pages 托管纯前端交互演示包（数据存放在访客自己浏览器的 `localStorage`，顶部可一键「重置示例数据」）；如需体验真实的 MySQL 行锁并发控制、真实大模型调用与 ChromaDB RAG 检索，请使用下方 Codespaces 或 Docker Compose。

### 方式一：GitHub Codespaces 云端零安装试跑（免本机配环境，真实全栈）

> 💡 使用**访客自己 GitHub 账号的免费云端额度**在浏览器中一键拉起整套项目，不占用作者服务器，也不会暴露作者 API Key。

点击下方按钮创建 Codespace 后，容器会自动执行 [`.devcontainer/start.sh`](.devcontainer/start.sh) 拉起全栈，并在就绪后自动弹出 **5173 端口** 前端页面（登录演示账号 `admin / admin123` 或 `student / 123456`）：

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/2211825733p-debug/smart-lab-booking-agent?quickstart=1)

如需在 Codespaces 内体验 AI 对话，打开底部终端注入你自己的 Key 并刷新后端容器即可：

```bash
export LLM_API_KEY="sk-your-key"
docker compose up -d backend
```

### 方式二：Docker Compose 一键启动（推荐本机运行）

无需本地安装 Python、Node 或 MySQL，一条命令拉起 MySQL 8.0 + Redis + FastAPI + Vue/Nginx（首次启动自动建库并写入演示账号与示例实验室/设备）：

```bash
# 1. 克隆仓库
git clone https://github.com/2211825733p-debug/smart-lab-booking-agent.git
cd smart-lab-booking-agent

# 2. （可选）如需体验 AI 对话，可在当前终端注入你的大模型 Key（不设也可直接启动传统功能）
# Linux/macOS: export LLM_API_KEY="sk-your-key"
# Windows PS : $env:LLM_API_KEY="sk-your-key"

# 3. 构建并启动服务（后端 Dockerfile 默认安装纯 CPU 版 PyTorch；首次构建需联网拉取基础镜像与依赖）
docker compose up -d --build
```

启动完成后访问：
- 前端页面：`http://localhost:5173/`
- 后端 Swagger 文档：`http://127.0.0.1:8000/docs`
- 数据库探活接口：`http://127.0.0.1:8000/api/health`

### 方式三：本地开发环境启动

环境要求：**Python 3.12+**、**Node.js 22+**、**MySQL 5.7 / 8.0**（新建空库 `lab_agent`，字符集 `utf8mb4`）。

```bash
# 1. 准备 MySQL 空库
# CREATE DATABASE IF NOT EXISTS lab_agent CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

# 2. 启动后端（8000 端口）
cd backend
python -m venv .venv
# Windows 激活：.\.venv\Scripts\activate  |  macOS/Linux：source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # 按注释修改 DATABASE_URL / JWT_SECRET_KEY / 可选 LLM_API_KEY
python init_admin.py      # 写入本地开发测试账号（幂等，可重复执行）
python init_demo_data.py  # 写入 3 间演示实验室与 6 台设备（幂等）
uvicorn app.main:app --reload

# 3. 新开终端启动前端（5173 端口）
cd frontend
npm install
npm run dev
```

**默认本地演示账号（由 `init_admin.py` 生成，仅供本地体验，请勿用于线上环境）：**
- 管理员：`admin` / `admin123`
- 学生：`student` / `123456`

---

## 📸 更多真实界面截图

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/home-dashboard.png" alt="首页聚合看板" />
      <br />
      <sub><b>首页聚合数据看板（管理员 / 学生双视角）</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/ai-agent-chat.png" alt="AI 智能助手" />
      <br />
      <sub><b>AI 智能助手（LangGraph Agent · SSE 流式过程可见）</b></sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/lab-reserve-dialog.png" alt="学生预约弹窗" />
      <br />
      <sub><b>学生端实验室浏览与复用预约弹窗</b></sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/reservation-audit.png" alt="管理员预约审核管理" />
      <br />
      <sub><b>管理员全站预约审核管理（筛选 + 单向状态机）</b></sub>
    </td>
  </tr>
</table>

---

## 真实模型与费用控制

后端默认使用 `deepseek-flash`，关闭思考模式和 SDK 自动重试。填写本机 `backend/.env` 中的 `LLM_API_KEY` 后重启后端。Compose 用户可在项目根目录执行 `docker compose --env-file backend/.env up -d --build`。使用其他服务时同时设置匹配的地址、模型名和密钥。请勿把密钥放入前端、版本库、截图或聊天记录。公开演示站始终使用本地模拟。

| 后端设置 | 默认值 | 作用 |
|---|---:|---|
| AUTH_LOGIN_RPM | 30 | 同一来源每 60 秒的登录尝试次数 |
| AUTH_LOGIN_ACCOUNT_RPM | 8 | 同一来源、同一账号每 60 秒的登录尝试次数 |
| AUTH_REGISTER_RPM | 5 | 同一来源每 60 秒的注册尝试次数 |
| LLM_DAILY_BUDGET_FEN | 200 | 全站每日估算预算，单位为分 |
| LLM_INPUT_YUAN_PER_MILLION | 2 | 每百万输入 Token 的估算单价，单位为元 |
| LLM_OUTPUT_YUAN_PER_MILLION | 8 | 每百万输出 Token 的估算单价，单位为元 |
| LLM_ENABLED | true | 设为 false 并重启可暂停 AI，普通预约仍可使用 |
| LLM_USER_RPM | 6 | 每个登录用户在连续 60 秒内的提问次数，普通和流式请求共用 |
| LLM_USER_DAILY_CALLS | 60 | 每人每天的模型请求上限 |
| LLM_DAILY_CALLS | 300 | 全站每天的模型请求上限 |
| LLM_TURN_CALLS | 4 | 一轮提问最多调用模型的次数，包含工具执行后的再次生成 |
| LLM_MAX_CONTEXT_CHARS | 16000 | 单次模型输入的消息正文与工具参数字符数上限，含历史记录及工具结果 |
| LLM_MAX_OUTPUT_TOKENS | 512 | 单次生成上限 |
| LLM_TIMEOUT | 45 | SDK 请求超时秒数 |

按北京时间零点重置日额度。每次向模型发送前预扣一次，超时或失败也计入。请求进入时额度已用尽返回 HTTP 429，流开始后达到限制则发送 SSE error。调用次数和输入字符数无法直接换算为金额。独立运行的评测、其他应用和直接使用同一密钥的请求不共享网站额度。

Compose 通过 Redis 共享计数。Redis 故障或生产环境未配置 Redis 时暂停 AI 服务。开发环境未配置 Redis 时仅单进程计数，重启清零。密钥一旦泄露请立即在服务商控制台轮换。

管理员在「AI 智能实验室助手」中点击「今日 AI 用量」可查看全站模型请求次数、Token、预留和已估算费用。仅真实后端提供 `GET /api/ai/usage`。每次调用前按消息与工具描述的 UTF-8 字节数加格式余量、最大输出量预留费用，收到用量后按输入与输出 Token 结算。费用以整数微元累计。未收到用量时保留预扣至当日结束。费率参考 [DeepSeek Flash 公开价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰时段、未命中缓存口径。切换服务或调价时请更新费率。预留和结算都属于估算，无法保证服务商账单的硬上限。

登录、注册对通过格式校验的请求分别限流，超限返回 429 和 Retry-After。Compose 仅信任来自 frontend 服务且由 Nginx 覆写的 X-Real-IP。直接启动后端时默认使用连接来源。设置 AUTH_TRUSTED_PROXY_HOST 前请确认反代会覆盖这个请求头。已配置的 Redis 不可用时认证请求返回 503。

## 预约对话与断线恢复

[预约提示词](backend/app/services/booking_prompt.py) 供同步、流式对话和 live 评测共用。先分辨制度咨询、实时查询、预约和取消。实时事实来自工具，资料仅作参考。每轮最多发起一次草案请求，仍需用户点击确认。聊天框限制每条 4000 个字符，仅携带最近 9 组完整问答。后端按上下文预算移除最旧的完整轮次，保留当前提问和工具结果。如果当前轮本身超限，提示缩小查询范围。

确认预约或取消时，数据库在同一事务中写入预约变更和回执。新表 ai_action_receipts 由后端启动时创建，需要建表权限。回执不保存完整确认码，随预约删除。断线后前端通过 `GET /api/ai/actions/{action_id}/receipt` 核对当前用户和会话版本的结果，不重复提交。查不到回执表示结果待核实，可稍后再查或查看我的预约。

## AI 评测与复现

[评测结果及运行方法](docs/evaluation/README.md) · [工具明细](docs/evaluation/tools.md) · [检索复测](docs/evaluation/rag.md) · [独立复核](docs/evaluation/holdout/rag.md)

本地工具回归通过 24/24。保持向量检索阈值 0.45，整理两篇知识文档后，同一批领域问题首位命中从 11/12 提升到 12/12，独立复核的 8 条领域问题和 2 条无关问题也通过。上述结果来自固定参数和本地向量检索。DeepSeek Flash 的[首轮完整测试](docs/evaluation/flash/live.md)通过 29/39，调整工具提示后的[定向复测](docs/evaluation/flash/recheck/live.md)通过 11/14，工具与参数检查通过 14/14。两次样本范围不同。12 月 24 日的[完整评测与修正记录](docs/evaluation/flash/2026-12-24/README.md)中，39 道原题通过 35 道，沿用首次评分规则通过 34 道，另有 8 道预约专项题通过 7 道。此后针对查询位置、取消和断网重试调整了提示词，仅做定向复测。

## 🧪 自动化测试与 CI

向 main 推送或向 main 提交 PR 时，[CI](.github/workflows/ci.yml) 并行执行四项检查。

1. 后端在 MySQL 8.0 和专用 Redis 上执行不含 RAG 的核心测试、工具回归和离线编排评测。
2. 前端安装锁定依赖，运行单测与标准构建。
3. Playwright 在桌面和手机视口验证演示版。
4. Docker Compose 构建镜像并验证登录、预约与取消。

[RAG 评测](.github/workflows/rag-eval.yml) 独立运行。参阅[候选版验证记录](docs/DEVELOPMENT_PROGRESS.md)和[浏览器测试说明](frontend/e2e/README.md)。

在独立测试终端中显式指定专用测试库 TEST_DATABASE_URL。确保 REDIS_URL 为空，TEST_REDIS_URL 仅指向专用测试实例。切勿在业务库运行测试。

本地复现命令：

```bash
# 后端全量测试（仅在专用测试库执行，包含需要本地 BGE 模型的 RAG 中文语义召回用例）
cd backend
pytest -v

# 仅运行不依赖本地向量模型的核心测试（与 GitHub Actions CI 一致）
pytest -v -m "not rag"

# 前端测试与生产打包
cd ../frontend
npm test
npm run build
```

覆盖范围：5 线程并发抢约防超卖（1 成功 / 4 冲突）、并发设备迁移快照漂移重试、实验室关闭/缩窄时段活跃预约拦截、三表 `joinedload` 2 条 SQL 断言、IDOR 403 越权取消、审核状态机与过期扫描、5 线程并发登出 `token_version` 原子自增、图片魔数与扩展名/MIME 配对拦截、6 线程并发 Agent 工具独立 Session 隔离、服务端二次确认闸门（0 直写 / 跨用户 403 / 重放 404）、SSE 7 帧协议与 RAG 中文召回。

---

## 🗺️ 系统架构与关键工程实现

### 1. 分层架构

```mermaid
flowchart TD
    User["浏览器 (Vue 3 + Element Plus)"] --> Router["路由守卫 (JWT + Admin RBAC)"]
    Router --> Net["Axios 拦截器 / fetch SSE 流解析"]
    Net --> Proxy["Vite 代理 / Nginx (/api, /uploads)"]
    Proxy --> API["FastAPI 路由 + 4层全局异常处理"]
    API --> Auth["JWT + token_version 实时鉴权"]
    Auth --> Biz["Service 单一业务真源"]
    Auth --> Agent["LangGraph StateGraph (8 个工具)"]
    Agent --> RAG[("ChromaDB + BGE-small-zh")]
    Agent --> Confirm["一次性确认单 · Redis 或单进程内存"]
    Confirm --> Biz
    Biz --> MySQL[("MySQL (InnoDB 行锁)")]
```

### 2. AI 写操作两阶段服务端二次确认时序

```mermaid
sequenceDiagram
    participant U as 学生浏览器 (AIChat.vue)
    participant S as FastAPI SSE (/api/ai/chat/stream)
    participant G as LangGraph Agent (StateGraph)
    participant C as 确认闸门 (action_confirm_service)
    participant DB as MySQL (reservation_service)

    U->>S: POST /api/ai/chat/stream ("帮我约明天 9-11 点化学实验室")
    S->>G: astream_events(v2)
    G-->>S: tool_start / tool_end (get_today -> list_open_labs)
    G->>C: prepare_lab_reservation (校验 + 生成 5 分钟一次性 Nonce，不写库)
    C-->>G: { requires_confirmation: true, action_id, summary }
    S-->>U: SSE action_confirm 帧 + token 逐字回复
    Note over U: 聊天气泡渲染「🛡️ 待你确认」交互卡片（数据库此时 0 写入）
    U->>S: 用户点击「确认执行」-> POST /api/ai/actions/{action_id}/confirm
    S->>C: 重新校验 JWT + 归属人 + 原子消费 Nonce
    C->>DB: reservation_service.create_reservation (父行 FOR UPDATE 防超卖)
    DB-->>U: 返回真实预约编号（状态：待审核）
```

### 3. 核心工程要点速览
- **并发预约与统一锁顺序**：`create_reservation`、`update_equipment`、`update_lab` 遵循 `labs → equipments → reservations` 的升序加锁约定，配合左闭右开 `[s1, e1)` 区间判定与整间/设备交叉互斥，避免超卖并降低死锁概率。
- **查询治理**：设备列表、预约列表及首页近期动态统一使用 `joinedload` 预加载关联表，避免列表页 N+1 / 3N+1 查询。
- **LangGraph 并行工具隔离**：`build_tools` 捕获用户编号和会话版本，每个数据库工具独立借还 `SessionLocal()`，避免 `ToolNode` 并行执行时共享同步 ORM Session。
- **会话安全与输入防护**：`users.token_version` 使用 SQL 表达式 `token_version + 1` 原子递增；密码按 UTF-8 72 字节校验；Markdown 输出经 `marked + DOMPurify` 清洗；公开图片上传校验扩展名/MIME 配对及 16 字节文件头魔数。

---

## 查询空档与冲突推荐

登录后在预约弹窗选择日期，查看当天可用区间。设备余量显示整个连续区间内的最低可用台数。选择冲突时段后，点击推荐只会填入表单，最终提交仍会重新检查。也可问助手“明天的物理实验室有哪些空闲时段？”。

- `GET /api/reservation/availability` 接收 `lab_id` 和 `date`（YYYY-MM-DD），可选 `equipment_id`。同时传入 `start_time` 和 `end_time`（HH:MM）会校验指定区间。
- `windows` 返回当天可用区间，`available` 表示所选时段能否预约。冲突时 `alternatives` 最多返回三项，优先当天距离期望起点最近的同等时长空档，同距离优先较晚时段。当天数量不足再按时间顺序向后查询六天。备选之间可重叠，不会预留库存。
- 真实 Agent 调用 `get_availability`。GitHub Pages 使用浏览器本地演示数据模拟同样的规则。

## 部署与确认单

1. **跨实例确认**。Compose 默认启动内网 Redis 7.4，启用 AOF 和数据卷。裸机运行需先安装更新后的 `backend/requirements.txt`。设置 `REDIS_URL` 时，所有后端实例使用同一个 Redis 数据库，五分钟内确认和放弃只允许一次。Redis 不可用时返回错误，避免不同实例产生独立草案。未设置地址时保留单进程内存模式。确认单先消费再写入 MySQL，提交失败需重新生成。CI 使用 `TEST_REDIS_URL` 指向专用测试库。
2. **后台过期定时扫描**：当前在 FastAPI `lifespan` 中启动 60 秒轮询协程，多 Worker 部署会重复扫描；生产环境建议拆分为独立定时任务进程，或结合 MySQL `GET_LOCK` / Redis 分布式锁确保单实例执行。
3. **入口限流与迁移**：公网暴露前建议在 Nginx/网关层增加登录、上传与 AI 接口限流及用户配额，并使用 Alembic 管理数据库结构迁移。

---

## 📂 目录结构与随仓学习资料

```text
smart-lab-booking-agent/
├── .github/workflows/ci.yml     # GitHub Actions 云端 CI（MySQL pytest + Vite build + Playwright + Docker Compose）
├── docker-compose.yml           # MySQL + Redis + FastAPI + Vue/Nginx 一键编排
├── backend/
│   ├── app/                     # FastAPI 分层源码（api / schemas / services / models / dependencies / common / utils）
│   ├── data/kb/                 # RAG 实验室规章制度 Markdown（预约规则 / 安全规范 / 开放时间 / 设备使用）
│   └── tests/                   # pytest 回归测试套件
├── frontend/                    # Vue 3 + Element Plus + Vite 8（含 SSE 流式解析、DOMPurify、分包构建与 Nginx 配置）
├── docs/screenshots/            # 真实界面截图与预约流程动图
└── notes/                       # 随仓开源学习与面试资料
```

### 📚 随仓开源的学习与面试资料

| 资料文档 | 内容说明 |
|---|---|
| [`notes/逐章大白话知识点精讲.md`](notes/逐章大白话知识点精讲.md) | 第 01–26 章通俗版知识点精讲，适合边看代码边理解底层原理 |
| [`notes/逐章优化与原版课程差异对照表.md`](notes/逐章优化与原版课程差异对照表.md) | 逐章记录相比原版课程修复的 Bug、并发锁、安全加固与测试补全 |
| [`notes/FastAPI-LangGraph-智能实验室预约系统-面试题库与深度解析.md`](notes/FastAPI-LangGraph-智能实验室预约系统-面试题库与深度解析.md) | 30 道项目高频面试题、口语回答思路与排坑复盘 |
| [`notes/FastAPI-LangGraph-智能实验室预约系统-学习笔记.md`](notes/FastAPI-LangGraph-智能实验室预约系统-学习笔记.md) | 27 集课程大纲与数据库/模块演进总览 |

---

## 🤝 参与贡献与致谢

- 欢迎提交 Issue 或 PR，详见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。
- **原版免费视频教程**：[B 站 · 【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统（UP 主：程序员青戈 · 共 27 集）](https://www.bilibili.com/video/BV13hbP6zEUd)
- **官方免费文字文档**：[ai.codenice.cn/free/ai-smart-lab-booking](https://ai.codenice.cn/free/ai-smart-lab-booking)
- **社区参考实现**：[GitHub · glfs11/lab-agent](https://github.com/glfs11/lab-agent)

本项目采用 [MIT License](LICENSE) 开源。如果源码、测试用例或学习笔记对你有帮助，欢迎点一颗 ⭐ **Star**！

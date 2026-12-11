<div align="center">

# 🧪 智能实验室预约系统（Smart Lab Booking Agent）

**基于 FastAPI + LangGraph + ChromaDB RAG + Vue 3 的全栈 AI 智能实验室预约与管理系统**

[![CI](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/ci.yml)
[![GitHub Pages](https://github.com/2211825733p-debug/smart-lab-booking-agent/actions/workflows/pages.yml/badge.svg)](https://2211825733p-debug.github.io/smart-lab-booking-agent/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)](https://langchain-ai.github.io/langgraph/)
[![Vue 3](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/2211825733p-debug/smart-lab-booking-agent?quickstart=1)

> **🌐 在线演示网站（1 秒免安装直达体验）：[https://2211825733p-debug.github.io/smart-lab-booking-agent/](https://2211825733p-debug.github.io/smart-lab-booking-agent/)**  
> 支持学生/管理员一键登录、预约提交与冲突拦截、审批流与 AI 确认卡片演示（基于浏览器 `localStorage` 沙盒）；完整 MySQL 并发锁与真实大模型部署请见下方 [快速启动](#-快速启动)。

> **English Summary:** A full-stack AI-assisted laboratory & equipment booking system built with **FastAPI, SQLAlchemy 2.0, MySQL, LangGraph, ChromaDB (RAG), and Vue 3**. Features pessimistic row-locking conflict detection, closure-scoped Agent tools with server-side one-time confirmation nonces, SSE token/tool streaming, JWT `token_version` revocation, Docker Compose setup, and GitHub Actions CI (MySQL pytest + Vite build + Docker Compose full-stack smoke test). Live frontend interactive preview available via GitHub Pages.

[流程演示](#-真实-ai-预约完整流程演示约-30-秒) · [核心功能](#-核心功能与用户流程) · [快速启动](#-快速启动) · [界面截图](#-更多真实界面截图) · [测试与 CI](#-自动化测试与-ci) · [系统架构](#-系统架构与关键工程实现) · [学习资料](#-随仓开源的学习与面试资料)

</div>

---

## 🎬 真实 AI 预约完整流程演示（约 30 秒）

> 录制自本地真实运行界面（演示账号 `student`）：自然语言查询开放实验室与设备 → 发起预约请求 → LangGraph 调用 `prepare_lab_reservation` 生成服务端待确认卡片（不直写库）→ 用户显式点击「确认执行」完成提交 → 跳转「我的预约」验证落库与「待审核」状态。

<p align="center">
  <img src="docs/screenshots/ai-booking-demo.gif" alt="AI 预约完整流程演示" width="88%" />
</p>

---

## ✨ 核心功能与用户流程

- **学生端**：浏览开放中的实验室与设备 → 提交整间实验室或单台设备预约（自动检测时间段冲突与整室/设备互斥）→ 在「我的预约」跟踪状态或取消待审核预约 → 在「AI 智能助手」用自然语言查规章、查实时空闲资源、发起预约或取消草案。
- **管理员端**：查看全站聚合统计看板 → 管理用户（含密码重置与防自锁保护）、实验室与设备 → 在「预约审核管理」集中通过或拒绝待审核预约 → 超过结束时间仍未审核的预约由后台定时任务自动过期释放。
- **AI 智能体安全闭环**：结合本地中文规章知识库（ChromaDB + `BAAI/bge-small-zh-v1.5`）与实时数据库工具（LangGraph），通过 SSE 流式呈现思考与工具调用过程；涉及提交或取消预约的写操作**只生成 5 分钟有效的服务端一次性确认卡片**，经用户亲自点击「确认执行」后才写入 MySQL。

---

## 🚀 快速启动

> **大模型 API Key 与模型下载说明（必读）：**
> - **不填写 `LLM_API_KEY` 也能正常使用**：登录注册、个人中心、用户/实验室/设备管理、预约提交与冲突检测、取消/审核、首页看板等**全部传统业务功能均不依赖大模型 Key**。
> - **开启 AI 智能助手**：填入任意 OpenAI 兼容接口（如 DeepSeek、通义千问 DashScope、硅基流动等）的 `LLM_API_KEY`、`LLM_BASE_URL` 与 `LLM_MODEL` 即可。
> - **首次 RAG 向量模型下载**：后端启动后会在后台异步预热（不阻塞 `/api/health` 与传统预约登录），首次加载需联网下载 `BAAI/bge-small-zh-v1.5`（约 95 MB）并缓存至 `HF_HOME` 离线复用；如在离线或 CI 环境运行，可设 `RAG_WARMUP_ON_STARTUP=false` 延迟到首次检索时加载。

### 方式零：GitHub Pages 在线演示网站（推荐访客 1 秒体验界面与流程）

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

无需本地安装 Python、Node 或 MySQL，一条命令拉起 MySQL 8.0 + FastAPI + Vue/Nginx（首次启动自动建库并写入演示账号与示例实验室/设备）：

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

## 🧪 自动化测试与 CI

本仓库配置了 [GitHub Actions CI](.github/workflows/ci.yml)，每次推送到 `main` 或发起 PR 时自动并行执行 3 个检查（见顶部实时 CI 徽章）：
1. **Backend pytest (MySQL 8.0)**：拉起 MySQL 8.0 容器，初始化演示数据并运行 10 项核心后端测试（`pytest -v -m "not rag"`）；
2. **Frontend Vite Build**：在 Node.js 22 下执行 `npm ci && npm run build`；
3. **Docker Compose & Full-Stack Smoke**：校验 `docker compose config --quiet`，使用 Buildx 构建 `./backend`（CPU 版 PyTorch）与 `./frontend`（Node + Nginx）镜像（`push: false`），并实际启动 MySQL 8.0 + FastAPI + Vue/Nginx 全栈（无大模型 Key、`RAG_WARMUP_ON_STARTUP=false`）端到端验证 `/api/health`、前端首页、经 Nginx 登录演示账号 `student`、查询实验室、提交预约与取消预约闭环。

本地复现命令：

```bash
# 后端全量测试（11 项，包含需要本地 BGE 模型的 RAG 中文语义召回用例）
cd backend
pytest -v

# 仅运行不依赖本地向量模型的 10 项核心测试（与 GitHub Actions CI 一致）
pytest -v -m "not rag"

# 前端生产打包
cd frontend
npm run build
```

覆盖范围：5 线程并发抢约防超卖（1 成功 / 4 冲突）、并发设备迁移快照漂移重试、实验室关闭/缩窄时段活跃预约拦截、三表 `joinedload` 2 条 SQL 断言、IDOR 403 越权取消、审核状态机与过期扫描、5 线程并发登出 `token_version` 原子自增、图片魔数与扩展名/MIME 配对拦截、6 线程并发 Agent 工具独立 Session 隔离、服务端二次确认闸门（0 直写 / 跨用户 403 / 重放 404）、SSE 7 帧协议与 RAG 中文召回。

---

## 🗺️ 系统架构与关键工程实现

### 1. 分层架构

```mermaid
flowchart LR
    User["浏览器 (Vue 3 + Element Plus)"] --> Router["路由守卫 (JWT + Admin RBAC)"]
    Router --> Net["Axios 拦截器 / fetch SSE 流解析"]
    Net --> Proxy["Vite 代理 / Nginx (/api, /uploads)"]
    Proxy --> API["FastAPI 路由 + 4层全局异常处理"]
    API --> Auth["JWT + token_version 实时鉴权"]
    Auth --> Biz["Service 单一业务真源"]
    Auth --> Agent["LangGraph StateGraph (7 闭包短连接工具)"]
    Agent --> RAG[("ChromaDB + BGE-small-zh")]
    Agent --> Confirm["服务端一次性 Nonce 确认闸门"]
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
- **并发预约与统一锁顺序**：`create_reservation`、`update_equipment`、`update_lab` 遵循 `labs → equipments → reservations` 的升序加锁约定，配合左闭右开 `[s1, e1)` 区间判定与整间/设备交叉互斥，防止并发超卖与死锁。
- **查询治理**：设备列表、预约列表及首页近期动态统一使用 `joinedload` 预加载关联表，避免列表页 N+1 / 3N+1 查询。
- **LangGraph 并行工具隔离**：`build_tools(user_id)` 仅捕获标量 `user_id`，每个数据库工具独立借还 `SessionLocal()`，避免 `ToolNode` 并行执行时共享同步 ORM Session。
- **会话安全与输入防护**：`users.token_version` 使用 SQL 表达式 `token_version + 1` 原子递增；密码按 UTF-8 72 字节校验；Markdown 输出经 `marked + DOMPurify` 清洗；公开图片上传校验扩展名/MIME 配对及 16 字节文件头魔数。

---

## ⚠️ 当前单进程部署边界说明

为了保持教学与本地复现的轻量性，当前默认实现面向**单进程部署**，若要扩展至多 Worker / 多实例公网生产环境，建议按以下路径演进：
1. **待确认票据持久化**：`backend/app/services/action_confirm_service.py` 当前将待确认 Nonce 存于进程内内存字典，进程重启或多 Worker 之间不会共享；生产多实例需迁移至 **Redis（SETEX + Lua 原子校验消费）或 MySQL 持久化表**。
2. **后台过期定时扫描**：当前在 FastAPI `lifespan` 中启动 60 秒轮询协程，多 Worker 部署会重复扫描；生产环境建议拆分为独立定时任务进程，或结合 MySQL `GET_LOCK` / Redis 分布式锁确保单实例执行。
3. **入口限流与迁移**：公网暴露前建议在 Nginx/网关层增加登录、上传与 AI 接口限流及用户配额，并使用 Alembic 管理数据库结构迁移。

---

## 📂 目录结构与随仓学习资料

```text
smart-lab-booking-agent/
├── .github/workflows/ci.yml     # GitHub Actions 云端 CI（MySQL pytest + Vite build + Docker Compose 全栈冒烟）
├── docker-compose.yml           # MySQL + FastAPI + Vue/Nginx 一键编排
├── backend/
│   ├── app/                     # FastAPI 分层源码（api / schemas / services / models / dependencies / common / utils）
│   ├── data/kb/                 # RAG 实验室规章制度 Markdown（预约规则 / 安全规范 / 开放时间 / 设备使用）
│   └── tests/                   # 11 项 pytest 回归测试套件
├── frontend/                    # Vue 3 + Element Plus + Vite 8（含 SSE 流式解析、DOMPurify、分包构建与 Nginx 配置）
├── docs/screenshots/            # 真实界面截图与 30 秒 AI 预约流程动图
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

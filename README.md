<div align="center">

# 🧪 智能实验室预约系统（Smart Lab Booking Agent）

**基于 FastAPI + LangGraph + ChromaDB RAG + Vue 3 的全栈 AI Agent 实战系统**

[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2-1C3C3C)](https://langchain-ai.github.io/langgraph/)
[![Vue 3](https://img.shields.io/badge/Vue-3.5-4FC08D?logo=vue.js&logoColor=white)](https://vuejs.org/)
[![Element Plus](https://img.shields.io/badge/Element%20Plus-2.14-409EFF)](https://element-plus.org/)
[![Tests](https://img.shields.io/badge/pytest-11%20passed-2ea44f)](backend/tests/)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

*不止是 CRUD + 套壳聊天框：包含父行悲观锁防超卖、三表 `joinedload` 消灭 3N+1、本地中文 RAG 增量向量库、LangGraph 闭包鉴权 7 工具、服务端一次性 Nonce 二次确认闸门、SSE 过程可见打字机流式输出、SQL 原子 `token_version` 会话吊销与 11 项一键可复现 `pytest` 回归测试。*

[快速启动](#-5-分钟本地极速启动) · [核心工程亮点](#-六大核心工程亮点对比原版教程升级) · [系统架构](#-系统整体架构与-agent-确认时序) · [自动化测试](#-一键运行自动化回归测试) · [配套学习与面试宝典](#-配套开源学习与面试资料)

</div>

---

## 🌟 项目简介

本项目基于 B 站 27 集实战教程 [《【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统》](https://www.bilibili.com/video/BV13hbP6zEUd)（UP 主：程序员青戈）从零完整复现，并进行了 **20+ 项企业级并发、安全与工程化深度重构**。

全项目所有前后端源码均附带**通俗易懂的中文学习级注释**，并随仓开源了 **逐章大白话知识点精讲、原版差异升级对照表、30 题面试宝典** 以及 **11 项直连真实 MySQL / ChromaDB 的 `pytest` 回归测试**，适合：
- 🎓 正在学习 FastAPI / Vue 3 / RAG / LangGraph Agent 的全栈与 AI 应用开发学习者；
- 💼 准备校招或初级全栈 / AI 应用工程岗面试，需要高含金量、经得起源码级追问的实战作品参考。

---

## 🔥 六大核心工程亮点（对比原版教程升级）

| 领域 | 核心设计实现 | 可复现验证（`backend/tests/`） |
|---|---|---|
| **🔒 预约并发防超卖与锁顺序** | 7 重前置校验 + 左闭右开半开区间 `[s1, e1)` 冲突判定 + 整间/设备交叉互斥矩阵；统一按 **`labs → equipments → reservations`** 升序加 `SELECT ... FOR UPDATE` 悲观锁，设备并发迁移内置快照漂移回滚重试，关闭/缩窄实验室时段自动拦截已有有效预约 | 5 线程 `Barrier` 并发抢约严格 **1 成功 / 4 拦截（0 超卖）** + 并发迁移 0 死锁/0 报错 |
| **⚡ N+1 查询治理与后台调度** | 设备列表、预约列表、首页近期动态全部使用 `joinedload` 预加载；过期未审核预约采用 `lifespan` 后台协程 + `asyncio.to_thread` + 单条 SQL 批量 `UPDATE`，停机优雅取消 | SQLAlchemy 事件监听器实测预约分页严格仅执行 **2 条 SQL**（1 COUNT + 1 JOIN） |
| **🛡️ LangGraph 闭包鉴权与并行隔离** | 7 大业务工具由 `build_tools(user_id)` 闭包工厂构建，**物理零暴露 `user_id`** 防 Prompt 注入越权；每个数据库工具独立短借/快还 `SessionLocal()`，彻底消灭 `ToolNode` 多线程并行共享 Session 竞态 | 6 线程并发调用同一工具集 **0 错误**，JSON Schema 全量审计 0 `user_id` |
| **🔐 AI 写操作服务端二次确认闸门** | 写工具降级为 `prepare_lab_reservation` / `prepare_cancel_reservation` 只生成绑定 `user_id` + **5 分钟 TTL + 一次性 Nonce** 的服务端草案；SSE 推送 `action_confirm` 卡片，仅用户亲自点击调鉴权接口 `/confirm` 原子消费后才真正写库 | 调工具 **0 写库**、跨用户确认 **403**、本人确认 **200**、重放同一 Nonce **404** |
| **⚡ SSE 流式过程可见 + 本地中文 RAG** | 后端 `astream_events(v2)` 实时推送 `status / tool_start / tool_end / action_confirm / token / done`（线程池非阻塞验权、不占 DB 长连接）；前端原生 `fetch + ReadableStream + TextDecoder(stream:true) + AbortController` 实现防断包打字机与一键停止生成；`ChromaDB(cosine)` + 本地 `bge-small-zh-v1.5` + MD5 增量同步 + `0.45` 阈值防闲聊噪声 | 实测完整 SSE 7 帧协议 + 4/4 中文规章 Top-1 召回 + 闲聊 0 噪声注入 |
| **🧱 全链路 Web 安全加固** | `JWT + users.token_version` 数据库原子自增即时吊销旧会话（退登/改密/重置/变权生效）；`bcrypt` UTF-8 72 字节中文校验防 500；`marked + DOMPurify` 防 Markdown XSS；公开图片上传实行**后缀 + MIME 严格配对 + 16 字节文件头魔数 + 流式 10MB 限大小**；`APP_ENV=prod` 启动密钥强检 | 5 线程并发登出精确 `+5` 无丢失更新；伪造 `.png` 字节流与 `.jpg`/`image/png` 错配均 `400` 拦截 |

---

## 🗺️ 系统整体架构与 Agent 确认时序

### 1. 全栈分层架构

```mermaid
flowchart LR
    User["浏览器 (Vue 3 + Element Plus)"] --> Router["路由守卫 (JWT + Admin RBAC)"]
    Router --> Net["Axios 双拦截器 / fetch SSE 解析器"]
    Net --> Proxy["Vite 代理 / Nginx (/api, /uploads)"]
    Proxy --> API["FastAPI 路由层 + 4层全局异常"]
    API --> Auth["JWT + token_version 实时鉴权"]
    Auth --> Biz["统一 Service 层 (单一业务真源)"]
    Auth --> Agent["LangGraph StateGraph (7 闭包短连接工具)"]
    Agent --> RAG[("ChromaDB + BGE-small-zh")]
    Agent --> Confirm["服务端一次性 Nonce 确认闸门"]
    Confirm --> Biz
    Biz --> MySQL[("MySQL 5.7 / 8.0 (InnoDB 行锁)")]
```

### 2. AI 预约两阶段服务端二次确认流程

```mermaid
sequenceDiagram
    participant U as 学生浏览器 (AIChat.vue)
    participant S as FastAPI SSE (/api/ai/chat/stream)
    participant G as LangGraph Agent (StateGraph)
    participant C as 确认闸门 (action_confirm_service)
    participant DB as MySQL (reservation_service)

    U->>S: POST /api/ai/chat/stream ("帮我约明天 9-10 点物理实验室")
    S->>G: astream_events(v2)
    G-->>S: tool_start / tool_end (get_today -> list_open_labs)
    G->>C: prepare_lab_reservation (只预检+生成 5 分钟一次性 Nonce，不写库!)
    C-->>G: { requires_confirmation: true, action_id, summary }
    S-->>U: SSE action_confirm 帧 + token 逐字回复
    Note over U: 页面渲染「🛡️ 待你确认」交互卡片（数据库此时 0 写入）
    U->>S: 用户点击「确认执行」-> POST /api/ai/actions/{action_id}/confirm
    S->>C: 重新校验 JWT + 归属人 + 原子消费 Nonce
    C->>DB: reservation_service.create_reservation (父行 FOR UPDATE 防超卖)
    DB-->>U: ✅ 返回真实预约编号（状态：待审核）
```

---

## 📸 功能预览

> 提示：将真实运行截图放入 [`docs/screenshots/`](docs/screenshots/) 目录即可在此处自动展示：
> - **AI 智能助手**：SSE 实时工具调用时间线 + 打字机安全 Markdown + 🛡️ 服务端二次确认卡片 + 一键「停止生成」
> - **首页聚合看板**：管理员/学生双视角实时统计卡片 + 近期预约动态 + 快捷入口
> - **预约与审核全闭环**：整间实验室/单台设备复用预约弹窗、我的预约取消、管理员全站筛选审核、60 秒后台过期自动释放

---

## 🚀 5 分钟本地极速启动

### 环境要求
- **Python 3.12+**（推荐搭配 `uv`）
- **Node.js 22+ / 24+**
- **MySQL 5.7 / 8.0**（已创建空库 `lab_agent`，字符集 `utf8mb4`）

### 1. 克隆项目并建库
```sql
CREATE DATABASE IF NOT EXISTS lab_agent CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 2. 配置并启动后端（FastAPI · 8000 端口）
```bash
cd backend
# 创建虚拟环境并安装依赖（推荐 uv，也可使用 pip）
python -m venv .venv
# Windows 激活：.\.venv\Scripts\activate   |   macOS/Linux：source .venv/bin/activate
pip install -r requirements.txt

# 复制环境变量模板并填入你的 MySQL 密码、JWT 密钥与任意 OpenAI 兼容大模型 API Key
cp .env.example .env

# （可选）一键写入演示账号与 3 间实验室 + 6 台设备
python init_admin.py
python init_demo_data.py

# 启动开发服务器（自动建表、线程池预热 RAG 向量库并拉起过期预约定时扫描）
uvicorn app.main:app --reload
```
- 交互式接口文档（Swagger UI）：`http://127.0.0.1:8000/docs`
- 数据库真实探活检查：`http://127.0.0.1:8000/api/health`

### 3. 启动前端（Vue 3 + Vite · 5173 端口）
```bash
cd frontend
npm install
npm run dev
```
- 浏览器访问：`http://localhost:5173/`
- 默认演示账号（由 `init_admin.py` 创建，仅供本地开发体验，**切勿用于生产环境**）：
  - 管理员：`admin` / `admin123`
  - 学生：`student` / `123456`

---

## 🧪 一键运行自动化回归测试

项目内置 **11 项全栈自动化回归测试**（覆盖并发防超卖、SQL 计数、设备并发迁移、实验室更新拦截、IDOR 403、审核状态机、过期扫描、`token_version` 并发吊销、魔数上传拦截、并行 Agent 工具隔离、服务端确认闸门防重放、RAG 中文召回与 SSE 帧协议）：

```bash
cd backend
pytest -v
```
实测结果：`11 passed`（0 warnings / 0 errors），前端生产构建 `cd frontend && npm run build` 零警告通过（入口主包 `6.56 kB`）。

---

## 📂 核心目录结构

```text
my-lab-agent/
├── backend/
│   ├── app/
│   │   ├── api/                 # 路由层：auth / user / files / lab / equipment / reservation / ai / dashboard
│   │   ├── schemas/             # Pydantic 入参校验与脱敏出参（含 UTF-8 72字节、日历/HH:MM、Literal 状态机）
│   │   ├── services/            # 业务逻辑单一真源：预约并发锁、RAG(kb_service)、LangGraph(agent_*)、确认闸门(action_confirm_service)
│   │   ├── models/              # SQLAlchemy 2.0 ORM 模型：User(含 token_version) / Lab / Equipment / Reservation
│   │   ├── dependencies/        # JWT + token_version 实时鉴权与 RBAC 管理员门禁
│   │   ├── common/              # 统一响应盒 Response/PageResponse 与 4 层全局异常处理
│   │   ├── utils/               # bcrypt 密码哈希与 PyJWT 工具
│   │   ├── config.py            # Pydantic Settings 配置 + APP_ENV=prod 启动安全闸门
│   │   └── main.py              # FastAPI 入口（lifespan 建表/补列/RAG预热/过期扫描 + 静态挂载）
│   ├── data/kb/                 # RAG 原始规章制度 Markdown（预约规则 / 安全规范 / 开放时间 / 设备使用）
│   ├── tests/                   # 11 项 pytest 自动化回归测试套件（安全 / 并发锁 / Agent & RAG & SSE）
│   ├── .env.example             # 环境变量脱敏模板
│   └── requirements.txt         # Python 精确依赖清单
├── frontend/
│   └── src/
│       ├── api/                 # 接口封装（含 fetch + ReadableStream SSE 解析器与确认接口）
│       ├── components/          # 通用复用预约弹窗 ReserveDialog.vue
│       ├── layouts/             # 后台主体框架 Layout.vue（角色菜单 + 服务端退登）
│       ├── router/              # 路由表 + 登录/管理员双层前置守卫 + 404 兜底
│       ├── utils/               # Axios 双拦截器(401防抖锁)、DOMPurify Markdown 安全渲染器、响应式用户状态
│       └── views/               # 完整 12 个业务页（含 AIChat 流式过程可见与确认卡片、Home 聚合看板、审核/管理页）
├── docs/screenshots/            # 项目演示截图目录
├── notes/                       # 随仓开源的学习与面试宝典（见下方导航）
└── LICENSE                      # MIT 开源协议
```

---

## 📚 配套开源学习与面试资料

| 资料文档 | 适合场景 |
|---|---|
| [`notes/逐章大白话知识点精讲.md`](notes/逐章大白话知识点精讲.md) | **日常学习首选**：第 01–26 章全套人话版教科书，讲清每个知识点是什么、为什么这么写、怎么避坑 |
| [`notes/逐章优化与原版课程差异对照表.md`](notes/逐章优化与原版课程差异对照表.md) | **简历亮点提炼**：逐章对照我们相比原版课程修复的 20+ 项 Bug、并发锁、安全加固与测试闭环 |
| [`notes/FastAPI-LangGraph-智能实验室预约系统-面试题库与深度解析.md`](notes/FastAPI-LangGraph-智能实验室预约系统-面试题库与深度解析.md) | **面试冲刺宝典**：30 道高频真题 + 30 秒口语话术 + 4 个排坑故事 + 白板手写演练 |
| [`notes/FastAPI-LangGraph-智能实验室预约系统-学习笔记.md`](notes/FastAPI-LangGraph-智能实验室预约系统-学习笔记.md) | **课程全景地图**：27 集完整大纲、数据库 ER 图与模块演进总览 |

---

## 🙏 致谢与来源

- **原版免费视频教程**：[B 站 · 【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统（UP 主：程序员青戈 · 共 27 集）](https://www.bilibili.com/video/BV13hbP6zEUd)
- **官方免费文字文档**：[ai.codenice.cn/free/ai-smart-lab-booking](https://ai.codenice.cn/free/ai-smart-lab-booking)
- **社区开源参考仓库**：[GitHub · glfs11/lab-agent](https://github.com/glfs11/lab-agent)

---

## 📄 开源协议

本项目采用 [MIT License](LICENSE) 开源协议，欢迎自由学习、二次开发与 Star 支持！如果这个项目和配套笔记帮到了你，点一颗 ⭐ **Star** 就是最大的鼓励！

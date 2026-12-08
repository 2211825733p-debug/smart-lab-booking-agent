# 智能实验室预约系统（FastAPI + LangGraph + Vue 3）· 项目总说明书

> **项目路径**：`D:\projects\my-lab-agent`  
> **原版课程视频**：[B 站 · 【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统（UP 主：程序员青戈 · 共 27 集）](https://www.bilibili.com/video/BV13hbP6zEUd)  
> **官方免费文档**：[ai.codenice.cn/free/ai-smart-lab-booking](https://ai.codenice.cn/free/ai-smart-lab-booking)  
> **社区参考源码**：[GitHub · glfs11/lab-agent](https://github.com/glfs11/lab-agent)  
> **相对原版升级日志**：见 [逐章优化与原版课程差异对照表.md](notes/逐章优化与原版课程差异对照表.md)（含全部 Bug 修复、并发锁、N+1 优化与安全加固记录）  
> **当前开发进度**：🏆 第 01 章 ～ 第 26 章（**全课程 27 集 100% 圆满完结！** 全栈业务闭环 + RAG 本地中文知识库 + LangGraph 7 工具 Agent + SSE 实时流式过程可见 + 首页聚合看板全部落地并验证通过）

---

## 一、快速启动指南（日常开发双开终端）

在 VS Code 中打开总目录 **`D:\projects\my-lab-agent`**，打开两个终端分别运行：

### 1. 启动后端（FastAPI · 8000 端口）
```powershell
cd D:\projects\my-lab-agent\backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload
```
- 后端根地址：http://127.0.0.1:8000/
- **Swagger 交互式接口文档**：http://127.0.0.1:8000/docs
- **一键运行自动化回归测试（9 项全栈测试）**：
  ```powershell
  cd D:\projects\my-lab-agent\backend
  .\.venv\Scripts\pytest.exe -v
  ```

### 2. 启动前端（Vue 3 + Vite · 5173 端口）
```powershell
cd D:\projects\my-lab-agent\frontend
npm run dev
```
- **前端访问地址**：http://localhost:5173/

### 3. 本地默认测试账号与数据库信息
| 类别 | 账号 / 地址 | 密码 | 说明 |
|---|---|---|---|
| 管理员网页账号 | `admin` | `admin123` | 拥有全部后台管理菜单与 `/admin-check` 权限 |
| 学生网页账号 | `student` | `123456` | 普通学生权限，自动隐藏管理员菜单，调管理接口返回 403 |
| MySQL 5.7 数据库 | `127.0.0.1:3306` / 库名 `lab_agent` | `123456` | `root` 用户，配置在 `backend/.env` |

---

## 二、系统整体运转流程

```mermaid
flowchart LR
    Browser["浏览器 (localhost:5173)"] --> Vue["Vue 3 页面 + 路由守卫"]
    Vue --> Axios["Axios 双拦截器 (自动带 JWT / 统一报错 / 401退登)"]
    Axios --> Proxy["Vite 代理 (/api -> 8000)"]
    Proxy --> Main["FastAPI main.py (CORS + 4层全局异常)"]
    Main --> Dep["dependencies/auth.py (JWT 验签 + 查库防禁用)"]
    Dep --> Service["services/ (核心业务规则)"]
    Service --> MySQL[("MySQL 5.7: lab_agent")]
```

---

## 三、全项目文件夹与文件逐一详解（一个不漏）

### 顶层目录总览
```text
D:\projects\my-lab-agent\
├── .vscode/          # 总工作区 VS Code 配置（同时照顾前端 Prettier 与后端 Python/Ruff）
├── backend/          # Python FastAPI 后端工程
├── frontend/         # Vue 3 + Element Plus 前端工程
├── notes/            # 你的专属学习笔记、定制教程与面试宝典
└── README.md         # 本项目总说明书（你正在看的这份文件）
```

| 顶层目录 / 文件 | 作用与大白话意思 |
|---|---|
| `.vscode/settings.json` | VS Code 工作区设置：告诉编辑器打开总目录时，后端自动用 `backend/.venv` 的 Python 和 Ruff 格式化，前端自动用 Prettier 保存格式化 |
| `notes/` | 存放整个项目的学习文档（见下方第 4 小节），方便在 VS Code 里边写代码边查阅 |
| `README.md` | 整个项目的总说明书与目录地图 |

---

### 1. 后端目录详解（`backend/`）

> **新手先懂 3 个常见“特殊目录/文件”**：
> - **`.venv/`**：项目专属 Python 3.12 虚拟环境（装着 FastAPI、SQLAlchemy 等依赖包），与电脑系统 Python 隔离，**不上传 Git，也不要手动修改里面的文件**。
> - **`__pycache__/`**：Python 运行时自动生成的字节码加速缓存文件夹，不用管它。
> - **`__init__.py`**：Python 的“包标记文件”，文件夹里放了它，其他代码才能写 `from app.xxx import yyy`。

#### 根目录文件
| 文件 | 作用与大白话意思 |
|---|---|
| `backend/.env` | **真实机密配置本**（MySQL 密码、JWT 密钥、后续大模型 API Key）。**绝不上传到 GitHub！** |
| `backend/.env.example` | `.env` 的脱敏示例模板，用来告诉协作者需要配置哪些键名 |
| `backend/.gitignore` | 告诉 Git 哪些文件不要提交（如 `.venv/`、`.env`、`__pycache__/`、`uploads/`） |
| `backend/requirements.txt` | 后端 Python 依赖清单（记录了 FastAPI、Uvicorn、SQLAlchemy、PyMySQL、bcrypt、PyJWT 等精确版本号） |
| `backend/init_admin.py` | 一键初始化辅助脚本：运行后自动建 `users` 表并写入 `admin / admin123` 与 `student / 123456` 两个 bcrypt 加密测试账号 |
| `backend/init_demo_data.py` | 一键初始化示例数据脚本：幂等写入 3 间默认实验室（计算机/化学/物理）与 6 台实验设备 |
| `backend/.vscode/settings.json` | 单独打开 `backend` 文件夹时的 VS Code Python 解释器与 Ruff 格式化配置 |

#### 核心源码目录（`backend/app/`）
| 文件夹 / 文件 | 角色定位 | 详细作用 |
|---|---|---|
| **`app/main.py`** | **后端总大门** | 创建 FastAPI 应用、`lifespan` 自动建表 + 线程池预热 RAG 向量库 + 拉起/优雅停止过期预约后台定时扫描、CORS 跨域、4 层全局异常处理、挂载 `/api` 与 `/uploads` |
| **`app/config.py`** | **配置读取器** | 用 `pydantic-settings` 自动把 `.env` 里的配置读成强类型的 `settings` 对象供全项目使用 |
| **`app/database.py`** | **数据库连接中心** | 创建 MySQL 引擎 `engine`、会话工厂 `SessionLocal`、依赖函数 `get_db()`（自动借还连接），以及所有表的公共基类 `Base`（自带 `id`、`create_time`、`update_time`） |
| **`app/api/`** | **路由层（前台接待）** | 只负责声明对外 URL、接收参数、注入依赖、调用 Service 并用 `Response.success` 返回 |
| └ `api/__init__.py` | 路由总汇总 | 统一给所有业务路由拼上 `/api` 前缀，并提供 `/api/health` 健康检查接口 |
| └ `api/auth.py` | 权限验证接口 | 提供 `POST /api/auth/login` 登录接口与 `POST /api/auth/register` 用户注册接口 |
| └ `api/user.py` | 用户信息与管理接口 | 个人中心（`GET/PUT /me`、`PUT /password`）+ 管理员用户管理（`/list`、增删改、`/{id}/reset-password`） |
| └ `api/files.py` | 文件管理接口 | 提供带登录保护的 `POST /api/files/upload`（白名单/流式控大小/UUID 重命名），配合 `/uploads` 静态访问 |
| └ `api/lab.py` | 实验室接口 | 查列表/详情（登录可用）+ 管理员增删改实验室 |
| └ `api/equipment.py` | 设备接口 | 查设备列表（登录可用，`joinedload` 预加载 `lab_name`）+ 管理员增删改设备 |
| └ `api/reservation.py` | 预约接口（第 18–19 章） | 提交预约（`POST`）、角色隔离分页查询（`GET /list`）、本人取消（`PUT /{id}/cancel`）与管理员审核（`PUT /{id}/audit`） |
| └ `api/ai.py` | AI 智能体接口（第 20–25 章 + 审计加固） | 同步 `/chat`、SSE 流式 `/chat/stream`（线程池非阻塞验权 + 工具独立短连接）、以及服务端二次确认接口 `/actions/{id}/confirm` 与 `/reject` |
| └ `api/dashboard.py` | 首页统计接口（第 26 章） | 提供 `GET /api/dashboard/stats` 一次性聚合实验室/设备/预约统计与近期动态 |
| **`app/schemas/`** | **数据契约层（安检+滤网）** | 基于 Pydantic 定义请求入参校验规则和响应脱敏结构，同时自动生成 Swagger `/docs` 文档 |
| └ `schemas/auth.py` | 认证数据结构 | `LoginRequest`（含 UTF-8 72 字节密码自定义校验器）与 `LoginResponse(token, user)` |
| └ `schemas/user.py` | 用户数据结构 | `UserResponse`（脱敏去密码）、`UserProfileUpdateRequest`（资料白名单）、`PasswordUpdateRequest`（72 字节校验） |
| └ `schemas/files.py` | 文件上传结构 | `FileUploadResponse`（原名、磁盘唯一名、字节大小、可访问 URL） |
| └ `schemas/lab.py` & `equipment.py` | 实验室与设备结构 | 实验室/设备增删改查请求与带 `lab_name` 响应体 |
| └ `schemas/reservation.py` | 预约数据结构（第 18–19 章） | `ReservationCreateRequest`（真实日历与 `HH:MM` 校验）、`ReservationAuditRequest`（`Literal[1, 2]`）与 `ReservationResponse` |
| └ `schemas/ai.py` | AI 对话数据结构（第 20 & 23 章） | `ChatMessage`（`Literal["user", "assistant"]` 防 `system` 角色注入）、`ChatRequest` 与含 `used_tools` 的 `ChatResponse` |
| └ `schemas/dashboard.py` | 首页看板数据结构（第 26 章） | `DashboardStatsResponse`（含实验室/设备/预约聚合指标、AI 状态与最近 5 条预约动态） |
| **`app/services/`** | **业务逻辑层（后厨主厨）** | 沉淀所有核心业务规则；后续 HTTP 接口和 AI Agent 工具共用这一层（单一业务真源） |
| └ `services/auth_service.py` | 认证业务 | 执行登录校验、注册查重、bcrypt 加密与签发 JWT Token |
| └ `services/user_service.py` | 用户业务 | 个人资料更新、改密，以及管理员分页搜索、用户增删改、防自锁校验与一键重置密码 |
| └ `services/lab_service.py` | 实验室业务 | 实验室分页搜索、状态筛选、名称查重（更新排除自身）与外键删除保护 |
| └ `services/equipment_service.py` | 设备业务 | 设备分页筛选、`joinedload(Equipment.lab)` 消灭 N+1 查询与同实验室重名校验 |
| └ `services/reservation_service.py` | 预约核心业务（第 18–19 章🔥） | 7 重校验 + `labs` 父行悲观锁 + 半开区间交叉冲突 + 三表 `joinedload` 查询 + IDOR 防越权取消 + 审核状态机 + `asyncio.to_thread` 过期定时扫描 |
| └ `services/ai_service.py` | AI 对话 + Tool Calling（第 20/22/23 章🔧） | OpenAI 兼容客户端、20 条滑动窗口、RAG 自动检索注入、以及 `list_open_labs` / `list_lab_equipments` 多轮查库循环（含防死循环与脏参数容错） |
| └ `services/kb_service.py` | RAG 向量知识库（第 22 章📚） | 基于 `ChromaDB`（cosine 空间）+ 本地 `BAAI/bge-small-zh-v1.5`（D 盘 `D:\cache\hf` 离线优先），支持 MD5 增量同步、阈值防噪声与 `lifespan` 预热 |
| └ `services/agent_tools.py` | Agent 闭包工具工厂（审计加固🛡️） | 仅捕获标量 `user_id`（零暴露参数 + 每工具独立短 `SessionLocal()` 防并行竞态），写工具改为生成服务端待确认草案 |
| └ `services/action_confirm_service.py` | 服务端二次确认闸门（审计加固🔐） | 绑定 `user_id`、5 分钟 TTL 与一次性 Nonce 原子消费，彻底堵死大模型 Prompt 注入绕过确认直接写库 |
| └ `services/agent_service.py` | LangGraph 状态图与 SSE 流（第 24–25 章⚡） | `StateGraph(MessagesState)` + `ToolNode` + `astream_events(v2)` 推送 `action_confirm` 交互确认卡片事件 + `recursion_limit` |
| └ `services/dashboard_service.py` | 首页聚合统计业务（第 26 章🏁） | SQL `GROUP BY` 聚合预约各状态数 + 三表 `joinedload` 近期动态 + 管理员/学生双口径隔离 |
| **`app/models/`** | **ORM 模型层（建表图纸）** | 用 Python 类映射 MySQL 表结构，启动时自动建表，查库不用手拼 SQL |
| └ `models/user.py` | 用户表模型 | 映射 MySQL `users` 表（账号唯一约束、bcrypt 密码哈希、角色、状态等） |
| └ `models/lab.py` | 实验室表模型 | 映射 MySQL `labs` 表（名称唯一、位置、容量、开放起止时间、状态） |
| └ `models/equipment.py` | 设备表模型 | 映射 MySQL `equipments` 表（外键关联 `labs.id` + `relationship` 关联） |
| └ `models/reservation.py` | 预约表模型（第 18 章） | 映射 MySQL `reservations` 表（`user_id`/`lab_id`/可空 `equipment_id`/时段/状态 0-3） |
| **`backend/tests/`** | **自动化回归测试套件（`pytest`）** | 覆盖安全鉴权（`token_version` 吊销/图片上传/`prod` 启动强检）、5 线程并发防超卖、2 条 SQL 断言、并行工具隔离、服务端二次确认防重放、RAG 与 SSE 全链路 |
| **`backend/data/kb/`** | **RAG 原始知识库（第 22 章）** | 存放 4 份规章制度 Markdown（`预约规则.md`、`安全规范.md`、`开放时间.md`、`设备使用.md`），改动后重启自动增量向量化 |
| **`backend/data/chroma/`** | **ChromaDB 向量持久化目录** | 本地自动生成的向量索引库（不提交 Git，位于 D 盘项目内） |
| **`app/dependencies/`** | **依赖注入层（安检门）** | 放在接口参数 `Depends(...)` 里，进入接口前自动拦截未登录或无权限请求 |
| └ `dependencies/auth.py` | JWT 与角色门禁 | `get_current_user`（验 Token + 查库防删号/禁用，拦 401）与 `get_current_admin`（依赖前者再验管理员，拦 403） |
| **`app/common/`** | **公共基础设施层** | 全站通用的响应包装与异常兜底机制 |
| └ `common/response.py` | 统一响应盒 | `Response.success / error`（统一 `{code, message, data}`）与分页结构 `PageResponse(list, total)` |
| └ `common/exceptions.py` | 全局异常兜底网 | 定义 `BusinessException` 以及 4 层全局异常处理器（业务 / HTTP 401·403·404·405 / 参数 422 / 未知 500 隐堆栈） |
| **`app/utils/`** | **纯工具函数层** | 不含具体业务逻辑的独立工具，换个项目也能直接复用 |
| └ `utils/password.py` | 密码工具 | `bcrypt` 单向加盐哈希 `hash_password` 与带脏数据兜底的 `verify_password` |
| └ `utils/jwt.py` | JWT 工具 | `PyJWT` 签发带 UTC 过期时间的 `create_access_token` 与验签解析 `decode_access_token` |

---

### 2. 前端目录详解（`frontend/`）

> **新手先懂 2 个自动生成的文件夹**：
> - **`node_modules/`**：`npm install` 下载的所有第三方前端包（Vue、Element Plus、Axios 等），体积较大，**绝不手动修改、不上传 Git**。
> - **`dist/`**：执行 `npm run build` 后打包生成的线上静态文件（HTML/CSS/JS），用于将来部署到 Nginx 服务器。

#### 根目录文件
| 文件 | 作用与大白话意思 |
|---|---|
| `frontend/package.json` | 前端项目“身份证 + 依赖清单 + 命令脚本”（记录了 `dev`/`build`/`format` 命令和已安装的包） |
| `frontend/package-lock.json` | 依赖版本锁文件（自动生成，确保在别人电脑 `npm install` 装出完全一样的版本，别手改） |
| `frontend/vite.config.js` | Vite 配置文件：配 Vue 编译、Vue DevTools 调试栏、`@` 路径别名、以及 `/api` 和 `/uploads` 的开发环境代理转发 |
| `frontend/.env.development` | 前端开发环境配置文件（如 `VITE_API_BASE_URL`，走 Vite 代理时留空） |
| `frontend/index.html` | 整个单页应用（SPA）唯一的一张 HTML 外壳，里面有 `<div id="app"></div>` 供 Vue 挂载 |
| `frontend/jsconfig.json` | 告诉 VS Code 识别 `@/*` 路径别名，让写 `import ... from '@/...'` 时能按 `Ctrl` 跳转和自动补全 |
| `frontend/.prettierrc.json` | Prettier 代码格式化规则（无分号、单引号、2 空格缩进、每行最多 100 字符） |
| `frontend/.gitignore` | 告诉 Git 忽略 `node_modules/`、`dist/` 等生成目录 |
| `frontend/.vscode/` | 单独打开 `frontend` 时的插件推荐（`extensions.json`）与保存自动格式化配置（`settings.json`） |
| `frontend/public/favicon.ico` | 浏览器标签页左上角显示的小图标 |
| `frontend/README.md` | `create-vue` 脚手架自带的默认英文说明 |

#### 核心源码目录（`frontend/src/`）
| 文件夹 / 文件 | 角色定位 | 详细作用 |
|---|---|---|
| **`src/main.js`** | **前端总开关** | 创建 Vue 应用、装路由、装 Element Plus（中文包 + 全局图标）、引 `global.css`、挂载到 `#app` |
| **`src/App.vue`** | **最外层根组件** | 仅放置 `<router-view />`，作为一级路由（登录页 / 后台框架）的渲染出口 |
| **`src/router/index.js`** | **路由导航 + 门口保安** | 定义网址 `path` 到 `.vue` 页面的映射（嵌套路由 `children`），并用 `router.beforeEach` 拦截未登录访问 |
| **`src/layouts/Layout.vue`** | **后台公共壳子** | 顶部导航栏（Logo、系统名、当前登录人姓名/角色标签、下拉菜单）+ 左侧按角色显隐的侧边栏 + 右侧 `<router-view />` |
| **`src/api/`** | **后端接口清单目录** | 按业务模块集中封装所有对后端的 HTTP 调用 |
| └ `api/auth.js` | 认证与当前用户接口 | 封装 `loginApi`、`registerApi`、`getMeApi`、`adminCheckApi` |
| └ `api/user.js` | 用户中心与管理接口 | 封装个人资料/改密以及管理员分页、增删改、重置密码全部接口 |
| └ `api/file.js` | 文件上传接口 | 封装 `uploadFileApi(file)`（`FormData` 上传） |
| └ `api/lab.js` & `equipment.js` | 实验室与设备接口 | 封装实验室/设备分页查询、详情查询及管理员增删改接口 |
| └ `api/reservation.js` | 预约接口（第 18–19 章） | 封装提交预约、分页查询、取消预约、管理员审核 4 个完整接口 |
| └ `api/ai.js` | AI 对话与 SSE 流接口（第 21 & 25 章） | 封装同步 `aiChatApi` 与基于 `fetch + ReadableStream + AbortController` 的 SSE 流式解析器 `aiChatStreamApi` |
| └ `api/dashboard.js` | 首页统计接口（第 26 章） | 封装 `getDashboardStatsApi()` 一次拉取首页统计卡片与近期动态 |
| **`src/utils/`** | **前端通用工具目录** | 封装网络请求、本地缓存与响应式状态 |
| └ `utils/request.js` | **Axios 贴身秘书** | 请求拦截器自动加 `Authorization: Bearer <token>`；响应拦截器统一拆包、业务错自动弹窗、401 防抖踢回登录页、403 只提示不退登 |
| └ `utils/auth.js` | `localStorage` 工具 | 读写/清理本地 Token 与用户信息（带 `JSON.parse` 异常兜底） |
| └ `utils/user.js` | 全局响应式用户状态 | 导出 `useUser()`，让顶部栏、首页等所有页面共享同一份响应式 `userInfo` |
| └ `utils/markdown.js` | Markdown 安全渲染器（第 21 章） | 串联 `marked` 与 `DOMPurify.sanitize()`，支持 GFM 表格/代码块并彻底防御 XSS |
| **`src/assets/`** | **静态样式与图片素材** | 会被 Vite 打包处理的 CSS 与图片 |
| └ `assets/css/global.css` | 全局样式重置 | 统一 `border-box`、清默认边距、设微软雅黑与浅灰后台底色 |
| └ `assets/imgs/logo.png` | 系统 Logo | 顶部导航栏左上角图标 |
| **`src/components/`** | **可复用小组件目录** | 跨页面复用的通用组件目录 |
| └ `components/ReserveDialog.vue` | 通用预约弹窗（第 18 章） | `defineExpose({ open })` + `defineEmits(['success'])`，同时支撑整间实验室与单台设备预约 |
| **`src/views/`** | **各独立页面视图** | 每个文件对应一个具体网页 |
| └ `views/Login.vue` | 登录页（✅已联调） | 表单校验、回车提交、按钮加载态、「忘记密码？」提示、调用真实登录接口 |
| └ `views/Register.vue` | 注册页（✅已联调） | 账号、密码（含 UTF-8 72 字节校验）、确认密码一致性校验、接入真实注册接口 |
| └ `views/Home.vue` | 系统首页看板（✅第 26 章完全体！） | 角色欢迎横幅、4 张实时可点击统计卡片、快捷入口、系统核心架构简介与最近 5 条预约动态 |
| └ `views/Lab.vue` | 实验室管理（✅已联调） | 管理员分页/搜索/状态筛选、封面上传、开放时段配置与增删改 |
| └ `views/Equipment.vue` | 设备列表管理（✅已联调） | 管理员按实验室筛选、图片上传与设备增删改 |
| └ `views/LabList.vue` & `LabEquipment.vue` | 学生端浏览与预约（✅第 18 章已联调） | 学生浏览开放中实验室/设备列表，并通过 `ReserveDialog` 一键提交整间或单台设备预约 |
| └ `views/MyReservation.vue` | 我的预约（✅第 19 章已联调） | 展示当前用户本人的预约记录、按状态筛选、待审核预约二次确认取消 |
| └ `views/AuditReservation.vue` | 预约审核管理（✅第 19 章已联调） | 管理员专属：查看全站预约、按实验室与状态筛选、对「待审核」记录执行通过/拒绝 |
| └ `views/User.vue` | 用户管理（✅已联调） | 管理员分页/模糊搜索、新增/编辑复用弹窗、启禁用、删除与一键重置密码为 `123456` |
| └ `views/AIChat.vue` | AI 智能助手（✅第 25 章完全体！） | LangGraph 智能预约 Agent + 实时过程可见折叠面板 + 打字机流式 Markdown 安全渲染 + 「停止生成」按钮 |
| └ `views/Profile.vue` | 个人中心（✅已联调） | 头像上传预览、修改姓名/邮箱/手机号、保存后实时同步顶部栏 |
| └ `views/Password.vue` | 修改密码（✅已联调） | 原密码/新密码/确认密码校验，修改成功后自动退登回登录页 |

---

### 3. 学习资料目录详解（`notes/`）

| 文件 | 什么时候看它 |
|---|---|
| `notes/逐章大白话知识点精讲.md` | **日常复习首选**：每学完一章自动同步追加，用人话讲清每章核心概念与避坑点 |
| `notes/逐章优化与原版课程差异对照表.md` | **简历亮点 & 工程升级清单**：逐章记录我们相对原版教程修复的 Bug、安全加固、并发锁与性能优化 |
| `notes/FastAPI-LangGraph-智能实验室预约系统-面试题库与深度解析.md` | **面试冲刺宝典（V3.0）**：30 道高频真题 + 30 秒口语话术 + 排坑故事 + 白板实战 |
| `notes/FastAPI-LangGraph-智能实验室预约系统-学习笔记.md` | **全课程总览地图**：27 集完整目录、系统架构图、数据库 ER 图与原版代码解析 |
| `notes/01-搭建项目环境创建前端Vue工程-定制版.md` | **第 01 章操作手册**：针对本机环境与 D 盘规则定制的前端环境搭建指南 |

---

## 四、常见问题 10 秒速查

| 遇到现象 | 最可能原因与解法 |
|---|---|
| 前端点登录提示「无法连接后端服务」 | 后端 `uvicorn` 没启动，或端口不是 `8000`；去后端终端启动 `uvicorn` |
| 修改了 `vite.config.js` 代理不生效 | 在前端终端按 `Ctrl + C` 停掉后重新跑 `npm run dev` |
| Swagger `/docs` 看不到刚写的新接口 | 按 `F5` 刷新浏览器；如果之前贴过 Token，刷新后要重新点右上角 `Authorize` |
| 浏览器访问 `/manager/home` 被瞬间踢回 `/login` | 正常现象！说明第 08 章的路由守卫（门口保安）生效了，登录拿到 Token 即可进入 |
| 后端报错 `ModuleNotFoundError: No module named 'app'` | 启动 `uvicorn` 时终端目录不对，必须先 `cd D:\projects\my-lab-agent\backend` 再运行 |

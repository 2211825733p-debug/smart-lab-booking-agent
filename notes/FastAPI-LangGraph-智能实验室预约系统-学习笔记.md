# 【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统 · 学习笔记

> **视频来源**：[B 站 · 【AI项目实战】FastAPI + LangGraph 从零开发智能实验室预约系统（BV13hbP6zEUd）](https://www.bilibili.com/video/BV13hbP6zEUd)  
> **UP 主**：程序员青戈（发布时间：2026-09-07，共 27 集，总时长约 26 小时）  
> **官方免费文档**：[ai.codenice.cn/free/ai-smart-lab-booking](https://ai.codenice.cn/free/ai-smart-lab-booking)（注：UP 主说明视频与文档免费，官方成品代码闭源）  
> **社区开源参考源码**：[`glfs11/lab-agent`](https://github.com/glfs11/lab-agent)（1:1 完整复现 27 集课程代码，本笔记核心代码解析基于该仓库）

---

## 一、课程完整大纲（27 集 · 5 大阶段）

### 阶段 1：工程骨架与认证鉴权体系（P1–P10）
打通 Vue 3 + FastAPI 前后端分离开发范式、统一接口规范与 JWT 鉴权闭环。

| 集数 | 标题 | 时长 | 核心知识点 |
|---|---|---:|---|
| P1 | 00. 智能实验室预约系统介绍 | 11:05 | 业务场景、成品演示、技术选型 |
| P2 | 01. 搭建项目环境创建前端Vue工程 | 36:31 | Vite + Vue 3 + Element Plus 初始化 |
| P3 | 02. 搭建前端Vue主体框架 | 32:23 | 顶部栏 + 侧边栏 `Layout.vue`、Vue Router |
| P4 | 03. 开发前端登录页面 | 31:15 | 登录表单校验、路由配置 |
| P5 | 04. 搭建后端FastAPI工程 | 19:02 | FastAPI + SQLAlchemy 2.0 + Pydantic Settings |
| P6 | 05. 开发后端登录api接口 | 57:22 | `User` ORM 模型、bcrypt 密码哈希、登录校验 |
| P7 | 06. 开发后端 JWT 用户认证 | 59:04 | PyJWT 签发/解析、`OAuth2PasswordBearer`、`get_current_user` |
| P8 | 07. 后端封装统一响应格式+全局异常处理 | 41:01 | `Response` 统一包装、4 类全局异常处理器 |
| P9 | 08. Vue封装axios并实现前后端接口联调 | 01:04:02 | 请求/响应拦截器、401 登出、CORS 跨域、路由守卫 |
| P10 | 09. 开发用户注册功能 | 46:02 | 账号查重、默认 `student` 角色、Service 层下沉 |

### 阶段 2：基础模块与权限管理（P11–P15）
掌握文件上传、个人资料更新、RBAC 管理员鉴权与标准分页 CRUD。

| 集数 | 标题 | 时长 | 核心知识点 |
|---|---|---:|---|
| P11 | 10. 开发后端文件上传API接口 | 27:51 | 后缀白名单、大小限制（100MB）、UUID 重命名、`/uploads` 静态挂载 |
| P12 | 11. 开发用户修改个人信息功能 | 01:17:09 | `GET/PUT /api/user/me`、部分字段更新、头像上传预览 |
| P13 | 12. 开发用户修改密码功能 | 37:13 | 原密码校验、新旧密码去重、改密后强制重新登录 |
| P14 | 13. 开发用户列表展示功能 | 53:18 | `PageResponse` 分页、关键词模糊查询、`get_current_admin` 鉴权 |
| P15 | 14. 开发用户增删改功能 | 01:01:22 | 管理员 CRUD、账号禁用状态控制 |

### 阶段 3：实验室、设备与预约核心业务（P16–P20）
完成多表关联建模、预加载防 N+1、预约冲突检测算法与审核状态机。

| 集数 | 标题 | 时长 | 核心知识点 |
|---|---|---:|---|
| P16 | 15. 开发实验室管理功能 | 01:14:34 | 实验室 CRUD、名称唯一性校验、开放时段与状态、菜单按角色显隐 |
| P17 | 16. 开发实验室设备管理功能 | 52:42 | 外键关联 `labs.id`、`joinedload` 预加载防 N+1 查询 |
| P18 | 17. 开发学生端实验室列表和设备列表 | 01:02:05 | 学生只读视图、按实验室查看设备 |
| P19 | 18. 开发实验室预约功能 | 01:39:06 | 通用预约弹窗、时间合法性校验、**区间重叠冲突检测算法** |
| P20 | 19. 开发我的预约和预约审核 | 01:05:46 | 数据隔离（学生看自己/管理员看全部）、取消预约、管理员审核状态机 |

### 阶段 4：AI 智能体从 0 到 1 演进（P21–P26，全课程核心！）
完整经历 **普通 LLM 对话 → RAG 知识库 → 手写 Tool Calling → LangGraph Agent → SSE 流式与过程可见** 的工程演进。

| 集数 | 标题 | 时长 | 核心知识点 |
|---|---|---:|---|
| P21 | 20. 开发实验室AI助手对话（后端） | 01:07:27 | OpenAI 兼容接口调用、System Prompt 边界约束、多轮历史消息 |
| P22 | 21. 开发实验室AI助手对话（前端+联调） | 52:51 | 聊天界面、`marked` Markdown 渲染 + `DOMPurify` 防 XSS |
| P23 | 22. 用RAG给实验室助手接入知识库 | 01:08:36 | ChromaDB 持久化向量库、`bge-small-zh-v1.5` 中文向量、相似度过滤 |
| P24 | 23. 用Tool Calling让助手查询实验室数据 | 01:23:14 | OpenAI 原生 `tools` Schema 定义与手写循环调用真实数据库 |
| P25 | 24. 用 LangGraph 做智能预约 Agent | 01:56:34 | `StateGraph(MessagesState)`、`ToolNode`、`tools_condition`、二次确认写库 |
| P26 | 25. 用SSE做流式输出和过程可见 | 01:47:36 | `StreamingResponse` + `astream_events(v2)` + 前端 `fetch/ReadableStream` 解析 |

### 阶段 5：收尾整合（P27）
| 集数 | 标题 | 时长 | 核心知识点 |
|---|---|---:|---|
| P27 | 26. 完善系统首页与课程收尾 | 37:29 | 首页概览、全链路串联与总结 |

> **同合集《AI项目实战》后续进阶路线**（供学完本课程后衔接）：
> 1. 校园课程智能助手（AI Agent + RAG + **FastMCP** + JWT 转发，9 集）
> 2. 电商数据分析系统（LangGraph + MCP + RAG + **多 Agent 协作**，2 集）
> 3. 岗位分析 AI 助手（**LangGraph 专题**：条件分支、人工确认、SQLite 持久化，8 集）
> 4. **MCP 入门实战**（手写 MCP Tool / Client + 高德地图 MCP，6 集）
> 5. 智能供应链协同平台（企业级多 Agent 项目，1 集）

---

## 二、系统整体架构设计

### 1. 技术栈总览

| 层次 | 选型 | 职责 |
|---|---|---|
| **前端** | Vue 3 + Vite + Vue Router + Element Plus + Axios | SPA 管理台与学生端、拦截器鉴权、SSE 聊天页 |
| **前端 AI 渲染** | `marked` + `DOMPurify` + 原生 `fetch` (`ReadableStream`) | 流式帧解析、过程步骤展示、Markdown 安全渲染 |
| **后端框架** | FastAPI + Uvicorn + Pydantic v2 / `pydantic-settings` | 异步接口、参数校验、依赖注入、OpenAPI 文档 |
| **持久化** | MySQL 8 (`utf8mb4`) + SQLAlchemy 2.0 + PyMySQL | 关系型业务数据建模与查询 |
| **安全认证** | PyJWT (HS256) + bcrypt | 密码单向哈希、无状态 Token 鉴权、RBAC 权限控制 |
| **AI 编排** | LangGraph (`StateGraph` / `ToolNode`) + `langchain-openai` + `langchain-core` | ReAct 有状态 Agent 循环、工具绑定、事件流输出 |
| **RAG 检索** | ChromaDB (`PersistentClient`) + `sentence-transformers` (`BAAI/bge-small-zh-v1.5`) | 实验室规则 Markdown 文档向量化与语义检索 |

### 2. 系统架构图

```mermaid
flowchart TB
    subgraph Frontend["前端 Vue 3 + Element Plus (localhost:5173)"]
        UI["业务页面 (实验室/设备/预约/审核)"]
        ChatUI["AIChat.vue (SSE 过程区 + Markdown/DOMPurify)"]
        Axios["Axios 拦截器 (JWT 注入 + 401 处理)"]
        FetchSSE["fetch + ReadableStream (TCP 分片缓冲解析)"]
        UI --> Axios
        ChatUI --> FetchSSE
    end

    subgraph Backend["后端 FastAPI 分层架构 (127.0.0.1:8000)"]
        API["API 路由层 (/api/auth, user, lab, equipment, reservation, ai, files)"]
        Dep["依赖注入层 (get_db, get_current_user, get_current_admin)"]
        Exc["公共层 (Response 统一包装 + 4 层全局异常拦截)"]
        Svc["Service 业务层 (auth / lab / equipment / reservation)"]

        subgraph AgentLayer["AI Agent 编排层"]
            Graph["LangGraph StateGraph (agent ⇄ tools)"]
            Tools["agent_tools (@tool 闭包绑定 db & current_user)"]
            KB["kb_service (ChromaDB + bge-small-zh-v1.5)"]
        end

        API --> Dep
        API --> Svc
        API --> Graph
        Graph --> Tools
        Tools --> Svc
        Tools --> KB
    end

    subgraph Storage["数据与外部服务"]
        MySQL[("MySQL 8 (users / labs / equipments / reservations)")]
        Chroma[("ChromaDB 本地持久化 (backend/data/chroma)")]
        LLM["兼容 OpenAI 协议大模型 (如 DeepSeek)"]
    end

    Axios -->|HTTP JSON| API
    FetchSSE -->|POST text/event-stream| API
    Svc --> MySQL
    KB --> Chroma
    Graph -->|ChatOpenAI streaming| LLM
```

### 3. 后端分层规范

项目采用清晰的企业级分层，职责解耦明确：

- **`api/`（路由层）**：只做路由声明、接收 Pydantic 入参、注入 `db` / `current_user`、调用 Service 并用 `Response.success(...)` 返回，**不写复杂业务逻辑**。
- **`schemas/`（数据契约层）**：Pydantic 请求体校验与响应 DTO，隔离 ORM 模型与外部接口结构。
- **`services/`（业务逻辑层）**：核心业务规则、事务提交、冲突检测、Agent 与 RAG 编排。**同一份 Service（如 `lab_service`、`reservation_service`）既被 HTTP 接口调用，也被 Agent Tool 复用**，保证业务规则单一真源（Single Source of Truth）。
- **`models/`（ORM 层）**：继承统一 `Base`（自带 `id`、`create_time`、`update_time`）。
- **`dependencies/`（依赖注入层）**：`get_current_user` 校验 Token 与账号启用状态；`get_current_admin` 组合依赖做管理员鉴权。
- **`common/`（基础设施层）**：`Response` / `PageResponse`、`BusinessException` 与全局异常处理器。

### 4. 数据库核心 ER 模型

```mermaid
erDiagram
    USERS ||--o{ RESERVATIONS : "发起预约 (user_id)"
    LABS ||--o{ EQUIPMENTS : "包含设备 (lab_id)"
    LABS ||--o{ RESERVATIONS : "被预约 (lab_id)"
    EQUIPMENTS ||--o{ RESERVATIONS : "可选预约具体设备 (equipment_id)"

    USERS {
        int id PK
        varchar username "账号"
        varchar password "bcrypt 哈希"
        varchar name "姓名"
        varchar role "student | admin"
        int status "0禁用 | 1正常"
    }
    LABS {
        int id PK
        varchar name "实验室名称"
        varchar location "位置"
        int capacity "容纳人数"
        varchar open_time "如 08:00"
        varchar close_time "如 22:00"
        int status "0关闭 | 1开放"
    }
    EQUIPMENTS {
        int id PK
        int lab_id FK
        varchar name "设备名称"
        varchar spec "型号规格"
        int quantity "数量"
        int status "0维修 | 1正常"
    }
    RESERVATIONS {
        int id PK
        int user_id FK
        int lab_id FK
        int equipment_id FK "NULL表示整间实验室"
        varchar date "YYYY-MM-DD"
        varchar start_time "HH:MM"
        varchar end_time "HH:MM"
        int status "0待审核 1通过 2拒绝 3取消"
    }
```

---

## 三、全栈核心业务代码解析（P1–P20）

### 1. 统一响应与四层全局异常拦截（`common/response.py`, `common/exceptions.py`）
后端通过 `app.add_exception_handler` 注册 4 级异常兜底，确保任何错误都能以 `{code, message, data}` 稳定返回给前端 Axios 拦截器：
1. `BusinessException`：自定义业务异常（如“该时段已预约”），返回 HTTP 200 + 业务 `code`（默认 500 / 403）。
2. `HTTPException`：如 JWT 失效抛出 401，透传 HTTP 状态码，触发前端自动 `logout()` 并跳转 `/login`。
3. `RequestValidationError`：Pydantic 参数校验失败，统一封装为 422。
4. `Exception`：兜底未知异常，对外隐藏堆栈仅返回 `"服务器内部错误"`。

### 2. 预约核心校验与区间重叠冲突检测（`services/reservation_service.py`）
创建预约（`create_reservation`）包含 **7 重前置校验 + 区间冲突算法**，且被 HTTP 接口和 Agent Tool 共同复用：

1. **时间有效性**：日期 ≥ 今天；结束时间 ≥ 开始时间；若为今天则开始时间 ≥ 当前时刻。
2. **资源状态**：实验室存在且 `status == 1`（开放）；预约时段落在 `[open_time, close_time]` 范围内；若传 `equipment_id`，校验设备存在且非维修状态（`status == 1`）。
3. **区间重叠冲突检测（核心算法）**：
   两个左闭右开时间段 $[s_1, e_1)$ 与 $[s_2, e_2)$ 存在交集的充要条件为：
   $$s_1 < e_2 \quad \land \quad e_1 > s_2$$
   对应 SQLAlchemy 查询：
   ```python
   query = db.query(Reservation).filter(
       Reservation.lab_id == data.lab_id,
       Reservation.date == data.date,
       Reservation.status.in_([0, 1]),         # 仅待审核(0)与已通过(1)占位
       Reservation.start_time < data.end_time, # 已有开始 < 目标结束
       Reservation.end_time > data.start_time, # 已有结束 > 目标开始
   )
   if data.equipment_id:
       query = query.filter(Reservation.equipment_id == data.equipment_id)
   else:
       query = query.filter(Reservation.equipment_id.is_(None))
   ```
   - 边界处理自然合理：如 `09:00-10:00` 与 `10:00-11:00` 端点相接，不满足 `10:00 > 10:00`，**不冲突**。
4. **过期自动取消**：`expire_pending_reservations()` 每 60 秒扫描一次，将超过结束时间仍处于 `status == 0`（待审核）的预约自动置为 `3`（已取消）。

---

## 四、AI Agent 核心架构演进与代码精讲（P21–P26）

本课程最有价值的部分在于 **把 AI 能力拆成 4 个渐进版本**，让开发者真正理解为什么需要 LangGraph 和 SSE：

| 演进阶段 | 对应集数 | 实现方式 | 局限 / 解决的问题 |
|---|---|---|---|
| **V1 基础对话** | P21–P22 | 直接调 LLM + System Prompt | 模型不知道实验室规则，也不知道实时数据库数据 |
| **V2 固定前置 RAG** | P23 | 每次提问强制检索 ChromaDB 拼入 System Prompt | 简单问答也会触发向量检索；仍查不到动态数据库表 |
| **V3 手写 Tool Calling** | P24 (`ai_service.py`) | OpenAI 原生 `tools` JSON + `for _ in range(3)` 手写循环 | 状态管理、多工具扩展、流式事件观测、循环保护越来越难维护 |
| **V4 LangGraph + SSE** | P25–P26 (`agent_service.py`) | `StateGraph` + `ToolNode` + **Agentic RAG** + `astream_events(v2)` | RAG 变成工具按需调用；支持写操作落库与二次确认；前端实时看到思考与调工具过程 |

### 1. RAG 知识库检索（`services/kb_service.py`）
- **文档入库**：读取 `backend/data/kb/*.md`（`安全规范.md`、`开放时间.md`、`设备使用.md`、`预约规则.md`），以 `ChromaDB` 本地持久化（`data/chroma`），中文向量模型采用 `BAAI/bge-small-zh-v1.5`。
- **懒加载与预热**：模块级单例 `_embedding_fn` 与 `_collection` 避免重复加载模型；提供 `warmup()` 在服务启动时通过 `asyncio.to_thread(kb_service.warmup)` 预热，避免首个用户请求等待 ~15 秒超时。
- **相似度阈值过滤**：将 Chroma 返回的距离 `dist` 转为 `(0, 1]` 相似度分数：
  ```python
  score = 1 / (1 + dist)
  if score < 0.5:
      continue
  ```
  按相关性降序仅取 Top-2 文档，减少无关上下文对模型判断的干扰。

### 2. Agent 工具集与安全设计（`services/agent_tools.py`）
通过工厂函数 `build_tools(db: Session, current_user: User)` 用 **Python 闭包** 绑定当前请求的数据库会话和已鉴权用户，共注册 5 个 `@tool`：

| 工具名 | 类型 | 作用 |
|---|---|---|
| `search_lab_docs(query)` | 只读 (RAG) | 检索实验室规则、安全规范、开放时间文档（**Agentic RAG**） |
| `list_open_labs(keywords)` | 只读 (DB) | 查询当前开放实验室（`status=1`），返回真实 `lab_id` |
| `list_lab_equipments(lab_id, keywords)` | 只读 (DB) | 查询指定实验室下设备列表，返回真实 `equipment_id` |
| `get_today()` | 只读 (系统) | 返回服务器当日 `YYYY-MM-DD`，解决“明天/后天”相对日期换算 |
| `create_lab_reservation(...)` | **写操作 (DB)** | 调用 `reservation_service.create_reservation` 完成校验与落库 |

**三个关键工程亮点**：
1. **防越权设计**：`create_lab_reservation` 的入参里**不暴露 `user_id`**，而是由外层闭包从 JWT 鉴权后的 `current_user` 注入，从根源杜绝 Prompt Injection 冒充他人预约。
2. **工具异常回传机制**：捕获 `BusinessException` 后不抛栈中断图执行，而是返回 `{"ok": False, "error": "该时段已预约"}`。大模型读取到错误 JSON 后，能用自然语言告知用户冲突原因并引导更换时段。
3. **写操作二次确认护栏**：`SYSTEM_PROMPT` 强约束：
   - 遇到相对日期先调 `get_today()`，不反问用户今天几号；
   - 缺 `lab_id` / `equipment_id` 先查库，严禁编造 ID；
   - **调用 `create_lab_reservation` 前必须复述完整要素（实验室/设备 ID 与名称、日期、起止时间），获得用户明确“确认”后才能落库**。

### 3. LangGraph ReAct 工作流编排（`services/agent_service.py`）

```mermaid
stateDiagram-v2
    [*] --> agent: START (SystemPrompt + 历史对话)
    agent --> tools: tools_condition 检测到 tool_calls
    tools --> agent: ToolNode 执行工具并返回 ToolMessage
    agent --> [*]: tools_condition 无 tool_calls (END 输出回复)
```

核心编排代码极其精炼：
```python
def build_agent(db: Session, current_user: User):
    tools = agent_tools.build_tools(db, current_user)
    llm = ChatOpenAI(
        api_key=settings.LLM_API_KEY,
        base_url=settings.LLM_BASE_URL,
        model=settings.LLM_MODEL,
        temperature=0,   # 降低随机性，提升工具调用参数稳定性
        streaming=True,
    ).bind_tools(tools)

    def agent_node(state: MessagesState):
        response = llm.invoke(state["messages"])
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile()
```
- `config={"recursion_limit": 10}`：限制图最大步数（`agent`、`tools` 各算一步），防止大模型陷入工具调用死循环。

### 4. SSE 流式输出与过程可见全链路（P26 核心难点）

#### （1）后端：`StreamingResponse` + 独立 DB Session 生命周期（`api/ai.py`）
**经典避坑点**：如果直接把 FastAPI 路由的 `db: Session = Depends(get_db)` 传入异步生成器 `event_gen()`，路由函数返回 `StreamingResponse` 对象时依赖就会清理关闭 `db`，导致流式执行工具查库时直接报错！

正确做法（`api/ai.py`）：
```python
@router.post("/chat/stream")
async def chat_stream(data: ChatRequest, current_user: User = Depends(get_current_user)):
    user_id = current_user.id  # 仅保留标量 ID，避免跨 Session 传递 ORM 实例

    async def event_gen():
        with SessionLocal() as db:  # 流开始时新建会话，流结束/断开时自动关闭
            stream_user = db.get(User, user_id)
            if stream_user is None or stream_user.status != 1:
                yield _sse_line({"type": "error", "message": "用户不存在或已被禁用"})
                return
            async for event in agent_service.stream_agent(db, stream_user, data):
                yield _sse_line(event)

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 等反向代理缓冲，保证实时推送
        },
    )
```

#### （2）LangGraph `astream_events(v2)` 事件映射协议
后端将 LangGraph 内部事件归一化为 6 种前端易消费的 JSON 帧（`data: {...}\n\n`）：

| `type` | 触发来源 | 载荷示例 | 前端 UI 行为 |
|---|---|---|---|
| `status` | 流程开始 | `{"type":"status","message":"正在思考…"}` | 显示灰色思考状态 |
| `tool_start` | `on_tool_start` | `{"type":"tool_start","name":"list_open_labs","label":"查询开放实验室"}` | 过程区追加“开始：查询开放实验室” |
| `tool_end` | `on_tool_end` | `{"type":"tool_end","name":"...","label":"...","preview":"..."}` | 过程区追加“完成：查询开放实验室” |
| `token` | `on_chat_model_stream` | `{"type":"token","content":"已为您"}` | 打字机逐字追加正文并清空状态提示 |
| `done` | 图正常结束 | `{"type":"done"}` | 正常结束流读取（不重复附带全文） |
| `error` | 捕获异常 | `{"type":"error","message":"..."}` | 提示错误（流已开启后不能再抛 HTTP JSON 异常） |

> 细节过滤：接收 `on_chat_model_stream` 时判断 `meta.get("langgraph_node") in (None, "agent")`，只输出 `agent` 节点的文本，屏蔽其他节点噪声。

#### （3）前端：`fetch + ReadableStream` 解析（`api/ai.js`, `views/AIChat.vue`）
- **为什么不用原生 `EventSource`？** 原生 `EventSource` 仅支持 `GET` 请求，且无法自定义 `Authorization: Bearer <token>` 请求头，也无法携带多轮历史 JSON 请求体。
- **TCP 分片与粘包处理**：
  ```js
  buffer += decoder.decode(value, { stream: true })
  const chunks = buffer.split('\n\n')
  buffer = chunks.pop() || '' // 未闭合的半帧留给下一次 read() 拼接
  ```
- **健壮性保护**：
  1. 校验响应头 `content-type` 包含 `text/event-stream`，防止后端全局异常返回普通 JSON 时解析崩溃。
  2. 如果底层流 `done === true` 但从未收到业务 `done` / `error` 事件，主动判定为“响应中断”，避免用户误以为回答已完整。
  3. 组装发给后端的 `history` 时，仅保留 `{ role, content }`，过滤掉 `status`、`steps` 和刚插入的空助手占位消息。
  4. 使用 `DOMPurify.sanitize(marked.parse(text))` 防止大模型输出恶意 HTML/Script 导致 XSS。

---

## 五、源码审查发现的真实坑点与进阶优化建议

对照参考代码复现或二次开发时，建议优先修复/升级以下问题：

### 1. 参考源码中已定位的具体 Bug（必改）
1. **`backend/app/main.py` 重复实例化覆盖 `lifespan`**：
   源码中连续写了 `app = FastAPI(lifespan=lifespan)` 和 `app = FastAPI()`，导致第二行覆盖了第一行，**RAG 预热和过期预约定时扫描任务实际上不会启动**！删除多余的 `app = FastAPI()` 即可修复。
2. **`backend/app/dependencies/auth.py` 未校验用户是否被删除**：
   `user = db.query(User).filter(User.id == user_id).first()` 后直接判断 `if user.status != 1:`，若账号已删会抛出 `AttributeError`（500）。应补上 `if not user:` 返回 401。
3. **`backend/app/services/agent_tools.py` 两处细节问题**：
   - `create_lab_reservation` 中把 ORM 模型 `Reservation(...)` 当成 Pydantic Schema 传给了 `reservation_service.create_reservation`（靠鸭子类型碰巧跑通），建议改为构造 `ReservationCreateRequest(...)` 以触发完整校验。
   - `list_lab_equipments` 返回字典中 `"sepc": item.spec` 拼写错误，应修正为 `"spec"`。
4. **`backend/app/models/user.py` 约束缺失**：
   `username` 未加 `unique=True`，高并发注册下可能产生重名账号；同时 bcrypt 仅取前 72 字节，建议在注册/改密 Schema 中限制密码长度。

### 2. 迈向生产级的进阶优化方向
1. **用 LangGraph 原生 `interrupt()` 替代纯 Prompt 二次确认**：
   目前靠 System Prompt 约束写前确认（软约束，小模型偶发会直接调工具）。结合 LangGraph `Checkpointer`（如 `SqliteSaver` / `PostgresSaver`）+ `interrupt()` 实现**硬中断 Human-in-the-Loop**，并支持服务端持久化多轮对话记忆，前端无需每次上传全量历史。
2. **避免阻塞 FastAPI 异步事件循环**：
   目前 `agent_node` 里调用的是同步 `llm.invoke()`，且工具使用同步 SQLAlchemy Session。高并发场景下，建议将 `agent_node` 改为 `async def agent_node` + `await llm.ainvoke()`，工具查询放到线程池或改用异步驱动（`aiomysql`）。
3. **预约并发防超卖**：
   目前“先查冲突再插入”在并发提交同一时段时存在竞态条件（Race Condition），生产环境可结合数据库行锁（`SELECT ... FOR UPDATE`）或 Redis 分布式锁（按 `lab_id:equipment_id:date` 加锁）。
4. **数据库迁移与工程化**：
   用 `Alembic` 替代 `Base.metadata.create_all()` 管理表结构演进；为预约冲突检测、RAG 阈值、Agent 工具调用补充 `pytest` 单元测试。

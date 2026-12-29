# 系统架构与关键设计决策（Architecture & ADR）

本文档介绍本仓库的系统设计，并区分默认功能、可选服务和本地模拟。

## 1. 系统整体分层架构

```mermaid
flowchart TD
    User["用户浏览器 (Vue 3 + Element Plus + Vite 8)"] --> Router["Vue Router 全局守卫 (JWT + Admin RBAC)"]
    Router --> Net["Axios 拦截器 / fetch ReadableStream SSE"]
    Net --> Proxy["Vite Dev Proxy / Nginx (/api, /uploads)"]
    Proxy --> API["FastAPI 路由层 (4 层全局异常处理)"]
    API --> Auth["JWT + token_version 实时鉴权"]
    API --> AuthLimit["登录/注册双窗口限流 (auth_limits.py)"]
    API --> LLMLimit["IP 限流 + 并发槽位 + Token 预算预扣结算 (llm_limits.py)"]
    Auth --> Service["Service 单一业务真源 (lab / equipment / reservation / user / dashboard)"]
    Auth --> Agent["LangGraph StateGraph ReAct 工作流 (8 工具)"]
    Agent --> ToolDB["独立短会话 SessionLocal() 并行执行"]
    ToolDB --> Service
    Agent --> RAG["ChromaDB + BAAI/bge-small-zh-v1.5 语义分块检索"]
    Agent --> Confirm["二次确认闸门 (Redis WATCH 或单进程内存, TTL 300s)"]
    Confirm --> Service
    Service --> MySQL[("MySQL 8.0 (InnoDB 行锁 + 复合索引)")]
    Confirm --> Redis[("Redis 7.4 (AOF 持久化)")]
    LLMLimit --> Redis
    AuthLimit --> Redis
```

## 2. 数据库实体关系图（ER Diagram）

```mermaid
erDiagram
    users ||--o{ reservations : "发起预约 (user_id)"
    labs ||--o{ equipments : "拥有设备 (lab_id)"
    labs ||--o{ reservations : "所属实验室 (lab_id)"
    equipments ||--o{ reservations : "预约设备 (equipment_id 可空)"
    reservations ||--o| ai_action_receipts : "级联回执 (reservation_id)"

    users {
        int id PK
        string username UK "登录账号"
        string password "bcrypt 哈希"
        string name "姓名"
        string role "student | admin"
        int status "0禁用 1正常"
        int token_version "JWT 会话版本号"
    }

    labs {
        int id PK
        string name UK "实验室名称"
        string location "楼栋房间号"
        int capacity "容纳人数"
        string open_time "HH:MM"
        string close_time "HH:MM"
        int status "0关闭 1开放"
    }

    equipments {
        int id PK
        int lab_id FK "IDX(lab_id, status)"
        string name "设备名称"
        string spec "规格型号"
        int quantity "设备总数"
        int status "0维修 1正常"
    }

    reservations {
        int id PK
        int user_id FK "IDX(user_id, status)"
        int lab_id FK "IDX(lab_id, date, status)"
        int equipment_id FK "IDX(equipment_id, date, status)"
        string date "YYYY-MM-DD"
        string start_time "HH:MM"
        string end_time "HH:MM"
        string remark "预约用途备注"
        string audit_remark "管理员审核备注/拒绝原因"
        int status "0待审 1通过 2拒绝 3取消"
    }

    ai_action_receipts {
        int id PK
        string action_key UK "SHA-256 摘要"
        int reservation_id FK "ON DELETE CASCADE"
        int user_id "IDX(user_id, token_version)"
        int token_version "发起会话版本"
        bool cancelled "False新建 True取消"
    }
```

## 3. LangGraph Agent 状态流转图

```mermaid
stateDiagram-v2
    [*] --> Admission: 请求进入 /api/ai/chat 或 /stream
    Admission --> RateLimited: IP/RPM/日额度/并发槽位超限 (429/503)
    Admission --> AgentNode: 准入通过 + 占用并发槽位
    AgentNode --> ReserveBudget: _model_input 上下文裁剪 + 预算预扣
    ReserveBudget --> LLMCall: 携带 8 工具 Schema 调用模型
    LLMCall --> SettleUsage: 记录耗时/成功失败 + Token 结算
    SettleUsage --> ProposalGuard: _check_proposals (单轮最多 1 写草案)
    ProposalGuard --> ToolNode: tools_condition == tools
    ToolNode --> AgentNode: 每工具独立 SessionLocal() 执行完毕
    ProposalGuard --> EmitDone: tools_condition == END
    EmitDone --> [*]: finally 释放并发槽位
```

## 4. AI 写操作两阶段二次确认与断线回执恢复时序

```mermaid
sequenceDiagram
    participant U as 学生前端 (AIChat.vue)
    participant S as FastAPI SSE (/api/ai/chat/stream)
    participant G as LangGraph Agent
    participant C as action_confirm_service
    participant R as Redis (WATCH) / 内存
    participant DB as MySQL (InnoDB)

    U->>S: POST /api/ai/chat/stream ("帮我预约明天 14:00-15:00 物理实验室")
    S->>G: astream_events(v2)
    G-->>S: tool_start / tool_end (get_today -> list_open_labs)
    G->>C: prepare_lab_reservation (只读预检 + 冲突推荐，0 写库)
    C->>R: SET NX EX 300 (绑定 user_id + token_version)
    C-->>G: { requires_confirmation: true, action_id, summary }
    S-->>U: SSE action_confirm + token 流 + done
    Note over U,DB: 此时数据库仍为 0 写入，前端渲染待确认卡片
    U->>S: 用户点击「确认执行」-> POST /api/ai/actions/{action_id}/confirm
    S->>C: 重新 JWT 鉴权 + 原子消费 Nonce
    C->>DB: 锁序 users -> labs -> equipments -> reservations + 同事务写 AIReceipt
    alt 响应正常返回
        DB-->>U: 200 返回预约编号 #ID（状态：待审核）
    else 网络超时/断线（前端结果未知）
        U->>S: GET /api/ai/actions/{action_id}/receipt (只读核实，绝不重发写请求)
        S-->>U: confirmed=true, reservation_id=#ID 或 confirmed=false
    end
```

## 5. 运行与验收模式能力边界矩阵

| 运行模式 | 认证与 RBAC | 预约并发锁 | AI 对话 | RAG 向量检索 | 限流与预算共享 | 数据存储 |
|---|---|---|---|---|---|---|
| 本地开发模式 | 真实 JWT + `token_version` | 真实 MySQL InnoDB | 需配置 `LLM_API_KEY` | 本地 ChromaDB + BGE | 未配 Redis 为单进程内存 | 本地 MySQL |
| Docker Compose 全栈 | 真实 JWT + `token_version` | 真实 MySQL 8.0 | 注入 Key 后真实调用 | 容器内 CPU Torch + BGE | Redis 7.4 共享 Lua | Docker 卷持久化 |
| GitHub Codespaces | 真实 JWT + `token_version` | 真实 MySQL 8.0 | 访客自注 Key | 容器内 CPU Torch + BGE | Redis 7.4 共享 Lua | 云端容器卷 |
| GitHub Pages 演示 | 浏览器模拟 Token | 本地规则模拟 | **本地规则模拟（0 密钥）** | **静态规则问答模拟** | 不涉及付费 API | 浏览器 `localStorage` |
| Playwright 替身联调 | 真实 JWT + `token_version` | 真实 MySQL (`lab_agent_test`) | **本地确定性 HTTP 替身** | 延迟加载/按需禁用 | 真实 `llm_limits` | 隔离测试库 `lab_agent_test` |
| 真实大模型模式 | 真实 JWT + `token_version` | 真实 MySQL InnoDB | OpenAI 兼容协议（如 DeepSeek） | 本地 ChromaDB + BGE | 建议开启认证 Redis 共享账本 | MySQL + Redis |

## 6. 关键架构设计决策记录（ADR）

1. **ADR-01：为什么使用 LangGraph 而不是裸调 OpenAI API？**
   - 预约业务需要「获取服务器日期 → 检索资源/设备 → 查空档/推荐 → 生成待确认草案」等多步有状态循环；LangGraph `StateGraph` + `ToolNode` 天然提供图递归步数限制（`GRAPH_RECURSION_LIMIT = 12`）、条件路由（`tools_condition`）、`astream_events(v2)` 逐步骤 SSE 事件流以及并行工具调用编排，避免手写 `while` 循环容易出现的失控死循环与状态丢失。
2. **ADR-02：为什么 RAG 与实时数据库工具严格分治？**
   - 静态制度（安全规范、常规开放时间、取消条件、违规处理）变化频率低，适合向量检索并强制附资料来源；实时资源状态、设备余量、预约记录强一致性要求高，必须由数据库工具实时查询，严禁模型根据可能过期的知识库猜测库存。
3. **ADR-03：为什么采用统一加锁顺序 + 扫描线容量峰值算法？**
   - 全系统写路径（创建、取消、审核、设备维护/迁移、实验室关闭/缩时、删人/改权）严格遵循 `users -> labs -> equipments -> reservations` 加锁顺序，从根源降低 AB-BA 死锁概率；对同类多台设备采用半开区间 `[s, e)` 扫描线算法（释放事件 `-1` 排在占用事件 `+1` 之前），精确判定并发峰值且放行端点相接预约。
4. **ADR-04：为什么写操作采用“两阶段确认 + `AIReceipt` 回执”而非纯 Prompt 约束？**
   - Prompt 属软约束，无法绝对防御间接提示词注入或模型幻觉；将模型能力物理限制为只能调用 `prepare_*` 生成 5 分钟一次性 Nonce，真实写库必须由前端携带 JWT 显式调 `/confirm`，并在同一事务内写入 `AIReceipt` 摘要，同时支持手动表单通过 `Idempotency-Key` 复用同一套防重表。
5. **ADR-05：为什么预算控制采用“先微元预扣、后按 usage 结算”？**
   - 并发请求如果在模型返回后再记账，容易瞬间击穿预算。发送前按 UTF-8 字节 + Schema + 最大输出 Token 通过 Redis Lua 原子预扣，收到 usage 后结算差额；超时/断线无 usage 时保留预扣至北京时间零点重置，确保账本宁可保守高估绝不失控透支。

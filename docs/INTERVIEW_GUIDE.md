# Smart Lab Booking Agent 求职面试指南

> 所有技术点与指标均基于仓库真实源码与自动化验证结果整理，面试回答可直接展开到具体文件、锁序与边界场景。

## 一、1 分钟项目介绍（电梯演讲版）

「这是一个面向高校场景的**全栈智能实验室预约系统（Smart Lab Booking Agent）**，技术栈为 **FastAPI + LangGraph + ChromaDB (BGE-small-zh) + MySQL 8.0 + Redis 7.4 + Vue 3 + Docker Compose**。

它不只是给后台套个聊天框，而是重点解决了三类真实工程问题：
1. **并发与数据一致性**：通过 MySQL InnoDB 行锁 + 全局统一锁序（`users → labs → equipments → reservations`）+ 半开区间扫描线峰值算法，杜绝超额预约、重复提交与资源状态竞态；
2. **可靠 AI Agent 编排**：基于 LangGraph 构建 8 工具 ReAct 工作流，严格区分 RAG 静态制度检索与实时数据库工具；设计**服务端两阶段二次确认闸门**（一次性 Nonce + 5 分钟 TTL + 同事务 `AIReceipt` 回执），大模型物理上无法绕过用户点击直接写库，断网后也能安全核实结果；
3. **AI 工程治理与评测**：实现 Redis Lua 滑动窗口限流、单用户并发槽位与微元级 Token 预算预扣结算，并配套 **24 项工具回归 + 26 项 RAG 来源文件检索复核（Hit@1 = 100%、MRR = 1.0，仅代表小样本来源命中，未覆盖引用正文语义判定）+ 20 场景离线 Mock 编排与工具联调评测（Grader v2.0.0 明确区分脚本预设与模型自主选择）**（以及 2026-12-24 历史 DeepSeek Flash 实测留档）。」

## 二、3 分钟深度技术介绍

建议按「**业务痛点 → 架构分工 → 三个深挖亮点 → 评测与落地**」展开：
- **业务与架构（30 秒）**：传统表单预约难以处理“五个人想找明天下午有 GPU 的实验室”这类复合需求，但直接让大模型写数据库又面临幻觉、Prompt Injection 和超卖风险。因此采用「确定性业务规则在后端 Service 层，自然语言理解与结果解释在 LangGraph Agent 层」的双层架构。
- **亮点一：并发控制与幂等（50 秒）**：讲清为什么 RR 隔离级别下普通 `SELECT` 存在旧快照陷阱、为什么需要父资源行锁 `FOR UPDATE`、为什么审核接口也要按 `labs → equipments → reservations` 加锁重检容量和设备迁移状态、以及如何通过 `Idempotency-Key` 复用 `AIReceipt` 唯一键实现手动表单防连点。
- **亮点二：Agent 安全与可靠性（50 秒）**：讲清 `ToolNode` 多线程并行调用时每个工具独立 `SessionLocal()` 的原因；两阶段确认单绑定 `(user_id, token_version)` 且在模型输入中剥离 `action_id`；`booking_prompt.py` 强制断网重试先查本人记录、不编造拒绝原因（真实读取 `audit_remark`）。
- **亮点三：成本风控与量化评测（50 秒）**：讲清微元级整数预算账本（避免浮点误差）、Redis Lua 原子预扣与失败保留策略；RAG 分块与去重策略；以及离线 20 场景 Mock 评测与历史 DeepSeek Flash 实测（首轮 29/39 → 12 月 24 日全量 35/39，工具与参数 36/39，保留原始记录与失败原因）。

## 三、简历项目描述（STAR 法则）

### 版本 A：AI 应用开发工程师
**智能实验室预约系统（Smart Lab Booking Agent）｜核心开发者**
- **技术栈**：Python、FastAPI、LangGraph、ChromaDB、BAAI/bge-small-zh-v1.5、MySQL 8.0、Redis 7.4、Vue 3、SSE、Docker Compose
- **工作与成果**：
  - 基于 LangGraph `StateGraph` 编排 8 个业务工具，实现相对时间换算、跨实验室容量/设备检索、冲突检测与替代时段/替代实验室推荐；严格隔离 RAG 制度检索与实时 DB 查询，杜绝库存幻觉。
  - 设计**服务端两阶段写操作确认闸门**（Redis `WATCH` 原子消费一次性 Nonce + `token_version` 绑定）及同事务 `AIReceipt` 回执表，解决 Prompt 注入越权写库、重复确认与前端断网状态不明问题。
  - 实现**微元级 Token 预算预扣结算**、IP/用户双维度滑动窗口限流及单用户并发槽位保护（Redis Lua 原子脚本），支持管理端实时观测成功率、平均耗时、限流拦截与估算费用。
  - 构建可复现评测流水线：24 项工具回归、26 项 RAG 领域与无关过滤复核、20 场景离线 Mock Agent 端到端评测（非预期写操作 0 次），并留存真实 DeepSeek Flash 模型评测报告与调优前后对比。

### 版本 B：AI 全栈开发工程师
- 在上述 AI 架构基础上补充：使用 InnoDB 行锁 + 全局锁序 + 半开区间扫描线算法与 `Idempotency-Key` 幂等键通过 MySQL 多线程并发防超卖验证；使用 `fetch + ReadableStream` + `TextDecoder({ stream: true })` 实现跨字节 UTF-8 SSE 流式解析、DOMPurify XSS 净化、按 `userId` 隔离的多会话历史与移动端抽屉适配；搭建 GitHub Actions 全栈 CI 与零密钥 GitHub Pages 演示站。

## 四、30 道高频技术面试题与参考回答

### A. AI Agent 与 LangGraph（1–8）
1. **为什么不用简单的 OpenAI Function Calling while 循环，而要用 LangGraph？**
   - 答：预约是多步有状态任务，需要图递归上限（`GRAPH_RECURSION_LIMIT = 12`）、条件路由（`tools_condition`）、`astream_events(v2)` 逐工具进度流以及并行工具调度。LangGraph 把状态流转显式建模为 `MessagesState`，便于控制循环边界和统一接入预算预扣/结算节点。
2. **LangGraph `ToolNode` 并行调用工具时，数据库 Session 怎么保证线程安全？**
   - 答：SQLAlchemy 同步 `Session` 非线程安全。项目 `build_tools` 只捕获 `(user_id, token_version)`，绝不传入请求级 `db`；每个数据库工具内部 `with SessionLocal() as tool_db:` 短借短还，既线程安全又避免 SSE 长连接霸占连接池。
3. **如何防止模型陷入死循环或无限调工具烧光 Token？**
   - 答：四层防线：① 图级 `recursion_limit = 12`；② 单轮模型调用上限 `LLM_TURN_CALLS = 4`；③ 上下文字符上限 `LLM_MAX_CONTEXT_CHARS = 16000`（按完整轮次裁剪）；④ `_check_proposals` 在 `ToolNode` 派发前拦截单轮第 2 个写操作提案。
4. **怎么避免 Prompt Injection 导致 AI 绕过确认直接下单或取消他人预约？**
   - 答：① 工具层物理隔离——不暴露 `user_id`/`token_version`，写工具只叫 `prepare_*` 生成草案不写库；② 确认单 `action_id` 从发回模型的上下文中剔除；③ 真正落库必须由前端携带 JWT 显式调 `/api/ai/actions/{id}/confirm` 并核对归属与会话版本；④ 取消查询对“不存在”和“他人预约”返回相同文案，防 ID 枚举。
5. **模型说“已帮你提交成功”，但前端其实没点确认，怎么从工程上根治？**
   - 答：两层约束：Prompt 强约束只有本轮 `requires_confirmation=true` 才提示确认卡，且严禁在草案阶段使用“已提交”；服务端评测器 `score.py` 对未执行写操作却宣称成功的表述直接判失败。
6. **用户在多轮对话里先说“预约明天”，下一轮改口“改成后天下午”，上下文怎么维护？**
   - 答：前端 `chatPayload` 仅携带最近 9 组完整有效问答（排除报错/中断/超长消息），后端 `_model_input` 按完整 `(Human, AI, Tool)` 轮次裁剪，不破坏工具调用配对关系，同时 Prompt 规定“改口以最新条件为准”。
7. **用户要求“预约两台示波器”，后端表结构是每单 1 台，Agent 怎么处理？**
   - 答：不编造不存在的“批量数量参数”，核实设备余量足够后，先为第 1 台生成确认单并明确说明“每张确认卡仅提交 1 台，确认后可继续为您准备第 2 台”。
8. **AI 推荐的备选时间后，用户点击确认前被别人抢约了怎么办？**
   - 答：`prepare_lab_reservation` 的预检仅用于避免弹出明显无效的卡片；用户点击 `/confirm` 时，`reservation_service.create_reservation` 会在 MySQL `FOR UPDATE` 行锁内重新校验开放时段与容量峰值，若已被抢占则回滚并返回最新替代时段与替代实验室。

### B. 并发控制、数据库与后端工程（9–16）
9. **MySQL REPEATABLE READ 下，为什么不加锁的冲突检查会超卖？**
   - 答：RR 下事务首个普通 `SELECT` 会建立一致性快照，两个并发事务同时看不到对方未提交的 `INSERT`，都会认为时段空闲并双双插入。项目通过先锁父资源 `labs` 行 `FOR UPDATE`，再以锁定读 `.with_for_update().populate_existing()` 查询冲突记录，确保读取最新已提交状态。
10. **项目里多张表并发加锁，如何避免死锁？**
    - 答：全局约定升序锁序：`users -> labs -> equipments -> reservations`；跨多实验室（如设备迁移）或跨多用户（如管理员互相改权）时先对 ID `sorted()` 后依次加锁。即使空时段间隙锁导致 InnoDB 选中某事务为回滚方，外层也有最多 3 次自动重试。
11. **审核预约（`audit_reservation`）为什么也要加父资源锁并重检？**
    - 答：防止在“学生提交后 → 管理员点击通过”的窗口期内，实验室被关闭、设备被设为维修或迁移、或设备数量被缩减导致审批通过后出现超额或非法预约。
12. **为什么用半开区间 `[start, end)` 和扫描线峰值算法计算设备余量？**
    - 答：半开区间判定 `s1 < e2 AND e1 > s2` 允许 `09:00-10:00` 与 `10:00-11:00` 端点相接连续预约。对同型号多台设备（如 4 台 GPU），记录每个预约的 `(start, +1)` 和 `(end, -1)` 排序累加峰值，且因 `-1 < +1` 释放自然排在占用前，精准且不漏边界。
13. **普通预约表单如何防止连续点击或超时重试造成重复预约？**
    - 答：前端 `ReserveDialog.vue` 为每次打开或要素变更生成 UUID 作为 `Idempotency-Key` 请求头；后端将其作用域限定为 `manual:{user_id}:{key}`，复用 `AIReceipt` 表的唯一索引 `action_key` 在同事务写入回执，5 线程并发提交严格只落库 1 条。
14. **后台 60 秒过期扫描任务有什么坑？怎么优化的？**
    - 答：两个坑：① 阻塞事件循环——通过 `await asyncio.to_thread` 放进线程池；② 大范围 `UPDATE` 锁住未来待审核记录——改成先无锁按主键分页查候选 ID，再按主键单条更新并重核 `status == 0` 和已过期条件，避免覆盖并发人工审核或取消。
15. **JWT 怎么实现退出登录、改密、降权后“立即失效”？**
    - 答：`users` 表维护 `token_version`，签发 JWT 时写入 `tv` 载荷。每次登出/改密/重置/禁权时用 SQL 原子表达式 `token_version = token_version + 1`（防并发丢失更新），鉴权实时核对数据库；依赖角色敏感的写事务还用共享锁锁定当前用户行直到事务提交。
16. **项目做了哪些数据库索引与 N+1 治理？**
    - 答：补充 `ix_reservations_lab_date_status`、`ix_reservations_eq_date_status`、`ix_reservations_user_status`、`ix_reservations_status_date_end`、`ix_equipments_lab_status`、`ix_ai_receipts_user_tv`；预约列表、设备列表与首页近期动态使用 `joinedload` 一次性 LEFT OUTER JOIN，测试断言列表查询严格只发 2 条 SQL（1 COUNT + 1 JOIN）。

### C. RAG 知识库与自动化评测（17–21）
17. **为什么选 `BAAI/bge-small-zh-v1.5` + ChromaDB + 余弦空间？**
    - 答：本地中文语义模型体积约 95MB、CPU 可离线运行（不占用 C 盘、无需调用付费 Embedding API）；显式配置 `hnsw:space=cosine` 并给短查询追加 BGE 官方指令前缀，精确按 `1 - distance >= 0.45` 过滤无关闲聊。
18. **文档修改或更换 Embedding 模型后，ChromaDB 怎么保证不读到旧向量？**
    - 答：① 集合名按模型名 SHA-256 前 16 位隔离，换模型自动重建独立集合；② `_sync_kb_documents` 按 `doc_stem` + 文件内容 MD5 增量同步，修改或删除文档自动清理全部旧分块再 `upsert`，未改文件零开销。
19. **当前 4 篇规章文档需要引入 BM25 混合检索或 Rerank 吗？**
    - 答：目前不需要。在现有 4 篇精炼文档与 26 项（16 主集 + 10 独立复核集）评测上，纯向量余弦检索已达 Hit@1 = 100%、MRR = 1.0 且无关问题 100% 过滤。盲目叠加 BM25/Rerank 只会增加维护复杂度与延迟；当文档量增至数百篇且出现精确型号/编号词召回不足时，再引入混合检索更有价值。
20. **你们怎么评估 RAG 和 Agent 的效果？怎么避免“自嗨式评测”？**
    - 答：严格拆分 4 层指标：① 工具回归 `evals tools`（24 题）；② RAG 检索 `evals rag` + 独立不参与调参的 `--holdout` 复核集（记录 Hit@1/@2、MRR、无关过滤率）；③ 离线 20 场景 `evals mock` 端到端链路验证；④ 真实模型 `evals live`（如 DeepSeek Flash 独立留档，不删除失败用例、不针对题库硬编码答案）。
21. **文档越写越长时 RAG 切块怎么处理？**
    - 答：`split_markdown_chunks` 采用标题感知策略：短文档（<=420 字）保持完整语义块避免碎片化；长文档先按 `## / ###` 拆章，再按句号/换行边界做带 60 字重叠的滑窗切分，每块补回 `# 文档标题 > ## 章节标题` 前缀，检索时按 `source` 去重保留最高分。

### D. API 风控、SSE 与前端工程（22–26）
22. **Token 预算控制为什么要先预扣再结算？使用浮点数记账有什么问题？**
    - 答：高并发下若等响应回来再扣费会导致预算击穿；浮点累加会产生精度漂移。项目统一采用「微元（1 元 = 1,000,000 微元）整数」账本，通过 Redis Lua 在发送前原子预扣保守费用，收到真实 `usage` 后替换结算，超时/无 usage 时保留预扣至北京时间零点重置。
23. **为什么 SSE 接口用 `fetch + ReadableStream` 而不是浏览器原生 `EventSource`？**
    - 答：`EventSource` 只支持 GET 请求，无法发送 JSON 格式的多轮 `messages` 体，也无法自定义 `Authorization: Bearer <token>` 请求头。`fetch` 配合 `TextDecoder({ stream: true })` 与 `AbortController` 完美支持 POST、鉴权头、跨分片中文解码与随时点击「停止生成」。
24. **SSE 流式对话遇到客户端突然关网页或断网，后端怎么清理资源？**
    - 答：生成器在 `try...finally` 中保证调用 `release_stream_slot` 释放单用户并发槽位（同时 Redis 槽位自带 120s TTL 防进程崩溃死锁）；Nginx 专用 `location = /api/ai/chat/stream` 关闭 `proxy_buffering` 与 `proxy_cache`，防止缓冲导致首字延迟飙升。
25. **如果用户点击 AI 确认按钮后发生网络超时，前端怎么处理才不会导致重复提交？**
    - 答：前端 `needsReceipt(err)` 识别超时/5xx/404 等不确定状态，卡片立即切换为「结果待核实」，只提供只读的「查询执行结果」（`GET /api/ai/actions/{id}/receipt`）与「查看我的预约」入口，绝不自动重发写请求。
26. **Markdown 渲染大模型输出有什么安全风险？怎么防？**
    - 答：大模型回复可能包含间接注入的 `<script>` 或 `<img onerror=...>` 偷取 `localStorage` 中的 JWT。项目先用 `marked` 解析，再用 `DOMPurify` 白名单清洗禁用危险标签与事件属性。

### E. 工程质量、部署与安全（27–30）
27. **文件上传接口做了哪些安全防护？**
    - 答：四层防护：① 必须登录；② 后缀白名单（仅公开图片）；③ 扩展名与 MIME 严格一一配对；④ 读取前 16 字节校验真实文件头魔数（JPEG/PNG/GIF/WebP），配合流式分块限重 10MB、`os.path.basename` 防路径穿越、时间戳+UUID 重命名及失败删半截文件。
28. **为什么不能在 `lab_agent` 业务库上跑测试？你们怎么保证的？**
    - 答：`backend/tests/conftest.py` 内置安全硬门禁：非 CI 环境下检测到 `database == "lab_agent"` 直接抛 `RuntimeError` 中断，默认强制使用独立测试库 `lab_agent_test`。
29. **登录限流直接读 `X-Real-IP` 有什么漏洞？怎么修的？**
    - 答：公网直连客户端可伪造 `X-Real-IP` 绕过限流。项目仅当直连对端 IP 匹配 `AUTH_TRUSTED_PROXY_HOST`（带 60s DNS 缓存）时才信任 Nginx 覆写的 `X-Real-IP`。
30. **如果项目上真实校园生产环境，下一阶段最值得补哪 3 件事？**
    - 答：① 用 Alembic 替代轻量 `ensure_schema_columns()` 管理版本化数据库迁移；② 将 60 秒过期扫描拆出为独立 Worker 或加 Redis 分布式锁，避免多实例重复扫描；③ 对 `reservations` 引入基于 PostgreSQL Exclusion Constraint 或定时对账任务，并完善真实用户反馈的评测集与可观测告警（Prometheus/OpenTelemetry）。

## 五、面试现场演示标准剧本（3 分钟）

1. 打开系统首页，展示管理员/学生双视角数据看板与快捷入口。
2. 切换到「实验室列表 → 预约弹窗」，展示周末闭馆约束、实时可用时段、选择冲突时段后展示的 **3 个等长替代时段 + 跨实验室替代推荐**。
3. 进入「AI 智能助手」，体验：
   - 查开放实验室与空档；
   - 发起预约 → 展示 SSE 实时工具调用步骤 + **待确认卡片**（强调此时数据库 0 写入）；
   - 点击「确认执行」→ 展示回执编号与「查看我的预约」跳转；
   - 提问「化学实验室周末能带零食吗？」展示 RAG 命中资料来源。
4. 切换到管理员端，展示「预约审核管理（含拒绝原因 `audit_remark`）」与「AI 用量统计」监控页。

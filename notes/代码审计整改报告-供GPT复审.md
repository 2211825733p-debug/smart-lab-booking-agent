# 项目代码审计整改报告（供 GPT 二轮复审）

> **对应初审报告**：`D:/projects/my-lab-agent/notes/代码审计发现.md`  
> **最新源码提交**：Git `main` 分支 `763c5fc`（工作目录：`D:/projects/my-lab-agent`）  
> **复审说明**：本报告按初审的 11 项发现 +「验证缺口」逐条给出精确源码改动位置、设计说明与可复现验证方式。请直接读取对应源码并运行 `pytest` 独立核实，无需轻信口头陈述。

---

## 🎯 给复审 AI 的指令

请对照初审报告 `notes/代码审计发现.md` 与当前工作区 `D:/projects/my-lab-agent` 的最新源码：
1. 逐项核实以下 **7 项高/中风险与验证缺口** 是否已真正闭环，检查新写代码是否引入了新的 Bug、竞态或安全盲区；
2. 如果你当前环境具备执行权限，请直接运行以下命令独立复核测试结果与前端构建：
   - 后端全量测试：`cd D:/projects/my-lab-agent/backend && ./.venv/Scripts/pytest.exe -v`
   - 前端生产构建：`cd D:/projects/my-lab-agent/frontend && npm run build`
3. 给出二轮复审结论：**哪些初审问题已彻底关闭、哪些仍有残余风险、二轮综合评分（0–10）以及更新后的简历 STAR 描述建议**。

---

## ✅ 一、已完成代码级根治与测试闭环的 7 大项

### 1. [初审高风险 #1] Agent 写操作增加服务端二次确认闸门（两阶段提交 + 一次性 Nonce）
- **整改思路**：不再依赖 System Prompt 软约束或客户端可篡改的聊天历史作为审批凭证，改为强制两阶段服务端确认。
- **改动位置**：
  - 新增 [`backend/app/services/action_confirm_service.py`](../backend/app/services/action_confirm_service.py)：线程安全暂存表，绑定 `user_id`、`action_type`、已校验 `payload`、5 分钟 TTL 与 `secrets.token_urlsafe(24)` 一次性 Nonce；确认时先核对 `record.user_id == current_user.id` 再原子 `pop()` 消费（防重放/连点重复写库）。
  - 修改 [`backend/app/services/agent_tools.py`](../backend/app/services/agent_tools.py)：移除直接写库的 `create_lab_reservation` / `cancel_my_reservation`，降级为纯草案工具 `prepare_lab_reservation` / `prepare_cancel_reservation`（只校验并创建服务端待确认单，**物理上不写 `reservations` 表**）。
  - 修改 [`backend/app/services/agent_service.py`](../backend/app/services/agent_service.py) 与 [`backend/app/api/ai.py`](../backend/app/api/ai.py)：`on_tool_end` 识别 `requires_confirmation=True` 后下推 `action_confirm` SSE 事件；新增鉴权接口 `POST /api/ai/actions/{action_id}/confirm` 与 `/reject`。
  - 修改 [`frontend/src/api/ai.js`](../frontend/src/api/ai.js) 与 [`frontend/src/views/AIChat.vue`](../frontend/src/views/AIChat.vue)：在 AI 气泡内渲染交互式「🛡️ 待你确认」卡片，只有用户亲自点击「确认执行」才调用确认接口落库。
- **自动化验证**：`backend/tests/test_agent_rag_sse.py::test_server_side_action_confirmation_gate_and_sse_stream`（验证调工具 0 写库、跨用户确认返 403 且不消耗原 Nonce、本人确认 200 落库、重放同一 Nonce 返 404）。

---

### 2. [初审高风险 #2] 公开 `/uploads` 静态上传收窄为纯图片并增加 MIME 双校验
- **整改思路**：本项目 `/uploads` 仅用于公开展示用户头像、实验室封面与设备照片，收窄白名单彻底消除“公开静态目录泄露私有 PDF/Office/ZIP 文档”的风险。
- **改动位置**：
  - [`backend/app/config.py`](../backend/app/config.py)：`ALLOWED_EXTENSIONS` 收窄为 `{".jpg", ".jpeg", ".png", ".gif", ".webp"}`，新增 `ALLOWED_IMAGE_CONTENT_TYPES`。
  - [`backend/app/api/files.py`](../backend/app/api/files.py)：在扩展名白名单基础上增加 `file.content_type` MIME 校验，保留 64KB 流式分块限大小（10MB）与失败自动清理残余文件。
- **自动化验证**：`backend/tests/test_security_and_auth.py::test_public_upload_only_allows_images`（验证 `.pdf` 返 400、合法 `.png` 成功上传并清理）。

---

### 3. [初审高风险 #3] 生产环境默认密钥与默认数据库口令启动强检闸门
- **整改思路**：保留本地 `APP_ENV=dev` 零门槛启动体验，但在生产模式下强制阻断可预测默认凭据带病上线。
- **改动位置**：
  - [`backend/app/config.py`](../backend/app/config.py)：新增 `APP_ENV: str = "dev"` 与 `validate_runtime_security()`；当 `APP_ENV` 为 `prod` / `production` 时，若 `JWT_SECRET_KEY` 为默认值或长度 `< 32`、或 `DATABASE_URL` 为开发默认串，直接抛 `RuntimeError` 拒绝启动。
  - [`backend/app/main.py`](../backend/app/main.py)：`lifespan` 启动首位即执行 `validate_runtime_security()`。
- **自动化验证**：`backend/tests/test_security_and_auth.py::test_prod_runtime_security_rejects_default_secrets`。

---

### 4. [初审高风险 #4 & 中风险 #7] 消灭 LangGraph `ToolNode` 并发共享 Session 竞态 + 移除 SSE 同步阻塞验权
- **整改思路**：把长连接 SSE 与短事务 DB 会话彻底解耦，避免并行工具线程争抢同一同步 SQLAlchemy `Session`，也避免 SSE 长连接霸占 MySQL 连接池。
- **改动位置**：
  - [`backend/app/services/agent_tools.py`](../backend/app/services/agent_tools.py)：`build_tools(user_id: int)` 仅捕获纯标量 `user_id`；全部数据库工具内部各自 `with SessionLocal() as tool_db:` 短借短还并重新核对账号启用状态。
  - [`backend/app/services/agent_service.py`](../backend/app/services/agent_service.py)：`build_agent(user_id)` / `stream_agent(user_id, data)` 不再传递外部 `db` 会话。
  - [`backend/app/api/ai.py`](../backend/app/api/ai.py)：`/api/ai/chat/stream` 生成器内改为 `await asyncio.to_thread(_is_user_active, user_id)` 在线程池核对账号状态，绝不在 asyncio 事件循环中执行同步 `db.get`。
- **自动化验证**：`backend/tests/test_agent_rag_sse.py::test_agent_tools_zero_user_id_and_parallel_session_isolation`（6 线程并发调用同一 `build_tools(user_id)` 实例的数据库工具 0 异常）与 `test_server_side_action_confirmation_gate_and_sse_stream`。

---

### 5. [初审中风险 #5] 统一预约与设备编辑的父行锁顺序 + 拿锁后重检时刻 + 活跃预约保护
- **整改思路**：让所有读写同一实验室/设备资源的事务遵守相同的加锁顺序（先按升序锁父表 `labs` 行 → 再锁子表 `equipments` 行 → 最后当前读 `reservations`），消除锁外竞态与跨室迁移死锁。
- **改动位置**：
  - [`backend/app/services/reservation_service.py`](../backend/app/services/reservation_service.py)：拿到 `Lab` 行 `FOR UPDATE` 锁后重新校验 `datetime.now()`；若预约具体设备，对 `Equipment` 行同样执行 `.with_for_update()`。
  - [`backend/app/services/equipment_service.py`](../backend/app/services/equipment_service.py)：`update_equipment` 先按 `lab_id` 升序锁定涉及的父 `Lab` 行，再锁 `Equipment` 行；当准备停用维修（`status -> 0`）或跨室迁移（`lab_id` 变更）且存在未结束的 `status IN (0, 1)` 有效预约时，直接拦截返回 400。
- **自动化验证**：`backend/tests/test_reservation_concurrency.py::test_reservation_intervals_cross_conflict_concurrency_and_locks`（覆盖半开区间、交叉互斥、活跃预约禁停用/禁迁移、5 线程 `Barrier` 并发防超卖严格 1 成功 4 拦截、三表 `joinedload` 严格 2 条 SQL）。

---

### 6. [初审中风险 #6] 新增 `users.token_version` 实现改密 / 重置 / 禁用 / 退出登录即时吊销旧 JWT
- **改动位置**：
  - [`backend/app/models/user.py`](../backend/app/models/user.py) & [`backend/app/main.py`](../backend/app/main.py)：新增 `token_version` 列并在启动时 `ensure_schema_columns()` 自动对存量表幂等 `ALTER TABLE` 补列。
  - [`backend/app/utils/jwt.py`](../backend/app/utils/jwt.py) & [`backend/app/dependencies/auth.py`](../backend/app/dependencies/auth.py)：JWT 载荷写入 `"tv"`，`get_current_user` 实时核对 `payload.get("tv") == user.token_version`，不一致即返 401。
  - [`backend/app/services/user_service.py`](../backend/app/services/user_service.py)：修改密码、管理员重置密码、管理员禁用账号或变更角色时均递增 `token_version`。
  - [`backend/app/services/auth_service.py`](../backend/app/services/auth_service.py)、[`backend/app/api/auth.py`](../backend/app/api/auth.py)、[`frontend/src/api/auth.js`](../frontend/src/api/auth.js)、[`frontend/src/layouts/Layout.vue`](../frontend/src/layouts/Layout.vue)：新增 `POST /api/auth/logout` 服务端吊销接口，前端退出登录时先调该接口再清本地缓存。
- **自动化验证**：`backend/tests/test_security_and_auth.py::test_jwt_revocation_on_logout_password_change_and_admin_reset`。

---

### 7. [初审验证缺口] 落盘可一键复现的 `pytest` 自动化回归测试套件
- **新增文件**：
  - [`backend/pytest.ini`](../backend/pytest.ini)
  - [`backend/tests/conftest.py`](../backend/tests/conftest.py)
  - [`backend/tests/test_security_and_auth.py`](../backend/tests/test_security_and_auth.py)
  - [`backend/tests/test_reservation_concurrency.py`](../backend/tests/test_reservation_concurrency.py)
  - [`backend/tests/test_agent_rag_sse.py`](../backend/tests/test_agent_rag_sse.py)
- **本机最近一次实测结果**：
  - `.\.venv\Scripts\pytest.exe -v` → **`8 passed in 9.83s`（0 warnings, 0 failures）**，全部直连真实 MySQL 5.7 与本地 ChromaDB/BGE 模型并在 `finally` 中自动清理测试数据。
  - `frontend` `npm run build` → **`✓ built in 526ms`（0 errors）**。

---

## 📌 二、有意识延后的 4 项生产运维扩展（当前单机教学/作品定位的边界说明）

以下 4 项初审建议完全合理，但在当前单机全栈作品阶段保持简洁设计，并在设计文档中明确了生产演进路径：
1. **初审 #8（Alembic 迁移 + 多 Worker 定时调度）**：当前为单进程教学/演示部署，生产多实例时将切 Alembic 版本化迁移，并将过期扫描拆为独立定时进程或基于 Redis 租约/数据库 `SKIP LOCKED` 执行。
2. **初审 #9（RAG 切片与评估集）**：当前 4 篇规章制度每篇仅 200~300 字，整篇建向量可保持条款上下文完整；后续文档扩充至千字以上时再引入分块策略与离线召回评估集。
3. **初审 #10（业务错误返回 HTTP 200 + 统一 `{code, message, data}`）**：沿用国内常见前后端统一拆包约定，后续接入 API 网关监控时可按需同步映射到对应 HTTP 4xx 状态码。
4. **初审 #11（限流与存储/AI 配额）**：公网部署前将在 Nginx 网关层 + `slowapi`/Redis 层统一增加登录、上传与 AI 令牌桶限流，以及多实例共享 Redis 的 `action_confirm_service`。

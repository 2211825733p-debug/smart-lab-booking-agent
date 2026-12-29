/**
 * Playwright 全栈 E2E 专用隔离库校验、所有权对账与事务级回收助手（frontend/e2e/db-helper.mjs）。
 *
 * 安全保证：
 * 1. 所有入口统一经 db-guard.mjs 校验 E2E_DATABASE_URL 与 E2E_DB_OWNER_TOKEN，
 *    禁止回退到任何默认本机数据库，也严禁连接不符合 lab_agent_e2e_* 白名单的既有库；
 * 2. 每次启动、对账和清理前核验 SELECT DATABASE() 与 e2e_isolation_meta 表所有权令牌；
 * 3. 查询业务断言一律走精确 remark = :exact_remark，禁止任何未转义 LIKE 子串扫描；
 * 4. 清理优先使用 HTTP 响应返回的精确 ID；仅当写入成功但响应丢失/登记前抛错时，
 *    才用「基线之后新行 + 本轮独立随机 run_nonce + 全部精确业务字段」交叉核对；
 *    任何无法证明归属的记录一律保留并抛错，绝不扩大删除集合；
 * 5. 删除在单一数据库事务内加锁复核、精确条件 DELETE、校验实际删除条数及回执级联结果。
 */
import { spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  ISOLATION_PURPOSE,
  hasExactNonceToken,
  hasExactRunIdToken,
  parseAndValidateDbUrl,
  sanitizeText,
  validateOwnerToken,
  validateRunId,
  validateRunNonce
} from './db-guard.mjs'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const BACKEND_DIR = path.resolve(__dirname, '..', '..', 'backend')

/** 无法无歧义证明记录归属本轮时的专用异常（触发时保留现场记录不删除）。 */
export class OwnershipAmbiguityError extends Error {
  constructor(message, details = {}) {
    super(message)
    this.name = 'OwnershipAmbiguityError'
    this.details = details
  }
}

/** 定位可用后端 Python 解释器（优先 E2E_PYTHON，其次 backend/.venv）。 */
function getPython() {
  if (process.env.E2E_PYTHON && fs.existsSync(process.env.E2E_PYTHON)) {
    return process.env.E2E_PYTHON
  }
  const win = path.join(BACKEND_DIR, '.venv', 'Scripts', 'python.exe')
  const nix = path.join(BACKEND_DIR, '.venv', 'bin', 'python')
  if (fs.existsSync(win)) return win
  if (fs.existsSync(nix)) return nix
  return process.platform === 'win32' ? 'python' : 'python3'
}

/** 读取并校验数据库连接目标与隔离库所有权令牌（无任何默认值回退）。 */
function getValidatedConfig(overrides = {}) {
  const rawDbUrl = overrides.dbUrl ?? process.env.E2E_DATABASE_URL
  const rawOwnerToken = overrides.ownerToken ?? process.env.E2E_DB_OWNER_TOKEN
  const dbInfo = parseAndValidateDbUrl(rawDbUrl)
  const ownerToken = validateOwnerToken(rawOwnerToken)
  return { ...dbInfo, ownerToken }
}

/** 通过子进程执行 Python SQLAlchemy 操作，并对所有异常输出做脱敏处理。 */
function runPy(code, payload, overrides = {}) {
  const cfg = getValidatedConfig(overrides)
  const res = spawnSync(getPython(), ['-c', code], {
    cwd: BACKEND_DIR,
    input: JSON.stringify({
      dbUrl: cfg.dbUrl,
      expectedDb: cfg.dbName,
      ownerToken: cfg.ownerToken,
      purpose: ISOLATION_PURPOSE,
      ...payload
    }),
    encoding: 'utf-8'
  })
  if (res.status !== 0) {
    const rawErr = res.stderr || res.stdout || ''
    throw new Error(
      `db-helper 执行失败 (target=${cfg.sanitizedTarget}, exit=${res.status}): ${sanitizeText(rawErr, [cfg.ownerToken])}`
    )
  }
  const out = (res.stdout || '').trim()
  try {
    return JSON.parse(out)
  } catch {
    throw new Error(
      `db-helper 返回非 JSON 输出 (target=${cfg.sanitizedTarget}): ${sanitizeText(out, [cfg.ownerToken])}`
    )
  }
}

/** Python 共用片段：在事务/连接内强核对真实库名与 e2e_isolation_meta 所有权元数据。 */
const PY_VERIFY_META_SNIPPET = `
def _verify_ownership(conn, expected_db, owner_token, purpose, allow_init_empty=False):
    actual_db = (conn.execute(text('SELECT DATABASE()')).scalar() or '').lower()
    if actual_db != expected_db.lower():
        raise RuntimeError(f'安全拦截：实际连接库名 {actual_db!r} 与预期 {expected_db!r} 不一致')
    meta_exists = int(conn.execute(text(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema = DATABASE() AND table_name = 'e2e_isolation_meta'"
    )).scalar() or 0)
    if meta_exists == 0:
        table_count = int(conn.execute(text(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE()"
        )).scalar() or 0)
        if table_count > 0:
            raise RuntimeError(
                f'安全拦截：数据库 {actual_db} 已存在 {table_count} 张表但缺少 e2e_isolation_meta 所有权标记，拒绝访问非专用库'
            )
        if not allow_init_empty:
            raise RuntimeError(
                f'安全拦截：数据库 {actual_db} 缺少 e2e_isolation_meta 所有权标记'
            )
        conn.execute(text(
            "CREATE TABLE e2e_isolation_meta ("
            "  id INT PRIMARY KEY,"
            "  db_name VARCHAR(64) NOT NULL,"
            "  owner_token VARCHAR(128) NOT NULL,"
            "  purpose VARCHAR(64) NOT NULL,"
            "  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        ))
        conn.execute(
            text(
                "INSERT INTO e2e_isolation_meta (id, db_name, owner_token, purpose) "
                "VALUES (1, :db_name, :owner_token, :purpose)"
            ),
            {'db_name': actual_db, 'owner_token': owner_token, 'purpose': purpose},
        )
        return {'initialized': True, 'db_name': actual_db}
    rows = conn.execute(
        text('SELECT id, db_name, owner_token, purpose FROM e2e_isolation_meta ORDER BY id')
    ).fetchall()
    if len(rows) != 1:
        raise RuntimeError(f'安全拦截：e2e_isolation_meta 行数异常（actual={len(rows)}）')
    _, meta_db, meta_token, meta_purpose = rows[0]
    if (meta_db or '').lower() != actual_db:
        raise RuntimeError(f'安全拦截：元数据 db_name={meta_db!r} 与实际库名 {actual_db!r} 不一致')
    if meta_purpose != purpose:
        raise RuntimeError(f'安全拦截：元数据 purpose={meta_purpose!r} 不匹配')
    if meta_token != owner_token:
        raise RuntimeError('安全拦截：e2e_isolation_meta 所有权令牌不匹配（已隐藏令牌值）')
    return {'initialized': False, 'db_name': actual_db}
`

/**
 * 核验目标数据库是否为本轮专用隔离库；仅当库完全为空且 allowInitEmpty=true 时初始化所有权元数据表。
 * @param {{ allowInitEmpty?: boolean, dbUrl?: string, ownerToken?: string }} [options]
 */
export function verifyAndEnsureIsolatedDb({ allowInitEmpty = false, dbUrl, ownerToken } = {}) {
  return runPy(
    `
import json, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
eng = create_engine(data['dbUrl'])
try:
    with eng.begin() as conn:
        res = _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], bool(data['allowInitEmpty']))
        print(json.dumps({'ok': True, **res}))
finally:
    eng.dispose()
`,
    { allowInitEmpty },
    { dbUrl, ownerToken }
  )
}

/** 采集写操作前的只读基线（最大预约 ID、已有 ID 列表及回执总数）。 */
export function captureReservationBaseline(overrides = {}) {
  return runPy(
    `
import json, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
eng = create_engine(data['dbUrl'])
try:
    with eng.connect() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        ids = [int(r[0]) for r in conn.execute(text('SELECT id FROM reservations ORDER BY id')).fetchall()]
        rcpt_cnt = int(conn.execute(text('SELECT COUNT(*) FROM ai_action_receipts')).scalar() or 0)
        print(json.dumps({'maxId': max(ids) if ids else 0, 'existingIds': ids, 'receiptCount': rcpt_cnt}))
finally:
    eng.dispose()
`,
    {},
    overrides
  )
}

/** 精确按完整 remark 相等条件查询预约记录（严禁未转义 LIKE 子串模糊扫描）。 */
export function queryReservationsExact(exactRemark, status = null, overrides = {}) {
  if (typeof exactRemark !== 'string' || !exactRemark.trim()) {
    throw new Error('queryReservationsExact 参数非法：exactRemark 不能为空')
  }
  return runPy(
    `
import json, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
eng = create_engine(data['dbUrl'])
try:
    with eng.connect() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        if data['status'] is None:
            rows = conn.execute(
                text(
                    'SELECT id, user_id, lab_id, date, start_time, end_time, status, remark, audit_remark '
                    'FROM reservations WHERE remark = :exact ORDER BY id'
                ),
                {'exact': data['exact']}
            ).fetchall()
        else:
            rows = conn.execute(
                text(
                    'SELECT id, user_id, lab_id, date, start_time, end_time, status, remark, audit_remark '
                    'FROM reservations WHERE remark = :exact AND status = :st ORDER BY id'
                ),
                {'exact': data['exact'], 'st': int(data['status'])}
            ).fetchall()
        out = [
            {
                'id': int(r[0]),
                'user_id': int(r[1]),
                'lab_id': int(r[2]),
                'date': r[3],
                'start_time': r[4],
                'end_time': r[5],
                'status': int(r[6]),
                'remark': r[7],
                'audit_remark': r[8],
            }
            for r in rows
        ]
        print(json.dumps({'count': len(out), 'rows': out}, ensure_ascii=False))
finally:
    eng.dispose()
`,
    { exact: exactRemark, status },
    overrides
  )
}

/** 只读统计指定预约 ID 集合关联的 ai_action_receipts 行数。 */
export function countReceiptsForReservations(reservationIds, overrides = {}) {
  if (!Array.isArray(reservationIds) || !reservationIds.length) return 0
  return runPy(
    `
import json, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
ids = sorted({int(i) for i in data['ids']})
eng = create_engine(data['dbUrl'])
try:
    with eng.connect() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        placeholders = ','.join(f':id{i}' for i in range(len(ids)))
        params = {f'id{i}': v for i, v in enumerate(ids)}
        cnt = conn.execute(
            text(f'SELECT COUNT(*) FROM ai_action_receipts WHERE reservation_id IN ({placeholders})'),
            params
        ).scalar()
        print(json.dumps({'count': int(cnt or 0)}))
finally:
    eng.dispose()
`,
    { ids: reservationIds },
    overrides
  ).count
}

/**
 * 纯函数：从「创建前基线之后的候选行集合」中严格筛出可证明归属本轮的预约记录。
 * 该函数不连接数据库，可直接被单元测试覆盖前缀重叠、通配符、同编号不同随机标识及歧义拒删等场景。
 *
 * 归属判定规则：
 * 1. knownRecords（响应返回并已登记的精确 ID）：必须在候选行中找到同 ID，且精确核对 nonce 与全部业务字段；
 * 2. 未登记新行（写成功但响应丢失或登记前抛错）：必须同时满足：
 *    - id > baselineMaxId 且不在 baselineIds 中；
 *    - 备注包含精确的本轮随机令牌 nonce=<runNonce>；
 *    - 与某条预先登记的 intent 在 remark/lab_id/date/start_time/end_time（及可选 user_id）上完全一致；
 *    - 单条 intent 最多只能匹配 1 行，若匹配多行或出现携带本轮标记但字段不符的行，一律归入 ambiguousRows。
 */
export function selectOwnedCandidatesFromRows({
  rows,
  runId,
  runNonce,
  baselineMaxId = 0,
  baselineIds = [],
  knownRecords = [],
  intents = []
}) {
  const safeRunId = validateRunId(runId)
  const safeNonce = validateRunNonce(runNonce, safeRunId)
  const baseSet = new Set((baselineIds || []).map((x) => Number(x)))
  const rowById = new Map((rows || []).map((r) => [Number(r.id), r]))

  const verifiedMap = new Map()
  const ambiguousRows = []
  const missingKnown = []

  // 第一步：核验已从 HTTP 响应登记的精确 ID
  for (const rec of knownRecords || []) {
    const id = Number(rec.id)
    const row = rowById.get(id)
    if (!row) {
      missingKnown.push(rec)
      continue
    }
    const matches =
      !baseSet.has(id) &&
      hasExactNonceToken(row.remark, safeNonce) &&
      row.remark === rec.remark &&
      Number(row.lab_id) === Number(rec.lab_id) &&
      row.date === rec.date &&
      row.start_time === rec.start_time &&
      row.end_time === rec.end_time &&
      (rec.user_id == null || Number(row.user_id) === Number(rec.user_id))
    if (!matches) {
      ambiguousRows.push({ reason: 'known_record_field_mismatch', row })
      continue
    }
    verifiedMap.set(id, {
      id: Number(row.id),
      user_id: Number(row.user_id),
      lab_id: Number(row.lab_id),
      date: row.date,
      start_time: row.start_time,
      end_time: row.end_time,
      remark: row.remark,
      source: 'known_id'
    })
  }

  // 第二步：筛选基线之后产生、尚未登记但携带本轮标记的新行，与精确业务 intent 交叉核对
  const intentList = intents || []
  const matchedByIntent = new Map()

  for (const row of rows || []) {
    const id = Number(row.id)
    if (baseSet.has(id) || verifiedMap.has(id)) continue
    if (id <= Number(baselineMaxId)) continue

    const hasNonce = hasExactNonceToken(row.remark, safeNonce)
    const hasRunTok = hasExactRunIdToken(row.remark, safeRunId)
    if (!hasNonce && !hasRunTok) continue

    // 即使携带相同的可读 run_id，只要 nonce 不匹配也绝不能当作本轮记录
    if (!hasNonce) {
      ambiguousRows.push({ reason: 'run_id_matches_but_nonce_differs', row })
      continue
    }

    const matchingIdx = []
    for (let i = 0; i < intentList.length; i += 1) {
      const intent = intentList[i]
      if (
        row.remark === intent.exactRemark &&
        Number(row.lab_id) === Number(intent.labId) &&
        row.date === intent.date &&
        row.start_time === intent.startTime &&
        row.end_time === intent.endTime &&
        (intent.userId == null || Number(row.user_id) === Number(intent.userId))
      ) {
        matchingIdx.push(i)
      }
    }

    if (matchingIdx.length !== 1) {
      ambiguousRows.push({
        reason: matchingIdx.length === 0 ? 'nonce_matches_but_no_exact_intent' : 'multiple_intents_matched',
        row
      })
      continue
    }

    const idx = matchingIdx[0]
    if (!matchedByIntent.has(idx)) matchedByIntent.set(idx, [])
    matchedByIntent.get(idx).push(row)
  }

  for (const [idx, matchedRows] of matchedByIntent.entries()) {
    const intent = intentList[idx]
    // 单次写操作意图中若已经通过响应登记了记录，再多出一行说明可能发生异常重复写入，必须保留人工排查
    const alreadyKnownForIntent = [...verifiedMap.values()].some(
      (v) =>
        v.remark === intent.exactRemark &&
        v.lab_id === Number(intent.labId) &&
        v.date === intent.date &&
        v.start_time === intent.startTime &&
        v.end_time === intent.endTime
    )
    if (matchedRows.length === 1 && !alreadyKnownForIntent) {
      const row = matchedRows[0]
      verifiedMap.set(Number(row.id), {
        id: Number(row.id),
        user_id: Number(row.user_id),
        lab_id: Number(row.lab_id),
        date: row.date,
        start_time: row.start_time,
        end_time: row.end_time,
        remark: row.remark,
        source: 'reconciled_by_baseline_nonce_and_fields'
      })
    } else {
      for (const row of matchedRows) {
        ambiguousRows.push({
          reason: alreadyKnownForIntent ? 'duplicate_row_for_known_intent' : 'multiple_rows_for_single_intent',
          row
        })
      }
    }
  }

  const verifiedRecords = [...verifiedMap.values()].sort((a, b) => a.id - b.id)
  return { verifiedRecords, ambiguousRows, missingKnown }
}

/**
 * 读取基线之后的预约行并与已登记记录/业务意图交叉核对，严格证明每条待删记录的所有权。
 * 若存在归属不明的记录，不会将其加入删除集合，而是抛出 OwnershipAmbiguityError。
 */
export function reconcileOwnedReservations(
  { runId, runNonce, baselineMaxId = 0, baselineIds = [], knownRecords = [], intents = [] },
  overrides = {}
) {
  const safeRunId = validateRunId(runId)
  const safeNonce = validateRunNonce(runNonce, safeRunId)
  const knownIds = [...new Set((knownRecords || []).map((r) => Number(r.id)).filter((n) => Number.isInteger(n) && n > 0))]

  const fetched = runPy(
    `
import json, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
eng = create_engine(data['dbUrl'])
try:
    with eng.connect() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        known_ids = [int(x) for x in data['knownIds']]
        base_max = int(data['baselineMaxId'])
        if known_ids:
            ph = ','.join(f':kid{i}' for i in range(len(known_ids)))
            params = {f'kid{i}': v for i, v in enumerate(known_ids)}
            params['bmax'] = base_max
            sql = (
                'SELECT id, user_id, lab_id, date, start_time, end_time, status, remark '
                f'FROM reservations WHERE id > :bmax OR id IN ({ph}) ORDER BY id'
            )
        else:
            params = {'bmax': base_max}
            sql = (
                'SELECT id, user_id, lab_id, date, start_time, end_time, status, remark '
                'FROM reservations WHERE id > :bmax ORDER BY id'
            )
        rows = conn.execute(text(sql), params).fetchall()
        out = [
            {
                'id': int(r[0]),
                'user_id': int(r[1]),
                'lab_id': int(r[2]),
                'date': r[3],
                'start_time': r[4],
                'end_time': r[5],
                'status': int(r[6]),
                'remark': r[7],
            }
            for r in rows
        ]
        print(json.dumps({'rows': out}, ensure_ascii=False))
finally:
    eng.dispose()
`,
    { baselineMaxId, knownIds },
    overrides
  )

  const result = selectOwnedCandidatesFromRows({
    rows: fetched.rows,
    runId: safeRunId,
    runNonce: safeNonce,
    baselineMaxId,
    baselineIds,
    knownRecords,
    intents
  })
  return result
}

/**
 * 在单一事务内锁行复核并精确删除已验证归属的预约记录，同时核验实际删除数与回执级联删除数。
 * 任一校验失败都会自动回滚事务并抛错，绝不部分误删。
 */
export function cleanupOwnedReservations({ runId, runNonce, verifiedRecords }, overrides = {}) {
  const safeRunId = validateRunId(runId)
  const safeNonce = validateRunNonce(runNonce, safeRunId)
  if (!Array.isArray(verifiedRecords) || verifiedRecords.length === 0) {
    return {
      deletedReservations: 0,
      expectedReservations: 0,
      cascadedReceipts: 0,
      totalReceiptsBefore: null,
      totalReceiptsAfter: null
    }
  }

  return runPy(
    `
import json, re, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
run_nonce = data['runNonce'].lower()
targets = data['targets']
ids = sorted({int(t['id']) for t in targets})
if len(ids) != len(targets):
    raise RuntimeError('待删预约列表存在重复 ID，拒绝执行')
nonce_pat = re.compile(r'\\[e2e_run=[A-Za-z0-9-]+;nonce=([a-f0-9]+)(?:;tag=[A-Za-z0-9-]+)?\\]', re.I)

eng = create_engine(data['dbUrl'])
try:
    with eng.begin() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        ph = ','.join(f':id{i}' for i in range(len(ids)))
        id_params = {f'id{i}': v for i, v in enumerate(ids)}

        # 事务内加锁读取目标记录，逐条比对精确业务字段与本轮随机标识
        locked = conn.execute(
            text(
                'SELECT id, user_id, lab_id, date, start_time, end_time, remark '
                f'FROM reservations WHERE id IN ({ph}) FOR UPDATE'
            ),
            id_params
        ).fetchall()
        locked_map = {int(r[0]): r for r in locked}
        if len(locked_map) != len(targets):
            raise RuntimeError(
                f'待删预约数量与库内锁行数量不符（expected={len(targets)}, found={len(locked_map)}），已回滚'
            )
        for t in targets:
            row = locked_map[int(t['id'])]
            m = nonce_pat.search(row[6] or '')
            if not m or m.group(1).lower() != run_nonce:
                raise RuntimeError(f'记录 #{t["id"]} 缺少本轮随机标识，已回滚')
            if (
                int(row[1]) != int(t['user_id'])
                or int(row[2]) != int(t['lab_id'])
                or row[3] != t['date']
                or row[4] != t['start_time']
                or row[5] != t['end_time']
                or row[6] != t['remark']
            ):
                raise RuntimeError(f'记录 #{t["id"]} 业务字段与核验快照不一致，已回滚')

        # 记录删除前关联回执数与全表回执总数，用于验证级联结果不越界
        total_receipts_before = int(conn.execute(text('SELECT COUNT(*) FROM ai_action_receipts')).scalar() or 0)
        linked_receipts_before = int(conn.execute(
            text(f'SELECT COUNT(*) FROM ai_action_receipts WHERE reservation_id IN ({ph})'),
            id_params
        ).scalar() or 0)

        # 按精确 ID + 全部核心业务字段逐条删除并累计实际删除行数
        deleted_total = 0
        for t in targets:
            res = conn.execute(
                text(
                    'DELETE FROM reservations '
                    'WHERE id = :id AND user_id = :user_id AND lab_id = :lab_id '
                    'AND date = :date AND start_time = :start_time AND end_time = :end_time '
                    'AND remark = :remark'
                ),
                {
                    'id': int(t['id']),
                    'user_id': int(t['user_id']),
                    'lab_id': int(t['lab_id']),
                    'date': t['date'],
                    'start_time': t['start_time'],
                    'end_time': t['end_time'],
                    'remark': t['remark'],
                }
            )
            deleted_total += int(res.rowcount or 0)
        if deleted_total != len(targets):
            raise RuntimeError(
                f'事务内实际删除预约数不符（expected={len(targets)}, deleted={deleted_total}），已回滚'
            )

        # 验证关联回执已精确级联删除，且全表其他旧回执未被波及
        remaining_linked = int(conn.execute(
            text(f'SELECT COUNT(*) FROM ai_action_receipts WHERE reservation_id IN ({ph})'),
            id_params
        ).scalar() or 0)
        total_receipts_after = int(conn.execute(text('SELECT COUNT(*) FROM ai_action_receipts')).scalar() or 0)
        expected_after = total_receipts_before - linked_receipts_before
        if remaining_linked != 0 or total_receipts_after != expected_after:
            raise RuntimeError(
                f'回执级联校验异常（remaining_linked={remaining_linked}, total_before={total_receipts_before}, '
                f'linked_before={linked_receipts_before}, total_after={total_receipts_after}），已回滚'
            )

        print(json.dumps({
            'deletedReservations': deleted_total,
            'expectedReservations': len(targets),
            'cascadedReceipts': linked_receipts_before,
            'totalReceiptsBefore': total_receipts_before,
            'totalReceiptsAfter': total_receipts_after,
        }))
finally:
    eng.dispose()
`,
    { runNonce: safeNonce, targets: verifiedRecords },
    overrides
  )
}

/**
 * 统计隔离库内精确包含本轮随机标识令牌的残留预约数（仅用于只读验收核对，不用于扩大删除范围）。
 */
export function countResidualByNonce(runNonce, overrides = {}) {
  const safeNonce = validateRunNonce(runNonce)
  return runPy(
    `
import json, re, sys
from sqlalchemy import create_engine, text
data = json.load(sys.stdin)
${PY_VERIFY_META_SNIPPET}
pat = re.compile(r'\\[e2e_run=[A-Za-z0-9-]+;nonce=([a-f0-9]+)(?:;tag=[A-Za-z0-9-]+)?\\]', re.I)
target = data['runNonce'].lower()
eng = create_engine(data['dbUrl'])
try:
    with eng.connect() as conn:
        _verify_ownership(conn, data['expectedDb'], data['ownerToken'], data['purpose'], False)
        rows = conn.execute(text('SELECT id, remark FROM reservations ORDER BY id')).fetchall()
        matched_ids = []
        for rid, rem in rows:
            m = pat.search(rem or '')
            if m and m.group(1).lower() == target:
                matched_ids.append(int(rid))
        print(json.dumps({'count': len(matched_ids), 'ids': matched_ids}))
finally:
    eng.dispose()
`,
    { runNonce: safeNonce },
    overrides
  )
}

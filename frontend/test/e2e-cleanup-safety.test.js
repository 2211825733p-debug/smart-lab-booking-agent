/**
 * 全栈 E2E 隔离校验与所有权清理纯单元测试（frontend/test/e2e-cleanup-safety.test.js）。
 * 不依赖真实 MySQL，覆盖：配置缺失/非法、凭据脱敏、库名白名单、通配符 run_id、
 * 前缀重叠、备注包含本轮编号、同编号不同随机标识及归属不明拒删。
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  buildOwnedRemark,
  generateRunNonce,
  parseAndValidateDbUrl,
  sanitizeText,
  validateOwnerToken,
  validateRunId,
  validateRunNonce
} from '../e2e/db-guard.mjs'
import { selectOwnedCandidatesFromRows } from '../e2e/db-helper.mjs'

test('parseAndValidateDbUrl rejects missing, non-loopback, and non-isolated DBs without leaking raw credentials', () => {
  // 缺失时严禁回退任何默认本机库
  assert.throws(() => parseAndValidateDbUrl(''), /禁止回退/)
  assert.throws(() => parseAndValidateDbUrl(undefined), /禁止回退/)

  // 格式非法时报错绝不拼接原始连接串（含口令）
  const badUrl = 'mysql+pymysql://secretuser:SuperSecretPass99@[bad-host]/lab_agent_e2e_ok'
  assert.throws(
    () => parseAndValidateDbUrl(badUrl),
    (err) => !err.message.includes('SuperSecretPass99') && !err.message.includes('secretuser')
  )

  // 非回环主机必须拦截
  assert.throws(
    () => parseAndValidateDbUrl('mysql+pymysql://u:p@192.168.1.10:3306/lab_agent_e2e_demo'),
    /本机回环/
  )

  // 白名单拦截：不仅排除 lab_agent，也拦截 lab_agent_test、mysql、任意既有库
  for (const name of ['lab_agent', 'lab_agent_test', 'mysql', 'lab_agent_prod', 'custom_db', 'lab_agent_e2e_']) {
    assert.throws(
      () => parseAndValidateDbUrl(`mysql+pymysql://u:p@127.0.0.1:3306/${name}`),
      /白名单/,
      `应当拒绝数据库名 ${name}`
    )
  }

  // 合法专用隔离库允许通过，且 sanitizedTarget 不含凭据
  const ok = parseAndValidateDbUrl('mysql+pymysql://root:hiddenpass@127.0.0.1:3306/lab_agent_e2e_p11_unit')
  assert.equal(ok.dbName, 'lab_agent_e2e_p11_unit')
  assert.equal(ok.sanitizedTarget, '127.0.0.1:3306/lab_agent_e2e_p11_unit')
  assert.ok(!ok.sanitizedTarget.includes('hiddenpass'))
})

test('sanitizeText masks database URLs, redis passwords and explicit tokens', () => {
  const raw =
    'conn=mysql+pymysql://admin:Pass123!@127.0.0.1:3306/lab_agent_e2e_a redis://:RedisSecret@127.0.0.1:16399/0 owner_token=myOwnerToken1234'
  const clean = sanitizeText(raw, ['myOwnerToken1234'])
  assert.ok(!clean.includes('Pass123!'))
  assert.ok(!clean.includes('RedisSecret'))
  assert.ok(!clean.includes('myOwnerToken1234'))
  assert.ok(clean.includes('mysql+pymysql://***@127.0.0.1:3306/lab_agent_e2e_a'))
  assert.ok(clean.includes('redis://***@127.0.0.1:16399/0'))
})

test('validateRunId, validateRunNonce and validateOwnerToken reject wildcards and conflated identifiers', () => {
  for (const bad of ['', 'p1', 'p10%', 'p10_r1', 'p10*', 'a\\b', 'run id', "p10'r1"]) {
    assert.throws(() => validateRunId(bad), /E2E_RUN_ID/)
  }
  assert.equal(validateRunId('p10-r1'), 'p10-r1')

  const nonce = generateRunNonce()
  assert.equal(validateRunNonce(nonce, 'p10-r1'), nonce)
  assert.throws(() => validateRunNonce('short', 'p10-r1'), /E2E_RUN_NONCE/)
  assert.throws(() => validateRunNonce('abcdef0123456789', 'abcdef0123456789'), /不得与可读/)

  assert.throws(() => validateOwnerToken('short'), /E2E_DB_OWNER_TOKEN/)
  assert.equal(validateOwnerToken('valid_owner_token_123'), 'valid_owner_token_123')
})

test('selectOwnedCandidatesFromRows isolates prefix overlaps, old mentions, same run_id diff nonce and preserves ambiguous rows', () => {
  const runId = 'p10-r1'
  const nonce = '111122223333444455556666'
  const otherNonce = 'aaaabbbbccccddddeeeeffff'

  const currentRemark = buildOwnedRemark('E2E-手动预约幂等', runId, nonce, 'manual-ui')
  const sameRunDiffNonceRemark = buildOwnedRemark('E2E-手动预约幂等', runId, otherNonce, 'manual-ui')

  const rows = [
    // 基线前旧数据（前缀重叠、备注包含 run_id、同编号不同 nonce、通配符）
    { id: 1, user_id: 2, lab_id: 3, date: '2027-01-19', start_time: '09:00', end_time: '10:00', remark: 'E2E-手动预约幂等-p10-r10' },
    { id: 2, user_id: 2, lab_id: 3, date: '2027-01-19', start_time: '10:00', end_time: '11:00', remark: '历史人工预约：备注引用了 p10-r1 数据' },
    { id: 3, user_id: 2, lab_id: 3, date: '2027-01-19', start_time: '11:00', end_time: '12:00', remark: sameRunDiffNonceRemark },
    { id: 4, user_id: 2, lab_id: 3, date: '2027-01-19', start_time: '13:00', end_time: '14:00', remark: 'E2E确认测试-p10-r1X' },
    // 本轮已登记精确 ID 的记录
    { id: 10, user_id: 2, lab_id: 3, date: '2027-01-20', start_time: '09:00', end_time: '10:00', remark: currentRemark },
    // 基线之后新产生、响应丢失但完全匹配本轮 nonce + intent 的记录
    { id: 11, user_id: 2, lab_id: 3, date: '2027-01-20', start_time: '10:00', end_time: '11:00', remark: buildOwnedRemark('E2E确认测试', runId, nonce, 'auto') },
    // 基线之后新产生、同 run_id 但不同 nonce 的记录 -> 绝不可删，归入 ambiguousRows
    { id: 12, user_id: 2, lab_id: 3, date: '2027-01-20', start_time: '11:00', end_time: '12:00', remark: sameRunDiffNonceRemark },
    // 基线之后新产生、虽然 nonce 匹配但业务时段与 intent 不符 -> 绝不可删，归入 ambiguousRows
    { id: 13, user_id: 2, lab_id: 3, date: '2027-01-20', start_time: '15:00', end_time: '16:00', remark: buildOwnedRemark('E2E确认测试', runId, nonce, 'manual') }
  ]

  const res = selectOwnedCandidatesFromRows({
    rows,
    runId,
    runNonce: nonce,
    baselineMaxId: 4,
    baselineIds: [1, 2, 3, 4],
    knownRecords: [
      { id: 10, user_id: 2, lab_id: 3, date: '2027-01-20', start_time: '09:00', end_time: '10:00', remark: currentRemark }
    ],
    intents: [
      { labId: 3, date: '2027-01-20', startTime: '10:00', endTime: '11:00', exactRemark: buildOwnedRemark('E2E确认测试', runId, nonce, 'auto') },
      { labId: 3, date: '2027-01-20', startTime: '11:00', endTime: '12:00', exactRemark: buildOwnedRemark('E2E确认测试', runId, nonce, 'manual') }
    ]
  })

  // 严格只选中精确匹配本轮归属的 #10 与 #11
  assert.deepEqual(
    res.verifiedRecords.map((r) => r.id),
    [10, 11]
  )
  // 旧数据 #1-#4 完全未进入任何删除集合；#12 与 #13 被安全隔离为 ambiguousRows
  assert.deepEqual(
    res.ambiguousRows.map((x) => x.row.id).sort((a, b) => a - b),
    [12, 13]
  )
})

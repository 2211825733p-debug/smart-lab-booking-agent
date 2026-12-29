/**
 * 全栈 E2E 进程强制退出（Hard Kill）后的日志恢复清理脚本（frontend/e2e/recover-cleanup.mjs）。
 *
 * 使用场景：
 * 当 Playwright / Node 进程被操作系统强杀（如 taskkill /F 或 SIGKILL），afterEach 钩子不会执行。
 * 通过预先落盘的本轮所有权日志（JSON journal），重新执行：
 * 1) 隔离库所有权核验；
 * 2) 基线 + 本轮随机 run_nonce + 精确业务字段交叉对账；
 * 3) 归属不明记录保留并报错；
 * 4) 单事务精确删除本轮预约并验证回执级联结果与 0 残留。
 *
 * 用法：
 *   node frontend/e2e/recover-cleanup.mjs <journalPath>
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import {
  OwnershipAmbiguityError,
  cleanupOwnedReservations,
  countResidualByNonce,
  reconcileOwnedReservations
} from './db-helper.mjs'
import { sanitizeText } from './db-guard.mjs'

/**
 * 基于所有权日志执行一次完整的恢复清理。
 * @param {string} journalPath 本轮所有权日志 JSON 路径
 * @param {{ dbUrl?: string, ownerToken?: string }} [overrides]
 */
export function recoverFromJournal(journalPath, overrides = {}) {
  const absPath = path.resolve(journalPath)
  if (!fs.existsSync(absPath)) {
    throw new Error(`未找到所有权日志文件：${absPath}`)
  }
  const journal = JSON.parse(fs.readFileSync(absPath, 'utf-8'))
  const { runId, runNonce, baselineMaxId = 0, baselineIds = [], knownRecords = [], intents = [] } = journal

  const reconciled = reconcileOwnedReservations(
    { runId, runNonce, baselineMaxId, baselineIds, knownRecords, intents },
    overrides
  )
  // 若存在归属不明记录，坚决保留并报错，绝不盲删
  if (reconciled.ambiguousRows.length > 0) {
    throw new OwnershipAmbiguityError(
      `恢复清理检测到 ${reconciled.ambiguousRows.length} 条归属不明记录，已全部保留`,
      { ambiguousIds: reconciled.ambiguousRows.map((x) => x.row?.id) }
    )
  }

  const cleanupSummary = cleanupOwnedReservations(
    { runId, runNonce, verifiedRecords: reconciled.verifiedRecords },
    overrides
  )
  const residual = countResidualByNonce(runNonce, overrides)
  if (residual.count !== 0) {
    throw new Error(`恢复清理后仍检测到 ${residual.count} 条本轮残留记录：${JSON.stringify(residual.ids)}`)
  }
  return {
    ok: true,
    runId,
    reconciledCount: reconciled.verifiedRecords.length,
    ...cleanupSummary,
    residualCount: residual.count
  }
}

// 作为 CLI 直接执行时输出结果并传递退出码
const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)
if (isMain) {
  const journalArg = process.argv[2]
  if (!journalArg) {
    console.error('用法：node frontend/e2e/recover-cleanup.mjs <journalPath>')
    process.exit(1)
  }
  try {
    const summary = recoverFromJournal(journalArg)
    console.log(JSON.stringify(summary))
    process.exit(0)
  } catch (err) {
    console.error(`[recover-cleanup] FAILED: ${sanitizeText(err?.message || err)}`)
    process.exit(1)
  }
}

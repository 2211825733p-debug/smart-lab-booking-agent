/**
 * GitHub Pages 纯前端演示版 E2E 验收（桌面 1440×900 + 手机 390×844）
 * 严格核验：
 * 1. 子路径 /smart-lab-booking-agent/ 下静态资源 200 加载与刷新不 404；
 * 2. 零 /api/ 后端网络请求（纯浏览器本地规则模拟）；
 * 3. 一键体验学生端、模拟 AI 生成确认卡交互与重置；
 * 4. 零未捕获控制台错误与 pageerror。
 */
import fs from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'

const SCREENSHOT_DIR = path.resolve(process.env.E2E_SCREENSHOT_DIR || 'e2e-artifacts/screenshots')
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })

test('demo bundle works offline under GitHub Pages base path with zero /api requests', async ({ page }, testInfo) => {
  const apiHits = []
  const failedAssets = []
  const errors = []

  page.on('request', (req) => {
    if (req.url().includes('/api/')) apiHits.push(req.url())
  })
  page.on('response', (resp) => {
    if (resp.status() >= 400 && !resp.url().includes('favicon')) {
      failedAssets.push(`${resp.status()} ${resp.url()}`)
    }
  })
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`))
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      errors.push(`console.error: ${msg.text()}`)
    }
  })

  await page.goto('./')
  await expect(page.getByRole('button', { name: '一键体验学生端' })).toBeVisible()
  await page.getByRole('button', { name: '一键体验学生端' }).click()
  await page.waitForURL(/#\/manager\/home/)

  // 刷新页面确保 Hash 路由不出现 404
  await page.reload()
  await expect(page).toHaveURL(/#\/manager\/home/)

  const isMobile = testInfo.project.name.includes('mobile')
  if (isMobile) {
    await page.getByRole('button', { name: '展开导航菜单' }).click()
    await page.locator('.el-drawer').getByRole('menuitem', { name: 'AI 智能助手' }).click()
  } else {
    await page.getByRole('menuitem', { name: 'AI 智能助手' }).click()
  }
  await page.waitForURL(/#\/manager\/ai-chat/)
  await expect(page.getByText(/演示模式 · 本地规则/)).toBeVisible()

  await page.getByRole('button', { name: /化学实验室周末开不开门/ }).click()
  const answer = page.locator('.assistant-bubble').last()
  await expect(answer.locator('.markdown-body')).toContainText('周末不开放')
  await expect(answer.locator('.doc-sources')).toContainText('演示依据')
  await expect(answer.locator('.doc-name')).toHaveText(['安全规范', '开放时间'])
  await expect(answer.locator('.confirm-cards')).toHaveCount(0)
  await expect(answer.locator('.is-streaming')).toHaveCount(0)
  await page.reload()
  await expect(answer.locator('.doc-name')).toHaveText(['安全规范', '开放时间'])

  await page.screenshot({
    path: path.join(SCREENSHOT_DIR, `${testInfo.project.name}-demo-chat.png`),
    fullPage: false
  })

  const input = page.getByPlaceholder(/输入你的问题/)
  for (const [prompt, expected] of [
    ['我不想取消预约 #1', '没有发起取消'],
    ['明天 09:00-10:00 的物理实验室能预约吗？', '所选时段目前可约'],
    ['改成十一点到中午十二点，还是只查空档。', '物理实验室 11:00–12:00']
  ]) {
    await input.fill(prompt)
    await input.press('Enter')
    await expect(answer.locator('.markdown-body')).toContainText(expected)
    await expect(input).toBeEnabled()
    await expect(page.locator('.confirm-cards')).toHaveCount(0)
  }
  await input.fill('请帮我取消预约 #1')
  await input.press('Enter')
  await expect(answer.locator('.confirm-cards')).toContainText('确认取消预约 #1')

  expect(apiHits, `不应出现真实 /api/ 请求: ${apiHits.join(', ')}`).toEqual([])
  expect(failedAssets, `静态资源加载失败: ${failedAssets.join(', ')}`).toEqual([])
  expect(errors, errors.join('\n')).toEqual([])
})

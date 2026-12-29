/**
 * 全栈移动端响应式验收测试（手机 390×844）
 */
import fs from 'node:fs'
import path from 'node:path'
import { expect, test } from '@playwright/test'

const SCREENSHOT_DIR = path.resolve(process.env.E2E_SCREENSHOT_DIR || 'e2e-artifacts/screenshots')
fs.mkdirSync(SCREENSHOT_DIR, { recursive: true })

test('mobile drawer navigation, lab booking dialog scrolling, and AI chat layout', async ({ page }) => {
  const errors = []
  page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`))

  await page.goto('/login')
  await page.getByPlaceholder(/请输入账号/).fill('student')
  await page.getByPlaceholder(/请输入密码/).fill('123456')
  await page.getByRole('button', { name: /登\s*录/ }).click()
  await page.waitForURL(/\/manager\/home/)

  // 打开移动端抽屉导航
  const menuBtn = page.getByRole('button', { name: '展开导航菜单' })
  await expect(menuBtn).toBeVisible()
  await menuBtn.click()
  await expect(page.locator('.el-drawer')).toBeVisible()
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'mobile-drawer.png'), fullPage: false })

  await page.locator('.el-drawer').getByRole('menuitem', { name: '实验室列表' }).click()
  await page.waitForURL(/\/manager\/lablist/)
  await page.locator('.el-row .el-card').filter({ hasText: '物理实验室' }).first().getByRole('button', { name: '预约实验室' }).click()
  const dialog = page.locator('.el-dialog').filter({ hasText: '预约实验室' })
  await expect(dialog).toBeVisible()
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'mobile-reserve-dialog.png'), fullPage: false })
  await dialog.getByRole('button', { name: '取消' }).click()

  await menuBtn.click()
  await page.locator('.el-drawer').getByRole('menuitem', { name: 'AI 智能助手' }).click()
  await page.waitForURL(/\/manager\/ai-chat/)
  await expect(page.getByText(/今日剩余/)).toBeVisible()
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'mobile-ai-chat.png'), fullPage: false })

  expect(errors, errors.join('\n')).toEqual([])
})

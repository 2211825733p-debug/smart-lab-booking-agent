/**
 * Playwright 端到端测试配置（桌面 1440×900 & 手机 390×844）
 * 说明：
 * - Windows 默认复用宿主机已安装的 Chrome/Edge（channel），避免往 C 盘下载浏览器内核；
 * - Linux CI 或无系统浏览器时自动使用 Playwright 自带 Chromium；也可通过 PLAYWRIGHT_CHANNEL 覆盖；
 * - 支持通过 PLAYWRIGHT_JSON_OUTPUT 指定每轮独立的报告文件，避免连续复跑互相覆盖。
 */
import fs from 'node:fs'
import { defineConfig } from '@playwright/test'

const hasChrome =
  process.platform === 'win32' &&
  fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe')
const hasEdge =
  process.platform === 'win32' &&
  fs.existsSync('C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe')

// 显式传 PLAYWRIGHT_CHANNEL='' 可强制使用内置 Chromium
const browserChannel =
  process.env.PLAYWRIGHT_CHANNEL !== undefined
    ? process.env.PLAYWRIGHT_CHANNEL || undefined
    : hasChrome
      ? 'chrome'
      : hasEdge
        ? 'msedge'
        : undefined

const jsonOutput =
  process.env.PLAYWRIGHT_JSON_OUTPUT || './e2e-artifacts/playwright-results.json'

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  outputDir: process.env.PLAYWRIGHT_OUTPUT_DIR || './e2e-artifacts/test-results',
  reporter: [['list'], ['json', { outputFile: jsonOutput }]],
  use: {
    channel: browserChannel,
    headless: true,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off'
  },
  projects: [
    {
      name: 'fullstack-desktop',
      testMatch: /fullstack\.spec\.js/,
      use: {
        baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:15173',
        viewport: { width: 1440, height: 900 }
      }
    },
    {
      name: 'fullstack-mobile',
      testMatch: /fullstack-mobile\.spec\.js/,
      use: {
        baseURL: process.env.E2E_BASE_URL || 'http://127.0.0.1:15173',
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true
      }
    },
    {
      name: 'demo-desktop',
      testMatch: /demo\.spec\.js/,
      use: {
        baseURL: process.env.E2E_DEMO_URL || 'http://127.0.0.1:15174/smart-lab-booking-agent/',
        viewport: { width: 1440, height: 900 }
      }
    },
    {
      name: 'demo-mobile',
      testMatch: /demo\.spec\.js/,
      use: {
        baseURL: process.env.E2E_DEMO_URL || 'http://127.0.0.1:15174/smart-lab-booking-agent/',
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true
      }
    }
  ]
})

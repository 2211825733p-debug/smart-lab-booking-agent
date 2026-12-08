/**
 * Markdown 安全渲染工具（第 21 章 · marked + DOMPurify 防 XSS 安全考点！）
 *
 * 为什么要先 marked 解析、再经过 DOMPurify 净化，绝不能直接 v-html="marked.parse(text)"？
 * - 大模型回复（或被间接提示词注入污染的回复）里可能包含恶意 HTML，例如：
 *   `<img src=x onerror="alert(localStorage.getItem('lab_token'))">` 或 `<script>...</script>`
 * - Vue 的 `v-html` 会把 HTML 原样插进网页并执行内联事件！一旦被 XSS 攻击，攻击者就能直接偷走
 *   `localStorage` 里的 JWT Token！
 * - 经过 `DOMPurify.sanitize(...)` 过滤后，所有 `<script>`、`onerror`、`javascript:` 伪协议都会被彻底扒光，
 *   只留下安全的排版标签（标题、列表、加粗、表格、代码块等）。
 */
import DOMPurify from 'dompurify'
import { marked } from 'marked'

// 配置 marked：支持 GitHub 风格表格/删除线（gfm）与单回车自动换行（breaks）
marked.setOptions({
  gfm: true,
  breaks: true
})

/**
 * 将 Markdown 文本安全地转换为可供 Vue v-html 渲染的干净 HTML 字符串
 * @param {string} rawText 原始 Markdown 文本
 * @returns {string} 经 DOMPurify 净化后的安全 HTML
 */
export function renderMarkdown(rawText) {
  if (!rawText) return ''
  // 1. 先由 marked 把 Markdown 语法转为 HTML 字符串
  const dirtyHtml = marked.parse(String(rawText))
  // 2. 再由 DOMPurify 彻底清洗危险标签与属性（防御 XSS 攻击）
  return DOMPurify.sanitize(dirtyHtml, {
    // 禁止表单、iframe、script 等高危标签，保留常规排版标签
    FORBID_TAGS: ['style', 'script', 'iframe', 'object', 'embed', 'form'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover']
  })
}

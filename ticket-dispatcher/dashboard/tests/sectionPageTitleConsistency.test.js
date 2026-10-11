import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test, after } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = path => readFileSync(resolve(root, path), 'utf8')
const server = await createServer({ root, configFile: false, plugins: [vue()], server: { middlewareMode: true }, appType: 'custom' })
after(() => server.close())
const { default: PageHeader } = await server.ssrLoadModule('/src/components/PageHeader.vue')
const renderHeader = (props, slot) => renderToString(createSSRApp({ render: () => h(PageHeader, props, slot ? { default: slot } : undefined) }))

test('五个导航页面及 CPP 账号页统一使用页面头部，删除头部说明小字', async () => {
  const pages = ['WorkerConsole', 'AccountPanel', 'AuditPanel', 'RevenueCenter', 'AdminManagement', 'CppAdminPage']
  for (const name of pages) {
    const page = source(`src/components/${name}.vue`)
    assert.match(page, /<PageHeader\b/)
    assert.doesNotMatch(page.slice(0, page.indexOf('</PageHeader>')), /eyebrow|title-copy|<h1|<BusinessSwitch/)
  }
  for (const title of ['任务调度', '账号管理', '活动复盘', '收益看板', '管理中心']) {
    const html = await renderHeader({ title })
    assert.ok(html.includes(`<h1`))
    assert.ok(html.includes(title))
    assert.match(html, /数据已同步/)
    assert.match(html, />\s*刷新<\/button>/)
    assert.equal((html.match(/class="business-switch"/g) || []).length, 1)
  }
})

test('同步状态随实际加载、刷新、失败和连接状态变化，加载时禁止重复刷新', async () => {
  for (const [props, label] of [
    [{ ready: false }, '等待同步'],
    [{ refreshing: true }, '数据同步中'],
    [{ error: '请求失败' }, '同步失败'],
    [{ connectionState: 'disconnected' }, '连接已断开'],
    [{ connectionState: 'connecting' }, '正在连接'],
  ]) {
    const html = await renderHeader({ title: '管理中心', ...props })
    assert.ok(html.includes(label))
    assert.match(html, /role="status"[^>]*aria-live="polite"/)
    if (props.refreshing) {
      assert.match(html, /disabled aria-busy="true"/)
      assert.match(html, /刷新中…/)
    } else {
      assert.doesNotMatch(html, /disabled/)
    }
  }
})

test('各页专属操作保留在右侧操作区，刷新按钮统一排在第一位', async () => {
  const html = await renderHeader({ title: '任务调度' }, () => [
    h('button', { class: 'btn' }, '推送'),
    h('button', { class: 'btn primary' }, '创建申请'),
  ])
  const actions = html.slice(html.indexOf('class="page-header-actions"'))
  assert.ok(actions.indexOf('刷新') < actions.indexOf('推送'))
  assert.ok(actions.indexOf('推送') < actions.indexOf('创建申请'))
  assert.match(actions, /aria-hidden="true"/)
})

test('标签显示请求结果与最近成功时间，缓存恢复和失败状态不会冒充成功', async () => {
  const updatedAt = Date.now() - 120_000
  for (const [syncState, label, note] of [
    [{ hasData: true, updatedAt }, '数据已同步', '2 分钟前'],
    [{ hasData: true, updatedAt, cached: true }, '显示上次数据', '2 分钟前'],
    [{ hasData: true, updatedAt, error: '服务繁忙' }, '同步失败', '显示上次数据'],
    [{ hasData: false, error: '首次读取失败' }, '同步失败', ''],
  ]) {
    const html = await renderHeader({ title: '账号管理', ready: true, syncState })
    assert.ok(html.includes(label))
    if (note) assert.ok(html.includes(note))
    if (syncState.error) assert.ok(html.includes(syncState.error))
    if (updatedAt === syncState.updatedAt) assert.ok(html.includes('最近成功同步：'))
    assert.match(html, /aria-atomic="true"/)
    assert.match(html, /page-header-status-icon[^>]*aria-hidden="true"/)
  }
})

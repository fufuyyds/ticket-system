import { after, test } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import vue from '@vitejs/plugin-vue'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

const server = await createServer({
  root: new URL('../', import.meta.url).pathname,
  configFile: false,
  plugins: [vue()],
  server: { middlewareMode: true },
  appType: 'custom',
})
after(() => server.close())
const { default: ReportState } = await server.ssrLoadModule('/src/components/ReportState.vue')

for (const title of ['活动复盘', '收益看板']) {
  test(`${title}仅在同步成功且数据就绪后显示空提示`, async () => {
    const render = (ready, syncState) => renderToString(createSSRApp(ReportState, {
      title, ready, syncState, emptyTitle: '暂无记录', emptyHint: '同步完成',
    }))
    for (const html of [
      await render(false, {}),
      await render(false, { hasData: true }),
      await render(true, { pending: true, error: '上次请求失败' }),
    ]) {
      assert.ok(html.includes('正在加载' + title))
      assert.doesNotMatch(html, /暂无记录|重新加载/)
    }
    const failed = await render(true, { error: '请求失败' })
    assert.match(failed, /请求失败/)
    assert.match(failed, /重新加载/)
    assert.doesNotMatch(failed, /暂无记录|正在加载/)
    const empty = await render(true, { hasData: true })
    assert.match(empty, /暂无记录/)
    assert.doesNotMatch(empty, /正在加载|重新加载/)
  })
}

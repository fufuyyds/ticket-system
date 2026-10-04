import assert from 'node:assert/strict'
import test from 'node:test'

import { loadGeetestBootstrap } from '../src/geetestLoader.js'


function fakeBrowser(outcomes) {
  const attempts = []
  const windowRef = {}
  const documentRef = {
    head: {
      appendChild(script) {
        attempts.push(script.src)
        queueMicrotask(() => {
          const outcome = outcomes[script.src]
          if (outcome === 'success') {
            windowRef.initGeetest = () => {}
            script.listeners.load?.()
          } else {
            script.listeners.error?.()
          }
        })
      },
    },
    createElement() {
      return {
        listeners: {},
        addEventListener(name, handler) {
          this.listeners[name] = handler
        },
        remove() {},
      }
    },
  }
  return { attempts, documentRef, windowRef }
}


test('同源中转失败时自动回退 GeeTest 官方脚本', async () => {
  const urls = [
    '/public/bilibili/geetest/bootstrap.js',
    'https://static.geetest.com/static/tools/gt.js',
  ]
  const browser = fakeBrowser({
    [urls[0]]: 'error',
    [urls[1]]: 'success',
  })

  await loadGeetestBootstrap({
    ...browser,
    urls,
    timeoutMs: 100,
  })

  assert.deepEqual(browser.attempts, urls)
  assert.equal(typeof browser.windowRef.initGeetest, 'function')
})


test('所有 GeeTest 脚本地址失败时返回可恢复错误', async () => {
  const urls = ['/relay.js', 'https://cdn.example/gt.js']
  const browser = fakeBrowser({})

  await assert.rejects(
    loadGeetestBootstrap({
      ...browser,
      urls,
      timeoutMs: 100,
    }),
    /人机验证组件加载失败/,
  )
  assert.deepEqual(browser.attempts, urls)
})

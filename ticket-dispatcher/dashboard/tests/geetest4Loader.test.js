import assert from 'node:assert/strict'
import test from 'node:test'

import { loadGeetest4 } from '../src/geetest4Loader.js'


function fakeBrowser(outcomes) {
  const attempts = []
  const windowRef = {}
  const documentRef = {
    head: {
      appendChild(script) {
        attempts.push(script.src)
        queueMicrotask(() => {
          if (outcomes[script.src] === 'success') {
            windowRef.initGeetest4 = () => {}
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


test('管理端极验 4 同源脚本失败时回退官方脚本', async () => {
  const urls = ['/auth/geetest/bootstrap.js', 'https://static.geetest.com/v4/gt4.js']
  const browser = fakeBrowser({
    [urls[1]]: 'success',
  })

  await loadGeetest4({ ...browser, urls, timeoutMs: 100 })

  assert.deepEqual(browser.attempts, urls)
  assert.equal(typeof browser.windowRef.initGeetest4, 'function')
})


test('管理端极验 4 全部加载失败时给出可恢复错误', async () => {
  const urls = ['/relay.js', 'https://static.example/gt4.js']
  const browser = fakeBrowser({})

  await assert.rejects(
    loadGeetest4({ ...browser, urls, timeoutMs: 100 }),
    /极验组件加载失败/,
  )
  assert.deepEqual(browser.attempts, urls)
})

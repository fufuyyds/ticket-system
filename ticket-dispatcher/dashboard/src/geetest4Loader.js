function loadOne({ documentRef, windowRef, url, timeoutMs }) {
  return new Promise((resolve, reject) => {
    const script = documentRef.createElement('script')
    let settled = false
    const finish = (handler, value) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (handler === reject) script.remove()
      handler(value)
    }
    const timer = setTimeout(() => finish(reject, new Error('极验组件加载超时')), timeoutMs)
    script.async = true
    script.src = url
    script.addEventListener('load', () => {
      if (typeof windowRef.initGeetest4 === 'function') finish(resolve)
      else finish(reject, new Error('极验组件初始化失败'))
    }, { once: true })
    script.addEventListener('error', () => finish(reject, new Error('极验组件加载失败')), { once: true })
    documentRef.head.appendChild(script)
  })
}

export async function loadGeetest4({
  documentRef = document,
  windowRef = window,
  urls,
  timeoutMs = 15000,
}) {
  if (typeof windowRef.initGeetest4 === 'function') return
  for (const url of urls) {
    if (!url) continue
    try {
      await loadOne({ documentRef, windowRef, url, timeoutMs })
      return
    } catch {
      // 同源中转失败后回退到极验官方脚本。
    }
  }
  throw new Error('极验组件加载失败，请刷新页面重试')
}

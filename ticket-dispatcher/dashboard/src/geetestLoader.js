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
    const timer = setTimeout(() => {
      finish(reject, new Error('人机验证加载超时'))
    }, timeoutMs)
    script.async = true
    script.src = url
    script.addEventListener('load', () => {
      if (typeof windowRef.initGeetest === 'function') {
        finish(resolve)
      } else {
        finish(reject, new Error('脚本未导出 initGeetest'))
      }
    }, { once: true })
    script.addEventListener('error', () => {
      finish(reject, new Error('脚本加载失败'))
    }, { once: true })
    documentRef.head.appendChild(script)
  })
}


export async function loadGeetestBootstrap({
  documentRef = document,
  windowRef = window,
  urls,
  timeoutMs = 15000,
}) {
  if (typeof windowRef.initGeetest === 'function') return
  for (const url of urls) {
    if (!url) continue
    try {
      await loadOne({ documentRef, windowRef, url, timeoutMs })
      return
    } catch {
      // 依次尝试同源中转与 GeeTest 官方地址。
    }
  }
  throw new Error('人机验证组件加载失败，请切换扫码登录')
}

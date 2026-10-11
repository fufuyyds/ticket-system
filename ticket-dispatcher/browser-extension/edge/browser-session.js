import { ExtensionError } from './bridge-config.js'

const conflict = () => new ExtensionError('INPRIVATE_CONFLICT', '请先关闭其他 InPrivate 窗口，再打开账号')

async function liveSession(browser) {
  const { activeSession } = await browser.storage.session.get('activeSession')
  if (!activeSession) return null
  try {
    const window = await browser.windows.get(activeSession.windowId)
    if (!window.incognito) return null
    return activeSession
  } catch {
    return null
  }
}

export async function checkPrivateWindows(browser) {
  const active = await liveSession(browser)
  const windows = await browser.windows.getAll({})
  if (windows.some(window => window.incognito && window.id !== active?.windowId)) throw conflict()
  return active
}

async function privateStore(browser, tabId) {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const stores = await browser.cookies.getAllCookieStores()
    const store = stores.find(item => item.tabIds.includes(tabId))
    if (store) return store.id
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  throw new ExtensionError('COOKIE_STORE_UNAVAILABLE', 'InPrivate 登录环境尚未就绪，请关闭新窗口后重试')
}

export async function openPrivateAccount(browser, payload) {
  const active = await checkPrivateWindows(browser)
  if (active?.accountId === payload.account.id) {
    await browser.windows.update(active.windowId, { focused: true })
    return { opened: true, reused: true, window_id: active.windowId }
  }
  // 每次切换销毁旧的私密会话，使 Cookie、缓存及网页存储一并隔离。
  if (active) {
    await browser.windows.remove(active.windowId)
    await browser.storage.session.remove('activeSession')
  }
  if ((await browser.windows.getAll({})).some(window => window.incognito)) throw conflict()
  let created
  try {
    created = await browser.windows.create({ incognito: true, focused: true, url: 'about:blank', type: 'normal' })
    if (!created.incognito || !Number.isInteger(created.tabs?.[0]?.id)) throw new Error()
    // 用户可能在创建期间手动打开另一个私密窗口，写入前再次确认会话独占。
    if ((await browser.windows.getAll({})).some(window => window.incognito && window.id !== created.id)) throw conflict()
    const tabId = created.tabs[0].id
    const storeId = await privateStore(browser, tabId)
    const current = await browser.cookies.getAll({ domain: 'bilibili.com', storeId })
    for (const cookie of current) {
      const domain = cookie.domain.replace(/^\./, '')
      if (domain !== 'bilibili.com' && !domain.endsWith('.bilibili.com')) continue
      await browser.cookies.remove({
        url: 'https://' + domain + cookie.path, name: cookie.name, storeId,
        ...(cookie.partitionKey ? { partitionKey: cookie.partitionKey } : {}),
      })
    }
    for (const cookie of payload.cookies) {
      const saved = await browser.cookies.set({
        url: 'https://www.bilibili.com/', domain: '.bilibili.com', path: '/',
        name: cookie.name, value: cookie.value, secure: true,
        httpOnly: Boolean(cookie.httpOnly), sameSite: 'lax', storeId,
      })
      if (!saved || saved.value !== cookie.value) throw new Error()
    }
    await browser.tabs.update(tabId, { url: payload.start_url, active: true })
    await browser.storage.session.set({ activeSession: {
      windowId: created.id, tabId, accountId: payload.account.id,
    } })
    return { opened: true, reused: false, window_id: created.id }
  } catch (error) {
    if (created?.incognito && Number.isInteger(created.id)) {
      try { await browser.windows.remove(created.id) } catch { /* 窗口已由用户关闭。 */ }
    }
    if (error instanceof ExtensionError) throw error
    throw new ExtensionError('OPEN_FAILED', '未能打开账号，请检查 InPrivate 权限后重新点击图标')
  }
}

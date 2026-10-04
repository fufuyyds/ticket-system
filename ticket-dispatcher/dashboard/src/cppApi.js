const API_BASE = import.meta.env.VITE_CPP_API_BASE ?? ''

async function post(path, body) {
  let response
  try {
    response = await fetch(`${API_BASE}/cpp/public${path}`, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    })
  } catch {
    throw new Error('网络连接不稳定，请稍后重试')
  }
  if (!response.ok) {
    let detail = ''
    try { detail = (await response.json()).detail || '' } catch { /* ignore */ }
    throw new Error(detail || (response.status >= 500 ? 'CPP 服务繁忙，请稍后重试' : '请求未成功'))
  }
  return response.json()
}

async function get(path) {
  let response
  try {
    response = await fetch(`${API_BASE}/cpp/public${path}`, { credentials: 'same-origin' })
  } catch {
    throw new Error('网络连接不稳定，请稍后重试')
  }
  if (!response.ok) {
    let detail = ''
    try { detail = (await response.json()).detail || '' } catch { /* ignore */ }
    throw new Error(detail || '请求未成功')
  }
  return response.json()
}

export const cppApi = {
  verifyAuthorization: code => post('/authorization/verify', { code }),
  loginPassword: data => post('/login/password', data),
  smsSend: data => post('/login/sms/send', data),
  smsVerify: data => post('/login/sms/verify', data),
  session: token => post('/session', { token }),
  refreshAccount: token => post('/account/refresh', { token }),
  logout: token => post('/logout', { token }),
  submitTask: data => post('/tasks/submit', data),
  tasks: token => post('/tasks', { token }),
  queryTasks: phone => post('/tasks/query', { phone }),
  updateTask: data => post('/tasks/update', data),
  ticketCatalog: () => get('/ticket-catalog'),
  eventInfo: (token, projectId, lookup = {}) => post(`/events/${encodeURIComponent(projectId)}`, { token, ...lookup }),
}

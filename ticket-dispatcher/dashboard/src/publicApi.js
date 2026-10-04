const API_BASE = import.meta.env.VITE_PUBLIC_API_BASE ?? ''

export const publicGeetestScriptUrl = `${API_BASE}/public/bilibili/geetest/bootstrap.js`

async function responseError(response) {
  let detail = ''
  try {
    const data = await response.json()
    detail = data.detail || data.message || ''
  } catch { /* ignore */ }
  let message = '请求未成功，请稍后重试'
  if (response.status === 401) message = detail || '登录状态已失效，请重新登录'
  else if (response.status === 429) message = '操作频繁，请稍后重试'
  else if (response.status >= 500) message = '服务繁忙，请稍后重试'
  else if (detail) message = detail
  const error = new Error(message)
  error.status = response.status
  return error
}

async function request(path, options = {}) {
  try {
    return await fetch(`${API_BASE}${path}`, options)
  } catch {
    throw new Error('网络连接不稳定，请稍后重试')
  }
}

async function post(path, body) {
  const response = await request(path, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw await responseError(response)
  return response.json()
}

async function get(path) {
  const response = await request(path, {
    credentials: 'same-origin',
  })
  if (!response.ok) throw await responseError(response)
  return response.json()
}

export const api = {
  publicAuthorizationVerify: code => post('/public/authorization/verify', { code }),
  publicTicketCatalog: () => get('/public/ticket-catalog'),
  publicEventInfo: (id, saleDate = '', token = '', lookup = {}) => post(
    '/public/bilibili/event/info',
    {
      project_id: Number(id),
      sale_date: saleDate,
      token,
      ...lookup,
    },
  ),
  publicSmsCaptcha: authorizationToken => post('/public/bilibili/sms/captcha', { authorization_token: authorizationToken }),
  publicSmsSend: data => post('/public/bilibili/sms/send', data),
  publicSmsLogin: (phone, code, captchaKey, authorizationToken) => post(
    '/public/bilibili/sms/login',
    { phone, code, captcha_key: captchaKey, authorization_token: authorizationToken },
  ),
  publicQrGen: authorizationToken => post('/public/bilibili/qr/gen', { authorization_token: authorizationToken }),
  publicQrPoll: (key, authorizationToken) => post('/public/bilibili/qr/poll', { qrcode_key: key, authorization_token: authorizationToken }),
  publicBilibiliAccountStatus: token => post('/public/bilibili/account/status', { token }),
  publicBuyerList: token => post('/public/bilibili/buyer/list', { token }),
  publicLogout: token => post('/public/logout', { token }),
  publicSubmitTask: data => post('/public/tasks/submit', data),
  publicTasks: token => post('/public/tasks', { token }),
  publicQueryTasks: phone => post('/public/tasks/query', { phone }),
  publicUpdateTask: data => post('/public/tasks/update', data),
}

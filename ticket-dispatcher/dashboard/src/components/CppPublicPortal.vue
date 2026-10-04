<template>
  <div class="public-page" :class="{ 'login-only': !sessionToken }">
    <main class="shell">
      <header class="topbar">
        <div class="brand"><div class="brand-mark" aria-hidden="true">CPP</div><div><b>CPP抢票申请</b><span v-if="sessionToken">已登录，可以提交抢票配置</span></div></div>
        <span v-if="sessionToken" class="status-dot">已登录</span>
      </header>

      <section v-if="!sessionToken" class="panel login-panel">
        <div class="login-title"><h1>CPP账号登录</h1></div>
        <form class="authorization-form" autocomplete="off" novalidate @submit.prevent="verifyAuthorization">
          <label class="field authorization-field"><span>授权码 <b class="required">*</b></span><div class="authorization-line"><input v-model.trim="authorizationCode" class="input authorization-input" :class="{ verified: authorizationToken }" name="cpp-authorization-code" autocomplete="off" autocapitalize="none" spellcheck="false" minlength="6" maxlength="32" required :disabled="busy" :aria-invalid="Boolean(authorizationError)" @input="invalidateAuthorization"/><button class="btn authorization-verify" :class="{ verified: authorizationToken }" type="submit" :disabled="busy || Boolean(authorizationToken)">{{ busy ? '验证中...' : (authorizationToken ? '已验证' : '验证') }}</button></div></label>
          <p v-if="authorizationError" class="msg err authorization-error" role="alert">{{ authorizationError }}</p>
        </form>

        <div class="login-tabs" role="tablist" aria-label="登录方式">
          <button id="cpp-sms-tab" type="button" role="tab" class="tab" :class="{ active: loginMethod === 'sms' }" :aria-selected="loginMethod === 'sms'" :disabled="!authorizationToken" @click="selectMethod('sms')">短信登录</button>
          <button id="cpp-password-tab" type="button" role="tab" class="tab" :class="{ active: loginMethod === 'password' }" :aria-selected="loginMethod === 'password'" :disabled="!authorizationToken" @click="selectMethod('password')">密码登录</button>
        </div>

        <form v-if="loginMethod === 'sms'" class="login-body sms-login-body" role="tabpanel" aria-labelledby="cpp-sms-tab" autocomplete="off" @submit.prevent="login">
          <label class="field sms-field"><span>手机号</span><div class="phone-input"><span aria-hidden="true">+86</span><input v-model="phone" class="input" :class="{ invalid: phoneTouched && !phoneValid }" name="cpp-account-phone" type="tel" inputmode="numeric" autocomplete="off" maxlength="11" placeholder="请输入 11 位手机号" :disabled="!authorizationToken" @input="sanitizePhone" @blur="phoneTouched = true"/></div><small v-if="phoneTouched && !phoneValid" class="field-error" role="alert">请输入正确的 11 位手机号</small></label>
          <label class="field sms-field"><span>短信验证码</span><div class="form-line sms-code-line"><input v-model="smsCode" class="input" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="请输入验证码" :disabled="!authorizationToken || !smsChallenge" @input="sanitizeCode"/><button class="btn sms-send" type="button" :disabled="!authorizationToken || busy || smsCountdown > 0 || !phoneValid" @click="sendSms">{{ smsButtonText }}</button></div></label>
          <button class="btn primary login-action" type="submit" :disabled="!authorizationToken || busy || !smsChallenge || smsCode.length < 4">{{ busy ? '登录中...' : '登录' }}</button>
          <p v-if="message" class="msg login-msg" :class="messageType" role="status" aria-live="polite">{{ message }}</p>
        </form>

        <form v-else class="login-body sms-login-body" role="tabpanel" aria-labelledby="cpp-password-tab" autocomplete="off" @submit.prevent="login">
          <label class="field sms-field"><span>手机号</span><div class="phone-input"><span aria-hidden="true">+86</span><input v-model="phone" class="input" :class="{ invalid: phoneTouched && !phoneValid }" name="cpp-account-phone" type="tel" inputmode="numeric" autocomplete="off" maxlength="11" placeholder="请输入 11 位手机号" :disabled="!authorizationToken" @input="sanitizePhone" @blur="phoneTouched = true"/></div><small v-if="phoneTouched && !phoneValid" class="field-error" role="alert">请输入正确的 11 位手机号</small></label>
          <label class="field sms-field"><span>账号密码</span><span class="password-field"><input v-model="password" class="input" name="cpp-account-password" :type="showPassword ? 'text' : 'password'" autocomplete="new-password" placeholder="请输入 CPP 账号密码" :disabled="!authorizationToken"/><button type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">{{ showPassword ? '隐藏' : '显示' }}</button></span></label>
          <button class="btn primary login-action" type="submit" :disabled="!authorizationToken || busy || !phoneValid || !password">{{ busy ? '登录中...' : '登录' }}</button>
          <p v-if="message" class="msg login-msg" :class="messageType" role="status" aria-live="polite">{{ message }}</p>
        </form>
      </section>

      <template v-else>
        <section class="panel account-panel">
          <div class="account-head"><div><h1>CPP账号</h1><p>{{ account.buyers?.length || 0 }} 位购买人已读取</p></div><div class="mini-actions"><button class="btn small" type="button" :disabled="busy" @click="refreshAccount">刷新购买人</button><button class="btn small" type="button" @click="logout">退出</button></div></div>
          <div class="account-lines"><div><span>账号</span><strong>{{ account.display_name }}</strong></div><div><span>手机号</span><strong>{{ maskPhone(account.phone) }}</strong></div></div>
        </section>

        <section class="panel">
          <div class="head"><div><h2>选择票务</h2><p class="desc">点击票务后，选择票档和购买人提交申请。</p></div><button class="btn small catalog-refresh" type="button" :disabled="catalogLoading" @click="loadTicketCatalog">{{ catalogLoading ? '刷新中' : '刷新票务' }}</button></div>
          <p v-if="catalogError" class="msg err" role="alert">{{ catalogError }}</p>
          <div v-if="catalogLoading && !ticketCatalog.length" class="catalog-state" role="status">正在读取可申请票务...</div>
          <div v-else-if="ticketCatalog.length" class="catalog-ticket-grid" role="group" aria-label="可申请票务">
            <button v-for="ticket in ticketCatalog" :key="ticket.project_id" class="catalog-ticket" :class="{ selected: String(selectedCatalogTicket?.project_id || '') === String(ticket.project_id) }" type="button" :disabled="loadingEvent" :aria-pressed="String(selectedCatalogTicket?.project_id || '') === String(ticket.project_id)" @click="selectCatalogTicket(ticket)">
              <span class="catalog-ticket-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/><path d="M9 8v8"/></svg></span>
              <span class="catalog-ticket-copy"><b>{{ ticket.display_name }}</b><small>{{ String(selectedCatalogTicket?.project_id || '') === String(ticket.project_id) && loadingEvent ? '正在读取票档...' : '点击选择票档' }}</small></span><span class="catalog-ticket-arrow" aria-hidden="true">›</span>
            </button>
          </div>
          <div v-else-if="!catalogLoading" class="catalog-state"><b>暂无可申请票务</b></div>
          <p v-if="eventError" class="msg err" role="alert">{{ eventError }}</p>
          <div v-if="eventInfo" class="event-title"><b>{{ eventInfo.name }}</b><span>{{ eventRealnameText }}</span></div>
          <article v-if="eventInfo" class="config-card">
            <div class="config-head"><h3>抢票配置</h3></div>
            <div class="sku-stack">
              <section class="sku-group"><h4>选择票档</h4><div class="choice-grid"><button v-for="ticket in eventInfo.tickets || []" :key="ticket.ticket_id" class="choice" :class="{ selected: String(selectedTicketId) === String(ticket.ticket_id) }" type="button" :aria-pressed="String(selectedTicketId) === String(ticket.ticket_id)" @click="selectTicket(ticket)"><span>{{ ticket.name }}</span><small class="ticket-meta"><span>{{ ticketPriceText(ticket) }}</span><span>{{ saleStatusText(ticket) }}</span><span>{{ purchaseLimitText(ticket) }}</span></small></button></div></section>
            </div>
            <div v-if="selectedTicket" class="buyer-section">
              <div class="section-title"><h4>{{ selectedTicketRequiresBuyer ? '购买人' : '张数' }}</h4><span>限购 {{ buyerLimit }} 张</span></div>
              <div v-if="selectedTicketRequiresBuyer" class="buyer-grid"><label v-for="buyer in account.buyers || []" :key="buyer.id" class="buyer-card" :class="{ selected: selectedBuyerIds.includes(String(buyer.id)) }"><input class="buyer-check" type="checkbox" :checked="selectedBuyerIds.includes(String(buyer.id))" @change="setBuyerSelected(buyer, $event.target.checked)"><b>{{ buyer.name }}</b><span>{{ buyerDetail(buyer) }}</span></label></div>
              <p v-if="selectedTicketRequiresBuyer && !account.buyers?.length" class="msg err">没有读取到购买人，请先在 ALLCPP 维护后刷新购买人。</p>
              <label v-else-if="!selectedTicketRequiresBuyer" class="quantity-field"><span>购票张数</span><input v-model="nonRealQuantity" class="input" type="text" inputmode="numeric" pattern="[0-9]*" :placeholder="`1-${buyerLimit} 张`" aria-label="购票张数" @input="sanitizeNonRealQuantity" @blur="clampNonRealQuantity"/></label>
              <p v-if="selectedQuantity" class="msg ok">当前选择 {{ selectedQuantity }} 张。</p>
            </div>
          </article>
        </section>

        <section class="panel submit-panel">
          <div class="head"><div><h2>提交抢票申请</h2></div></div>
          <label class="field"><span>闲鱼订单号 <b class="required">*</b></span><input v-model.trim="xianyuOrderId" class="input" inputmode="numeric" placeholder="填写闲鱼订单号" required @input="sanitizeOrderId"/></label>
          <div class="summary"><p>账号：<strong>{{ account.display_name }}</strong></p><p>配置 1：<strong>{{ configSummary }}</strong></p></div>
          <button class="btn primary" type="button" :disabled="busy || !canSubmit" @click="submitTask">{{ busy ? '提交中...' : '提交抢票申请' }}</button>
          <div v-if="submitMessage" class="success" :class="{ error: !submitOk }" role="status" aria-live="polite"><b>{{ submitOk ? '上号成功！' : '提交失败' }}</b><p>{{ submitMessage }}</p></div>
        </section>

      </template>

      <section class="panel lookup">
        <div class="head"><div><h2>查询或更新票种信息</h2></div></div>
        <div class="form-line lookup-search-line">
          <input v-model="lookupPhone" class="input" type="tel" inputmode="numeric" maxlength="11" placeholder="输入CPP绑定手机号" aria-label="CPP绑定手机号" @input="sanitizeLookupPhone" @keyup.enter="queryTasks"/>
          <button class="btn small" type="button" :disabled="lookupLoading || !lookupPhone" @click="queryTasks">{{ lookupLoading ? '查询中' : '查询' }}</button>
        </div>
        <p v-if="lookupMessage && !selectedLookupTask" class="msg" :class="lookupOk ? 'ok' : 'err'" role="status" aria-live="polite">{{ lookupMessage }}</p>
        <div v-if="lookupTasks.length > 1" class="task-tabs">
          <button v-for="(task, idx) in lookupTasks" :key="task.task_id" type="button" class="task-tab" :class="{ active: task.task_id === selectedLookupTaskId }" @click="selectLookupTask(task)">配置 {{ idx + 1 }}</button>
        </div>
        <div v-if="selectedLookupTask" class="lookup-result">
          <div class="meta">
            <div class="row"><span>当前场次</span><strong>{{ selectedLookupTask.session_name || selectedLookupTask.event_name || '—' }}</strong></div>
            <div class="row"><span>当前票种</span><strong>{{ selectedLookupTask.ticket_name || '—' }}</strong></div>
            <div class="row"><span>购买信息</span><strong>{{ taskBuyerText(selectedLookupTask) }}</strong></div>
            <div class="row"><span>闲鱼订单</span><strong>{{ selectedLookupTask.xianyu_order_id || '—' }}</strong></div>
          </div>

          <label class="field lookup-edit"><span>重新填写闲鱼订单号 <b class="required">*</b></span><input v-model="updateXianyuOrder" class="input" inputmode="numeric" maxlength="24" placeholder="新的闲鱼订单号" required @input="sanitizeUpdateOrderId"/></label>

          <div v-if="updateEventLoading" class="catalog-state" role="status">正在读取可更新票档...</div>
          <p v-else-if="updateEventError" class="msg err" role="alert">{{ updateEventError }}</p>
          <div v-else-if="updateTicketGroups.length" class="config-card lookup-config">
            <div class="config-head"><h3>更新配置</h3></div>
            <div class="sku-stack">
              <section v-for="group in updateTicketGroups" :key="group.date" class="sku-group">
                <h4>{{ group.date }}</h4>
                <div class="choice-grid">
                  <button v-for="ticket in group.tickets" :key="ticket.ticket_id" class="choice" :class="{ selected: String(updateSelectedTicketId) === String(ticket.ticket_id) }" type="button" :aria-pressed="String(updateSelectedTicketId) === String(ticket.ticket_id)" @click="selectUpdateTicket(ticket)"><span>{{ ticket.name }}</span><small>{{ updateTicketBrief(ticket) }}</small></button>
                </div>
              </section>
            </div>
            <div v-if="updateSelectedTicket" class="buyer-section">
              <div class="section-title"><h4>{{ updateTicketRequiresBuyer ? '购买人' : '张数' }}</h4><span>限购 {{ updateBuyerLimit }} 张</span></div>
              <div v-if="updateTicketRequiresBuyer" class="buyer-grid">
                <label v-for="buyer in updateAvailableBuyers" :key="buyer.id" class="buyer-card" :class="{ selected: updateSelectedBuyerIds.includes(String(buyer.id)) }"><input class="buyer-check" type="checkbox" :checked="updateSelectedBuyerIds.includes(String(buyer.id))" @change="setUpdateBuyerSelected(buyer, $event.target.checked)"><b>{{ buyer.name }}</b><span>{{ buyerDetail(buyer) }}</span></label>
              </div>
              <p v-if="updateTicketRequiresBuyer && !updateAvailableBuyers.length" class="msg err">没有读取到购买人，请先登录 CPP 账号并刷新购买人。</p>
              <label v-else-if="!updateTicketRequiresBuyer" class="quantity-field"><span>购票张数</span><input v-model="updateNonRealQuantity" class="input" type="text" inputmode="numeric" pattern="[0-9]*" :placeholder="`1-${updateBuyerLimit} 张`" aria-label="购票张数" @input="sanitizeUpdateNonRealQuantity" @blur="clampUpdateNonRealQuantity"/></label>
              <p v-if="updateSelectedQuantity" class="msg ok">当前选择 {{ updateSelectedQuantity }} 张。</p>
            </div>
          </div>

          <button class="btn primary update-submit" type="button" :disabled="updatingTask || !canUpdateTask" @click="updateTask">{{ updatingTask ? '提交中...' : '提交更新' }}</button>
          <div v-if="updateSuccessMessage" class="success" role="status" aria-live="polite"><b>上号成功！</b><p>已提交抢票申请，当前状态：进行中。</p></div>
          <p v-else-if="lookupMessage" class="msg" :class="lookupOk ? 'ok' : 'err'" role="status" aria-live="polite">{{ lookupMessage }}</p>
        </div>
      </section>
    </main>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { cppApi } from '../cppApi.js'
import { purchaseLimitText, saleStatusText, ticketPriceText, ticketTime } from '../cppTicketDisplay.js'

const authorizationCode = ref(''), authorizationToken = ref(''), authorizationError = ref('')
const loginMethod = ref('sms'), phone = ref(''), phoneTouched = ref(false), password = ref(''), showPassword = ref(false)
const smsCode = ref(''), smsChallenge = ref(''), smsCountdown = ref(0), busy = ref(false), message = ref(''), messageType = ref('ok')
const submitMessage = ref(''), submitOk = ref(false)
const account = reactive({}), tasks = ref([]), ticketCatalog = ref([])
const catalogLoading = ref(false), catalogError = ref(''), loadingEvent = ref(false), eventError = ref('')
const selectedCatalogTicket = ref(null), eventInfo = ref(null)
const selectedTicketId = ref(''), selectedBuyerIds = ref([]), nonRealQuantity = ref(1), xianyuOrderId = ref('')
const lookupPhone = ref(''), lookupLoading = ref(false), lookupMessage = ref(''), lookupOk = ref(false), lookupTasks = ref([]), selectedLookupTaskId = ref('')
const updateXianyuOrder = ref(''), updateEventInfo = ref(null), updateEventLoading = ref(false), updateEventError = ref('')
const updateSelectedTicketId = ref(''), updateSelectedBuyerIds = ref([]), updateNonRealQuantity = ref(1), updatingTask = ref(false), updateSuccessMessage = ref('')
function isBrowserRefresh() {
  const navigation = performance.getEntriesByType?.('navigation')?.[0]
  return navigation?.type === 'reload' || performance.navigation?.type === 1
}
const browserReload = isBrowserRefresh()
const sessionToken = ref(browserReload ? '' : (sessionStorage.getItem('cppSessionToken') || ''))
let countdownTimer = 0

const phoneValid = computed(() => /^1[3-9]\d{9}$/.test(phone.value))
const smsButtonText = computed(() => busy.value ? '验证中...' : smsCountdown.value > 0 ? `${smsCountdown.value}s 后重发` : smsChallenge.value ? '重新发送' : '发送验证码')
const selectedTicket = computed(() => (eventInfo.value?.tickets || []).find(ticket => String(ticket.ticket_id) === String(selectedTicketId.value)) || null)
const selectedTicketRequiresBuyer = computed(() => ticketRequiresBuyer(selectedTicket.value, eventInfo.value))
const eventRealnameText = computed(() => selectedTicketRequiresBuyer.value ? '实名票' : '非实名票')
const selectedBuyers = computed(() => (account.buyers || []).filter(buyer => selectedBuyerIds.value.includes(String(buyer.id))))
const selectedLookupTask = computed(() => lookupTasks.value.find(task => task.task_id === selectedLookupTaskId.value) || null)
const updateAvailableBuyers = computed(() => updateEventInfo.value?.available_buyers || [])
const updateSelectedTicket = computed(() => (updateEventInfo.value?.tickets || []).find(ticket => String(ticket.ticket_id) === String(updateSelectedTicketId.value)) || null)
const updateTicketRequiresBuyer = computed(() => ticketRequiresBuyer(updateSelectedTicket.value, updateEventInfo.value))
const updateTicketGroups = computed(() => {
  const groups = new Map()
  for (const ticket of updateEventInfo.value?.tickets || []) {
    const date = formatEventDate(ticket.event_start) || '场次待定'
    if (!groups.has(date)) groups.set(date, [])
    groups.get(date).push(ticket)
  }
  return [...groups].map(([date, tickets]) => ({ date, tickets }))
})
const buyerLimit = computed(() => { const limit = Number(selectedTicket.value?.purchase_limit || 0); return limit > 0 ? Math.min(6, limit) : 6 })
const updateBuyerLimit = computed(() => { const limit = Number(updateSelectedTicket.value?.purchase_limit || 0); return limit > 0 ? Math.min(6, limit) : 6 })
const selectedQuantity = computed(() => selectedTicketRequiresBuyer.value ? selectedBuyers.value.length : quantityValue(nonRealQuantity.value, buyerLimit.value))
const updateSelectedQuantity = computed(() => updateTicketRequiresBuyer.value ? updateSelectedBuyerIds.value.length : quantityValue(updateNonRealQuantity.value, updateBuyerLimit.value))
const canSubmit = computed(() => Boolean(
  selectedCatalogTicket.value && eventInfo.value && selectedTicket.value
  && selectedQuantity.value && xianyuOrderId.value,
))
const canUpdateTask = computed(() => Boolean(
  selectedLookupTask.value && updateSelectedTicket.value && updateXianyuOrder.value
  && updateSelectedQuantity.value,
))
const configSummary = computed(() => {
  if (!selectedCatalogTicket.value || !selectedTicket.value) return '未选择票务'
  const ticket = [
    formatEventDate(selectedTicket.value.event_start),
    selectedTicket.value.name,
    ticketUnitPriceText(selectedTicket.value),
    `共 ${selectedQuantity.value} 张`,
  ].filter(Boolean).join(' · ')
  if (!selectedTicketRequiresBuyer.value) return [ticket, '购票信息：非实名票，无需选择购买人'].join('；')
  const buyer = selectedBuyers.value
    .map(buyer => [buyer.name, buyer.personal_id, buyer.tel].map(value => String(value || '').trim()).filter(Boolean).join(' · '))
    .join('、') || '未选择购买人'
  return [ticket, `购票人：${buyer}`].join('；')
})
function formatEventDate(value) {
  const time = ticketTime(value)
  if (!time) return ''
  const parts = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' })
    .formatToParts(new Date(time))
    .reduce((result, part) => ({ ...result, [part.type]: part.value }), {})
  return `${parts.year}-${parts.month}-${parts.day}`
}
function ticketUnitPriceText(ticket) {
  const price = Number(ticket?.price || 0)
  if (price <= 0) return ''
  const yuan = Number.isInteger(price / 100) ? price / 100 : (price / 100).toFixed(2)
  return `${yuan}元/张`
}
function updateTicketBrief(ticket) {
  const price = Number(ticket?.price || 0)
  const priceText = price > 0 ? `${Number.isInteger(price / 100) ? price / 100 : (price / 100).toFixed(2)} 元` : '价格以 ALLCPP 为准'
  return [priceText, saleStatusText(ticket), purchaseLimitText(ticket)].join(' · ')
}
function ticketRequiresBuyer(ticket, event) { return (ticket?.realname_auth ?? event?.realname_auth) !== false }
function clampQuantity(value, limit) { return Math.max(1, Math.min(Number(limit) || 1, Math.trunc(Number(value) || 1))) }
function quantityValue(value, limit) { const count = Math.trunc(Number(value)); return count > 0 ? Math.min(Number(limit) || 1, count) : 0 }
function sanitizeQuantity(value, limit) { const digits = String(value ?? '').replace(/\D/g, ''); if (!digits) return ''; const count = Number(digits) || 0; return count > 0 ? String(Math.min(Number(limit) || 1, count)) : '' }
function payload(extra = {}) { return { authorization_token: authorizationToken.value, ...extra } }
async function run(work) { busy.value = true; message.value = ''; try { return await work() } catch (err) { messageType.value = 'err'; message.value = err.message; return null } finally { busy.value = false } }
function sanitizePhone() { phone.value = phone.value.replace(/\D/g, '').slice(0, 11); smsChallenge.value = ''; smsCode.value = '' }
function sanitizeCode() { smsCode.value = smsCode.value.replace(/\D/g, '').slice(0, 8) }
function invalidateAuthorization() { authorizationToken.value = ''; authorizationError.value = ''; sessionStorage.removeItem('cppAuthorizationToken') }
function clearLoginFields() { phone.value = ''; phoneTouched.value = false; password.value = ''; showPassword.value = false; smsCode.value = ''; smsChallenge.value = ''; message.value = '' }
async function verifyAuthorization() { authorizationError.value = ''; const result = await run(() => cppApi.verifyAuthorization(authorizationCode.value)); if (result) { clearLoginFields(); authorizationToken.value = result.authorization_token; await nextTick(); clearLoginFields() } else { authorizationError.value = message.value; message.value = '' } }
function selectMethod(value) { loginMethod.value = value; smsChallenge.value = ''; smsCode.value = ''; password.value = ''; message.value = '' }
function startCountdown() { clearInterval(countdownTimer); smsCountdown.value = 60; countdownTimer = window.setInterval(() => { smsCountdown.value -= 1; if (smsCountdown.value <= 0) clearInterval(countdownTimer) }, 1000) }
async function sendSms() { phoneTouched.value = true; if (!phoneValid.value) return; const result = await run(() => cppApi.smsSend(payload({ phone: phone.value }))); if (result) { smsChallenge.value = result.challenge_id; messageType.value = 'ok'; message.value = '验证码已发送，请查收短信'; startCountdown() } }
async function login() { phoneTouched.value = true; if (!phoneValid.value) return; const result = await run(() => loginMethod.value === 'password' ? cppApi.loginPassword(payload({ phone: phone.value, password: password.value })) : cppApi.smsVerify(payload({ challenge_id: smsChallenge.value, code: smsCode.value }))); if (result) { sessionToken.value = result.token; sessionStorage.setItem('cppSessionToken', result.token); Object.assign(account, result.account); password.value = ''; message.value = ''; await refreshTasks() } }
async function refreshTasks() { try { const result = await cppApi.tasks(sessionToken.value); tasks.value = result.tasks || [] } catch (err) { messageType.value = 'err'; message.value = err.message } }
async function refreshAccount() { const result = await run(() => cppApi.refreshAccount(sessionToken.value)); if (result) { Object.assign(account, result.account); const known = new Set((account.buyers || []).map(buyer => String(buyer.id))); selectedBuyerIds.value = selectedBuyerIds.value.filter(id => known.has(id)); messageType.value = 'ok'; message.value = '账号资料和购买人已刷新' } }
async function loadTicketCatalog() { catalogLoading.value = true; catalogError.value = ''; try { const result = await cppApi.ticketCatalog(); ticketCatalog.value = result.tickets || [] } catch (err) { catalogError.value = err.message } finally { catalogLoading.value = false } }
async function selectCatalogTicket(ticket) { selectedCatalogTicket.value = ticket; eventInfo.value = null; selectedTicketId.value = ''; selectedBuyerIds.value = []; nonRealQuantity.value = 1; loadingEvent.value = true; eventError.value = ''; message.value = ''; try { eventInfo.value = await cppApi.eventInfo(sessionToken.value, ticket.project_id) } catch (err) { eventError.value = err.message } finally { loadingEvent.value = false } }
function selectTicket(ticket) { submitMessage.value = ''; selectedTicketId.value = String(ticket.ticket_id); const limit = Number(ticket.purchase_limit || 0); if (ticketRequiresBuyer(ticket, eventInfo.value)) selectedBuyerIds.value = selectedBuyerIds.value.slice(0, limit > 0 ? Math.min(6, limit) : 6); else selectedBuyerIds.value = []; nonRealQuantity.value = clampQuantity(nonRealQuantity.value, buyerLimit.value) }
function setBuyerSelected(buyer, selected) { submitMessage.value = ''; const id = String(buyer?.id || '').trim(); if (!id) { submitMessage.value = '购买人信息不完整，请刷新购买人后重试'; return } if (!selected) { selectedBuyerIds.value = selectedBuyerIds.value.filter(value => value !== id); return } if (selectedBuyerIds.value.includes(id)) return; if (selectedBuyerIds.value.length >= buyerLimit.value) { submitMessage.value = `该票档限购 ${buyerLimit.value} 张，请先取消已选购买人`; return } selectedBuyerIds.value = [...selectedBuyerIds.value, id] }
function sanitizeNonRealQuantity() { submitMessage.value = ''; nonRealQuantity.value = sanitizeQuantity(nonRealQuantity.value, buyerLimit.value) }
function clampNonRealQuantity() { nonRealQuantity.value = clampQuantity(nonRealQuantity.value, buyerLimit.value) }
function buyerDetail(buyer) { return [buyer.personal_id, buyer.tel].map(value => String(value || '').trim()).filter(Boolean).join(' · ') || 'ALLCPP 购买人' }
function taskBuyerText(task) {
  const availableByName = new Map(updateAvailableBuyers.value.map(buyer => [buyer.name, buyer]))
  const buyers = (task?.buyers || []).map(buyer => {
    const detail = typeof buyer === 'string' ? availableByName.get(buyer) || { name: buyer } : buyer
    return [detail?.name, detail?.personal_id, detail?.tel].filter(Boolean).join(' · ')
  }).filter(Boolean).join('、')
  return buyers || (task?.quantity ? `${task.quantity} 张` : '—')
}
function sanitizeOrderId() { submitMessage.value = ''; xianyuOrderId.value = xianyuOrderId.value.replace(/\D/g, '').slice(0, 24) }
function resetUpdateForm() { updateXianyuOrder.value = ''; updateEventInfo.value = null; updateEventError.value = ''; updateSelectedTicketId.value = ''; updateSelectedBuyerIds.value = []; updateNonRealQuantity.value = 1; updateSuccessMessage.value = '' }
function sanitizeLookupPhone() { lookupPhone.value = lookupPhone.value.replace(/\D/g, '').slice(0, 11); lookupMessage.value = ''; lookupOk.value = false; lookupTasks.value = []; selectedLookupTaskId.value = ''; resetUpdateForm() }
function sanitizeUpdateOrderId() { updateSuccessMessage.value = ''; updateXianyuOrder.value = updateXianyuOrder.value.replace(/\D/g, '').slice(0, 24) }
async function queryTasks() {
  sanitizeLookupPhone()
  if (!/^1[3-9]\d{9}$/.test(lookupPhone.value)) { lookupMessage.value = '请输入正确的 11 位手机号'; return }
  lookupLoading.value = true
  try {
    const result = await cppApi.queryTasks(lookupPhone.value)
    tasks.value = result.tasks || []
    lookupTasks.value = tasks.value
    lookupOk.value = true
    lookupMessage.value = lookupTasks.value.length ? `查询到 ${lookupTasks.value.length} 个抢票配置` : '没有查询到可更新的抢票配置'
    if (lookupTasks.value.length) await selectLookupTask(lookupTasks.value[0])
  } catch (err) {
    lookupMessage.value = err.message
  } finally {
    lookupLoading.value = false
  }
}
async function selectLookupTask(task) {
  selectedLookupTaskId.value = task.task_id
  updateXianyuOrder.value = String(task.xianyu_order_id || '')
  updateEventInfo.value = null
  updateEventError.value = ''
  updateSelectedTicketId.value = ''
  updateSelectedBuyerIds.value = []
  updateSuccessMessage.value = ''
  if (!task.event_id) { updateEventError.value = '该申请缺少 CPP 活动信息，请重新提交'; return }
  updateEventLoading.value = true
  try {
    updateEventInfo.value = await cppApi.eventInfo(sessionToken.value, task.event_id, {
      authorization_token: authorizationToken.value,
      phone: lookupPhone.value,
      lookup_task_id: task.task_id,
    })
    const tickets = updateEventInfo.value?.tickets || []
    const current = tickets.find(ticket => ticket.name === task.ticket_name && formatEventDate(ticket.event_start) === task.session_name)
      || tickets.find(ticket => ticket.name === task.ticket_name)
      || tickets[0]
    updateSelectedTicketId.value = String(current?.ticket_id || '')
    updateNonRealQuantity.value = clampQuantity(task.quantity, updateBuyerLimit.value)
    const currentNames = new Set((task.buyers || []).map(buyer => typeof buyer === 'string' ? buyer : buyer?.name).filter(Boolean))
    updateSelectedBuyerIds.value = updateAvailableBuyers.value.filter(buyer => currentNames.has(buyer.name)).map(buyer => String(buyer.id)).slice(0, updateBuyerLimit.value)
  } catch (err) {
    updateEventError.value = err.message
  } finally {
    updateEventLoading.value = false
  }
}
function selectUpdateTicket(ticket) { updateSuccessMessage.value = ''; updateSelectedTicketId.value = String(ticket.ticket_id); if (ticketRequiresBuyer(ticket, updateEventInfo.value)) updateSelectedBuyerIds.value = updateSelectedBuyerIds.value.slice(0, updateBuyerLimit.value); else updateSelectedBuyerIds.value = []; updateNonRealQuantity.value = clampQuantity(updateNonRealQuantity.value, updateBuyerLimit.value) }
function setUpdateBuyerSelected(buyer, selected) { updateSuccessMessage.value = ''; const id = String(buyer?.id || '').trim(); if (!id) { updateSuccessMessage.value = '购买人信息不完整，请刷新购买人后重试'; return } if (!selected) { updateSelectedBuyerIds.value = updateSelectedBuyerIds.value.filter(value => value !== id); return } if (updateSelectedBuyerIds.value.includes(id)) return; if (updateSelectedBuyerIds.value.length >= updateBuyerLimit.value) { updateSuccessMessage.value = `该票档限购 ${updateBuyerLimit.value} 张，请先取消已选购买人`; return } updateSelectedBuyerIds.value = [...updateSelectedBuyerIds.value, id] }
function sanitizeUpdateNonRealQuantity() { updateSuccessMessage.value = ''; updateNonRealQuantity.value = sanitizeQuantity(updateNonRealQuantity.value, updateBuyerLimit.value) }
function clampUpdateNonRealQuantity() { updateNonRealQuantity.value = clampQuantity(updateNonRealQuantity.value, updateBuyerLimit.value) }
async function updateTask() {
  if (!canUpdateTask.value) return
  if (!sessionToken.value && !authorizationToken.value) { lookupMessage.value = '请先输入并验证授权码'; lookupOk.value = false; return }
  updatingTask.value = true
  lookupMessage.value = ''
  lookupOk.value = false
  updateSuccessMessage.value = ''
  try {
    const result = await cppApi.updateTask({
      token: sessionToken.value,
      authorization_token: authorizationToken.value,
      phone: lookupPhone.value,
      task_id: selectedLookupTask.value.task_id,
      event_id: selectedLookupTask.value.event_id,
      ticket_id: updateSelectedTicket.value.ticket_id,
      buyer_ids: updateTicketRequiresBuyer.value ? updateSelectedBuyerIds.value : [],
      quantity: updateSelectedQuantity.value,
      xianyu_order_id: updateXianyuOrder.value,
    })
    const updated = result.task
    lookupTasks.value = lookupTasks.value.map(task => task.task_id === updated.task_id ? { ...task, ...updated } : task)
    lookupOk.value = true
    lookupMessage.value = `查询到 ${lookupTasks.value.length} 个抢票配置`
    updateSuccessMessage.value = result.message || '上号成功！'
  } catch (err) {
    lookupMessage.value = /授权/.test(err.message || '') ? '请先输入并验证授权码' : err.message
  } finally {
    updatingTask.value = false
  }
}
async function submitTask() { submitMessage.value = ''; submitOk.value = false; const ticket = selectedTicket.value; const result = await run(() => cppApi.submitTask({ token: sessionToken.value, event_id: String(selectedCatalogTicket.value.project_id), event_name: eventInfo.value.name || selectedCatalogTicket.value.display_name, session_name: formatEventDate(ticket.event_start) || eventInfo.value.name || selectedCatalogTicket.value.display_name, ticket_name: ticket.name, xianyu_order_id: xianyuOrderId.value, quantity: selectedQuantity.value, buyers: selectedTicketRequiresBuyer.value ? selectedBuyers.value.map(buyer => buyer.name) : [], buyer_ids: selectedTicketRequiresBuyer.value ? selectedBuyerIds.value : [], sale_time: ticket.sale_start || '', expected_revenue_cents: 0 })); if (!result) { submitMessage.value = message.value; message.value = ''; return } xianyuOrderId.value = ''; await refreshTasks(); submitOk.value = true; submitMessage.value = result.updated ? '已更新上一个抢票申请的闲鱼订单号。' : '已提交抢票申请，当前状态：进行中。' }
async function logout() { await run(() => cppApi.logout(sessionToken.value)); sessionStorage.removeItem('cppSessionToken'); sessionToken.value = ''; Object.keys(account).forEach(key => delete account[key]); lookupPhone.value = ''; lookupMessage.value = ''; lookupOk.value = false; lookupTasks.value = []; selectedLookupTaskId.value = ''; resetUpdateForm(); submitMessage.value = ''; message.value = '' }
function maskPhone(value) { return String(value || '').replace(/^(\d{3})\d{4}(\d{4})$/, '$1****$2') }
function formatTime(value) { return value ? new Date(Number(value) * 1000).toLocaleString('zh-CN', { hour12: false }) : '—' }
function statusText(value) { return ({ pending: '待审核', approved: '已通过', provision_queued: '等待创建云服务器', provisioning: '创建云服务器', worker_booting: '等待云 Worker', dispatching: '派发中', provision_failed: '创建失败', dispatch_failed: '派发失败', starting: '启动中', running: '运行中', success: '成功', failed: '失败', rejected: '已拒绝', stopped: '已停止' })[value] || value }

onMounted(async () => { sessionStorage.removeItem('cppAuthorizationToken'); authorizationCode.value = ''; authorizationToken.value = ''; clearLoginFields(); if (browserReload) sessionStorage.removeItem('cppSessionToken'); await loadTicketCatalog(); if (sessionToken.value) { const result = await run(() => cppApi.session(sessionToken.value)); if (result) { Object.assign(account, result.account); loginMethod.value = result.account.login_method || 'sms'; await refreshTasks(); return } sessionStorage.removeItem('cppSessionToken'); sessionToken.value = ''; message.value = '' } })
onBeforeUnmount(() => clearInterval(countdownTimer))
</script>

<style scoped>
.public-page {
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont,
    "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  font-size: 15px;
  line-height: 1.48;
  -webkit-font-smoothing: antialiased;
}
</style>

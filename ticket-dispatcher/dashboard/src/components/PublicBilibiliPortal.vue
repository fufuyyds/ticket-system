<template>
  <div class="public-page" :class="{ 'login-only': !token }">
    <main class="shell">
      <header class="topbar">
        <div class="brand">
          <div class="brand-mark" aria-hidden="true">B</div>
          <div>
            <b>bilibili抢票申请</b>
            <span v-if="token">已登录，可以提交抢票配置</span>
          </div>
        </div>
        <span v-if="token" class="status-dot">已登录</span>
      </header>

      <section v-if="!token" class="panel login-panel">
        <div class="login-title">
          <h1>B站账号登录</h1>
        </div>
        <form class="authorization-form" novalidate @submit.prevent="verifyAuthorization">
          <label class="field authorization-field">
            <span>授权码 <b class="required">*</b></span>
            <div class="authorization-line">
              <input
                v-model.trim="authorizationCode"
                class="input authorization-input"
                :class="{ verified: authorizationToken }"
                type="text"
                inputmode="text"
                autocomplete="one-time-code"
                minlength="6"
                maxlength="32"
                aria-label="授权码"
                required
                :disabled="authorizationLoading"
                :aria-invalid="Boolean(authorizationError)"
                :aria-describedby="authorizationError ? 'authorization-error' : undefined"
                @input="invalidateAuthorization"
              />
              <button
                class="btn authorization-verify"
                :class="{ verified: authorizationToken }"
                type="submit"
                :disabled="authorizationLoading || Boolean(authorizationToken)"
              >
                {{ authorizationLoading ? '验证中...' : (authorizationToken ? '已验证' : '验证') }}
              </button>
            </div>
          </label>
          <p v-if="authorizationError" id="authorization-error" class="msg err authorization-error" role="alert">{{ authorizationError }}</p>
        </form>
        <div class="login-tabs" role="tablist" aria-label="登录方式">
          <button
            id="sms-login-tab"
            type="button"
            role="tab"
            class="tab"
            :class="{ active: loginMode === 'sms' }"
            :aria-selected="loginMode === 'sms'"
            :disabled="!authorizationToken"
            aria-controls="sms-login-panel"
            @click="switchLoginMode('sms')"
          >短信登录</button>
          <button
            id="qr-login-tab"
            type="button"
            role="tab"
            class="tab"
            :class="{ active: loginMode === 'qr' }"
            :aria-selected="loginMode === 'qr'"
            :disabled="!authorizationToken"
            aria-controls="qr-login-panel"
            @click="switchLoginMode('qr')"
          >扫码登录</button>
        </div>
        <form
          v-if="loginMode === 'sms'"
          id="sms-login-panel"
          class="login-body sms-login-body"
          role="tabpanel"
          aria-labelledby="sms-login-tab"
          @submit.prevent="loginBySms"
        >
          <label class="field sms-field">
            <span>手机号</span>
            <div class="phone-input">
              <span aria-hidden="true">+86</span>
              <input
                v-model="smsPhone"
                class="input"
                :class="{ invalid: smsPhoneError }"
                type="tel"
                inputmode="numeric"
                autocomplete="tel"
                maxlength="11"
                placeholder="请输入 11 位手机号"
                :disabled="!authorizationToken"
                :aria-invalid="Boolean(smsPhoneError)"
                :aria-describedby="smsPhoneError ? 'sms-phone-error' : undefined"
                @input="sanitizeSmsPhone"
                @blur="smsPhoneTouched = true"
              />
            </div>
            <small v-if="smsPhoneError" id="sms-phone-error" class="field-error" role="alert">{{ smsPhoneError }}</small>
          </label>
          <label class="field sms-field">
            <span>短信验证码</span>
            <div class="form-line sms-code-line">
              <input
                v-model="smsCode"
                class="input"
                type="text"
                inputmode="numeric"
                autocomplete="one-time-code"
                maxlength="8"
                placeholder="请输入验证码"
                :disabled="!authorizationToken"
                @input="sanitizeSmsCode"
              />
              <button
                class="btn sms-send"
                type="button"
                :disabled="!authorizationToken || smsSending || smsCountdown > 0 || !smsPhoneValid"
                @click="sendSmsCode"
              >
                {{ smsSendButtonText }}
              </button>
            </div>
          </label>
          <button class="btn primary login-action" type="submit" :disabled="!authorizationToken || smsLoggingIn || !canSmsLogin">
            {{ smsLoggingIn ? '登录中...' : '登录' }}
          </button>
          <p v-if="smsMsg" class="msg login-msg" :class="smsMsgClass" role="status" aria-live="polite">{{ smsMsg }}</p>
        </form>
        <div
          v-else
          id="qr-login-panel"
          class="login-body qr-login-body"
          role="tabpanel"
          aria-labelledby="qr-login-tab"
        >
          <h2>请使用哔哩哔哩 App 扫码</h2>
          <div class="qr qr-large" aria-label="扫码登录二维码">
            <img v-if="qrImage" :src="qrImage" alt="B站扫码登录二维码" />
            <div v-else class="qr-grid" aria-hidden="true">
              <span v-for="i in 64" :key="i"></span>
            </div>
          </div>
          <button class="btn primary login-action" type="button" @click="startQr" :disabled="!authorizationToken || qrLoading">
            {{ qrLoading ? '获取中...' : (qrUrl ? '刷新二维码' : '扫码登录') }}
          </button>
          <p v-if="qrMsg" class="msg login-msg" :class="qrClass" role="status" aria-live="polite">{{ qrMsg }}</p>
        </div>
      </section>

      <template v-else>
        <section class="panel account-panel">
          <div class="account-head">
            <div>
              <h1>B站账号</h1>
              <p>{{ buyers.length }} 位购买人已读取</p>
            </div>
            <div class="mini-actions">
              <button class="btn small" type="button" @click="refreshBuyers">刷新购买人</button>
              <button class="btn small" type="button" @click="logoutPublic">退出</button>
            </div>
          </div>
          <div class="account-lines">
            <div><span>账号</span><strong>{{ accountName }}</strong></div>
            <div><span>UID</span><strong>{{ accountUid }}</strong></div>
            <div><span>大会员</span><strong>{{ accountVipText }}</strong></div>
            <div><span>等级</span><strong>{{ accountLevelText }}</strong></div>
            <div><span>手机号</span><strong aria-live="polite">{{ accountPhone }}</strong></div>
          </div>
        </section>

        <section class="panel">
          <div class="head">
            <div>
              <h2>选择票务</h2>
              <p class="desc">点击票务后，选择日期、场次和票档提交申请。</p>
            </div>
            <button class="btn small catalog-refresh" type="button" :disabled="catalogLoading" @click="loadCatalog">
              {{ catalogLoading ? '刷新中' : '刷新票务' }}
            </button>
          </div>
          <p v-if="catalogError" class="msg err" role="alert">{{ catalogError }}</p>
          <div v-if="catalogLoading && !catalogTickets.length" class="catalog-state" role="status">正在读取可申请票务...</div>
          <div v-else-if="catalogTickets.length" class="catalog-ticket-grid" role="group" aria-label="可申请票务">
            <button
              v-for="ticket in catalogTickets"
              :key="ticket.project_id"
              class="catalog-ticket"
              :class="{ selected: String(projectId) === String(ticket.project_id) }"
              type="button"
              :disabled="loadingEvent"
              :aria-pressed="String(projectId) === String(ticket.project_id)"
              @click="selectCatalogTicket(ticket)"
            >
              <span class="catalog-ticket-icon" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/><path d="M9 8v8"/></svg>
              </span>
              <span class="catalog-ticket-copy">
                <b>{{ ticket.display_name }}</b>
                <small>{{ String(projectId) === String(ticket.project_id) && loadingEvent ? '正在读取票档...' : '点击选择场次和票档' }}</small>
              </span>
              <span class="catalog-ticket-arrow" aria-hidden="true">›</span>
            </button>
          </div>
          <div v-else-if="!catalogLoading" class="catalog-state">
            <b>暂无可申请票务</b>
          </div>
          <p v-if="eventError" class="msg err">{{ eventError }}</p>
          <div v-if="eventName && selectedCatalogTicket" class="event-title">
            <b>{{ eventName }}</b>
            <span>{{ eventIdBind === 0 ? '无需实名票' : '实名票' }}</span>
          </div>

          <div v-if="screens.length && selectedCatalogTicket" class="config-stack">
            <article v-for="(cfg, idx) in configs" :key="cfg.client_id" class="config-card">
              <div class="config-head">
                <h3>抢票配置</h3>
              </div>

              <div class="sku-stack">
                <div v-for="s in screens" :key="screenKey(s)" class="sku-group">
                  <h4>{{ screenTitle(s) }}</h4>
                  <div class="choice-grid">
                    <button
                      v-for="sku in s.skus"
                      :key="screenKey(s)+'-'+sku.sku_id"
                      class="choice"
                      :class="{ selected: isConfigSku(cfg, s, sku), unavailable: !isTicketSelectable(s, sku) }"
                      type="button"
                      :disabled="!isTicketSelectable(s, sku)"
                      @click="pickConfigSku(cfg, s, sku)"
                    >
                      <span>{{ sku.desc || ('票档 ' + sku.sku_id) }}</span>
                      <small>{{ skuBrief(s, sku) }}</small>
                    </button>
                  </div>
                </div>
              </div>

              <div v-if="cfg.sku_id" class="buyer-section">
                <div class="section-title">
                  <h4>{{ eventIdBind === 0 ? '购票信息' : '购买人' }}</h4>
                  <span>限购 {{ configLimit(cfg) }} 张</span>
                </div>
                <div v-if="eventIdBind === 0" class="field-grid">
                  <label class="field"><span>联系人</span><input v-model="cfg.contact_name" class="input" placeholder="联系人姓名" /></label>
                  <label class="field"><span>手机号</span><input v-model="cfg.contact_tel" class="input" inputmode="tel" placeholder="11 位手机号" /></label>
                  <label class="field">
                    <span>张数</span>
                    <input
                      v-model="cfg.count"
                      class="input count-input"
                      type="text"
                      inputmode="numeric"
                      pattern="[0-9]*"
                      :placeholder="`1-${configLimit(cfg)} 张`"
                      @input="sanitizeConfigCount(cfg)"
                      @blur="clampConfigCount(cfg)"
                    />
                  </label>
                </div>
                <div v-else-if="buyers.length" class="buyer-grid">
                  <button
                    v-for="b in buyers"
                    :key="cfg.client_id+'-'+b.id"
                    class="buyer-card"
                    :class="{ selected: cfg.buyer_ids.includes(b.id) }"
                    type="button"
                    @click="toggleConfigBuyer(cfg, b.id)"
                  >
                    <b>{{ b.name }}</b>
                    <span>{{ buyerDetail(b) }}</span>
                  </button>
                </div>
                <p v-else class="msg err">没有购买人，请先在 B站账号里维护实名购买人后刷新。</p>
                <p class="msg ok">当前选择 {{ configOrderCount(cfg) }} 张。</p>
              </div>
            </article>
          </div>
        </section>

        <section class="panel">
          <div class="head">
            <div>
              <h2>提交抢票申请</h2>
            </div>
          </div>
          <label class="field">
            <span>闲鱼订单号 <b class="required">*</b></span>
            <input v-model="xianyuOrder" class="input" placeholder="填写闲鱼订单号" required />
          </label>
          <div class="summary">
            <p>账号：<strong>{{ accountName }} · UID {{ accountUid }}</strong></p>
            <p v-for="(cfg, idx) in configs" :key="'sum'+cfg.client_id">
              配置 {{ idx + 1 }}：<strong>{{ configSummary(cfg) }}</strong>
            </p>
          </div>
          <button class="btn primary" type="button" :disabled="!canSubmit || submitting" @click="submitTask">
            {{ submitting ? '提交中...' : '提交抢票申请' }}
          </button>
          <div v-if="submitMsg" class="success" :class="{ error: !submitOk }">
            <b>{{ submitOk ? '上号成功！' : '提交失败' }}</b>
            <p>{{ submitOk ? submitMsg : submitMsg }}</p>
          </div>
        </section>
      </template>

      <section class="panel lookup">
        <div class="head">
          <div>
            <h2>查询或更新票种信息</h2>
          </div>
        </div>
        <div class="form-line lookup-search-line" :class="{ 'account-lookup': token }">
          <input
            v-if="!token"
            v-model="lookupPhone"
            class="input"
            inputmode="tel"
            placeholder="输入B站绑定手机号"
            aria-label="B站登录账号绑定手机号"
          />
          <button class="btn small" type="button" @click="queryTasks" :disabled="lookupLoading || (!token && !lookupPhone)">
            {{ lookupLoading ? '查询中' : token ? '查询我的配置' : '查询' }}
          </button>
        </div>
        <p v-if="lookupMsg && !selectedLookupTask" class="msg" :class="lookupOk ? 'ok' : 'err'">{{ lookupMsg }}</p>

        <div v-if="lookupTasks.length > 1" class="task-tabs">
          <button
            v-for="(task, idx) in lookupTasks"
            :key="task.task_id"
            type="button"
            class="task-tab"
            :class="{ active: task.task_id === selectedLookupTaskId }"
            @click="selectLookupTask(task)"
          >
            配置 {{ idx + 1 }}
          </button>
        </div>

        <div v-if="selectedLookupTask" class="lookup-result">
          <div class="meta">
            <div class="row"><span>当前场次</span><strong>{{ selectedLookupTask.screen_name || ('场次 ' + selectedLookupTask.screen_id) }}</strong></div>
            <div class="row"><span>当前票种</span><strong>{{ selectedLookupTask.sku_desc || ('票档 ' + selectedLookupTask.sku_id) }}</strong></div>
            <div class="row"><span>购买信息</span><strong>{{ taskBuyerText(selectedLookupTask) }}</strong></div>
            <div class="row"><span>闲鱼订单</span><strong>{{ selectedLookupTask.xianyu_order_id || '—' }}</strong></div>
          </div>

            <label class="field lookup-edit">
              <span>重新填写闲鱼订单号 <b class="required">*</b></span>
              <input v-model="updateXianyuOrder" class="input" placeholder="新的闲鱼订单号" required />
            </label>

          <div v-if="screens.length" class="config-card lookup-config">
            <div class="config-head">
              <h3>更新配置</h3>
            </div>
            <div class="sku-stack">
              <div v-for="s in screens" :key="'u'+screenKey(s)" class="sku-group">
                <h4>{{ screenTitle(s) }}</h4>
                <div class="choice-grid">
                  <button
                    v-for="sku in s.skus"
                    :key="'u'+screenKey(s)+'-'+sku.sku_id"
                    class="choice"
                    :class="{ selected: isConfigSku(editConfig, s, sku), unavailable: !isTicketSelectable(s, sku) }"
                    type="button"
                    :disabled="!isTicketSelectable(s, sku)"
                    @click="pickConfigSku(editConfig, s, sku)"
                  >
                    <span>{{ sku.desc || ('票档 ' + sku.sku_id) }}</span>
                    <small>{{ skuBrief(s, sku) }}</small>
                  </button>
                </div>
              </div>
            </div>

            <div v-if="editConfig.sku_id" class="buyer-section">
              <div class="section-title">
                <h4>{{ updateIdBind === 0 ? '购票信息' : '购买人' }}</h4>
                <span>限购 {{ configLimit(editConfig) }} 张</span>
              </div>
              <div v-if="updateIdBind === 0" class="field-grid">
                <label class="field"><span>联系人</span><input v-model="editConfig.contact_name" class="input" placeholder="联系人姓名" /></label>
                <label class="field"><span>手机号</span><input v-model="editConfig.contact_tel" class="input" inputmode="tel" placeholder="11 位手机号" /></label>
                <label class="field">
                  <span>张数</span>
                  <input
                    v-model="editConfig.count"
                    class="input count-input"
                    type="text"
                    inputmode="numeric"
                    pattern="[0-9]*"
                    :placeholder="`1-${configLimit(editConfig)} 张`"
                    @input="sanitizeConfigCount(editConfig)"
                    @blur="clampConfigCount(editConfig)"
                  />
                </label>
              </div>
              <div v-else-if="selectedLookupTask.available_buyers?.length" class="buyer-grid">
                <button
                  v-for="b in selectedLookupTask.available_buyers"
                  :key="'ub'+b.id"
                  class="buyer-card"
                  :class="{ selected: editConfig.buyer_ids.includes(b.id) }"
                  type="button"
                  @click="toggleConfigBuyer(editConfig, b.id)"
                >
                  <b>{{ b.name }}</b>
                  <span>{{ buyerDetail(b) }}</span>
                </button>
              </div>
              <p class="msg ok">当前选择 {{ configOrderCount(editConfig, updateIdBind) }} 张。</p>
            </div>
          </div>

          <button class="btn primary" type="button" @click="updateTask" :disabled="updatingTask || !canUpdateTask">
            {{ updatingTask ? '提交中...' : '提交更新' }}
          </button>
          <div v-if="updateSuccessMsg" class="success">
            <b>上号成功！</b>
            <p>已提交抢票申请，当前状态：进行中。</p>
          </div>
          <p v-else-if="lookupMsg" class="msg" :class="lookupOk ? 'ok' : 'err'">{{ lookupMsg }}</p>
        </div>
      </section>
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, publicGeetestScriptUrl } from '../publicApi'
import { loadGeetestBootstrap } from '../geetestLoader'
import { isTicketSelectable } from '../ticketAvailability'
import { reconcileCatalogSelection } from '../ticketCatalogSelection'
import { createRefreshCoordinator } from '../refreshCoordinator'

const query = new URLSearchParams(window.location.search)
const requestedProjectId = String(query.get('id') || '')
const projectId = ref('')
const eventName = ref('')
const eventIdBind = ref(null)
const screens = ref([])
const salesDates = ref([])
const loadingEvent = ref(false)
const eventError = ref('')
const catalogTickets = ref([])
const catalogLoading = ref(false)
const catalogError = ref('')

const token = ref('')
const authorizationCode = ref('')
const authorizationToken = ref('')
const authorizationLoading = ref(false)
const authorizationError = ref('')
const account = ref(null)
const buyers = ref([])
const loginMode = ref('sms')
const smsPhone = ref('')
const smsPhoneTouched = ref(false)
const smsCode = ref('')
const smsCaptchaKey = ref('')
const smsSentPhone = ref('')
const smsSending = ref(false)
const smsLoggingIn = ref(false)
const smsCountdown = ref(0)
const smsMsg = ref('')
const smsMsgClass = ref('')
const qrUrl = ref('')
const qrImage = ref('')
const qrKey = ref('')
const qrMsg = ref('')
const qrClass = ref('')
const qrLoading = ref(false)
let qrTimer = null
let accountStatusTimer = null
let accountStatusPolls = 0
let smsCountdownTimer = null
let geetestInstance = null
let geetestScriptPromise = null
let publicTaskTimer = null
let publicTaskRefreshFailures = 0
let eventRequestSeq = 0
const PUBLIC_TASK_REFRESH_BASE_MS = 15_000
const PUBLIC_TASK_REFRESH_JITTER_MS = 5_000
const PUBLIC_TASK_REFRESH_MAX_MS = 60_000
const ACCOUNT_STATUS_REFRESH_MS = 3_000
const ACCOUNT_STATUS_MAX_POLLS = 16

let configSeq = 0
function emptyConfig(seed = {}) {
  return {
    client_id: `cfg-${Date.now()}-${configSeq++}`,
    screen_id: '',
    sku_id: '',
    sale_date: '',
    meta: {},
    buyer_ids: [],
    contact_name: '',
    contact_tel: '',
    count: 1,
    ...seed,
  }
}

const configs = ref([emptyConfig()])
const editConfig = ref(emptyConfig())
const xianyuOrder = ref('')
const submitting = ref(false)
const submitMsg = ref('')
const submitOk = ref(false)
const myTasks = ref([])
const lookupPhone = ref('')
const lookupLoading = ref(false)
const lookupMsg = ref('')
const lookupOk = ref(false)
const lookupTasks = ref([])
const selectedLookupTaskId = ref('')
const updateXianyuOrder = ref('')
const updateSuccessMsg = ref('')
const updatingTask = ref(false)

const userLabel = computed(() => account.value?.username || (account.value?.uid ? `uid=${account.value.uid}` : '已登录'))
const accountName = computed(() => account.value?.username || userLabel.value)
const accountUid = computed(() => account.value?.uid || '—')
const accountVipText = computed(() => {
  if (account.value?.profile_known === false) return '未知'
  return Number(account.value?.vip_status || account.value?.vipStatus || 0) ? '是' : '否'
})
const accountLevelText = computed(() => {
  if (account.value?.profile_known === false) return '未知'
  const level = account.value?.level ?? account.value?.level_info?.current_level ?? account.value?.levelInfo?.current_level
  return level !== undefined && level !== null && level !== '' ? String(level) : '未知'
})
const accountPhone = computed(() => {
  const phone = String(account.value?.phone || '').trim()
  if (phone) return phone
  const status = String(account.value?.phone_status || 'unknown')
  if (status === 'unbound') return '未绑定手机号'
  if (status === 'pending') return '获取中…'
  return '暂未获取'
})
const smsPhoneValid = computed(() => /^1[3-9]\d{9}$/.test(smsPhone.value))
const smsPhoneError = computed(() => {
  if (!smsPhoneTouched.value || smsPhoneValid.value) return ''
  return '请输入正确的 11 位中国大陆手机号'
})
const canSmsLogin = computed(() => {
  return Boolean(authorizationToken.value)
    && smsPhoneValid.value
    && smsSentPhone.value === smsPhone.value
    && Boolean(smsCaptchaKey.value)
    && /^\d{4,8}$/.test(smsCode.value)
})
const smsSendButtonText = computed(() => {
  if (smsSending.value) return '验证中...'
  if (smsCountdown.value > 0) return `${smsCountdown.value}s 后重发`
  return smsCaptchaKey.value ? '重新发送' : '发送验证码'
})
const selectedLookupTask = computed(() => lookupTasks.value.find(t => t.task_id === selectedLookupTaskId.value) || null)
const selectedCatalogTicket = computed(() => catalogTickets.value.find(ticket => String(ticket.project_id) === String(projectId.value)) || null)
const updateIdBind = computed(() => Number(eventIdBind.value ?? selectedLookupTask.value?.id_bind ?? 1))
const canSubmit = computed(() => {
  return Boolean(token.value && selectedCatalogTicket.value && configs.value.length && configs.value.every(cfg => isConfigValid(cfg, eventIdBind.value)))
})
const canUpdateTask = computed(() => {
  return Boolean(selectedLookupTask.value && isConfigValid(editConfig.value, updateIdBind.value))
})

function saleDateValue(item) {
  if (!item) return ''
  return typeof item === 'string' ? item : String(item.date || item.sale_date || '')
}

function screenKey(screen) {
  return [screen.sale_date || '', screen.screen_id].join(':')
}

function screenTitle(screen) {
  return [screen.sale_date, screen.name || `场次 ${screen.screen_id}`].filter(Boolean).join(' · ')
}

function skuBrief(screen, sku) {
  const status = sku?.sale_status || screen?.sale_status || '状态未知'
  const limit = Math.max(1, Number(sku?.max_per_order || 1) || 1)
  const price = sku?.price ? `${(sku.price / 100).toFixed(0)} 元` : ''
  const reason = sku?.reason || screen?.reason || ''
  if (!isTicketSelectable(screen, sku) && reason) return [price, status, reason].filter(Boolean).join(' · ')
  return [
    price,
    status,
    `限购 ${limit}`,
  ].filter(Boolean).join(' · ')
}

function buyerDetail(buyer) {
  return [buyer.personal_id || '身份证未返回', buyer.tel || '手机号未返回'].join(' · ')
}

function normalizeScreens(list) {
  const seen = new Set()
  const out = []
  for (const s of list || []) {
    const key = screenKey(s)
    if (seen.has(key)) continue
    seen.add(key)
    out.push(s)
  }
  return out
}

function reconcilePublishedSelection(tickets) {
  const current = {
    projectId: projectId.value,
    eventName: eventName.value,
    eventIdBind: eventIdBind.value,
    screens: screens.value,
    salesDates: salesDates.value,
    configs: configs.value,
  }
  const reconciled = reconcileCatalogSelection(current, tickets)
  if (reconciled === current) return
  eventRequestSeq += 1
  projectId.value = reconciled.projectId
  eventName.value = reconciled.eventName
  eventIdBind.value = reconciled.eventIdBind
  screens.value = reconciled.screens
  salesDates.value = reconciled.salesDates
  configs.value = [emptyConfig()]
  editConfig.value = emptyConfig()
  eventError.value = ''
  loadingEvent.value = false
  submitMsg.value = ''
}

async function loadCatalog() {
  catalogLoading.value = true
  catalogError.value = ''
  try {
    const result = await api.publicTicketCatalog()
    catalogTickets.value = result.tickets || []
    if (!selectedLookupTask.value) {
      reconcilePublishedSelection(catalogTickets.value)
    }
    if (
      !projectId.value
      && requestedProjectId
      && catalogTickets.value.some(ticket => String(ticket.project_id) === requestedProjectId)
    ) {
      projectId.value = requestedProjectId
    }
  } catch (error) {
    catalogError.value = error.message || '票务目录读取失败，请稍后重试'
  } finally {
    catalogLoading.value = false
  }
}

async function selectCatalogTicket(ticket) {
  projectId.value = String(ticket.project_id)
  eventName.value = ticket.display_name
  eventIdBind.value = null
  screens.value = []
  salesDates.value = []
  await loadEvent({ resetConfigs: true })
}

async function loadEvent(options = {}) {
  const { resetConfigs = false } = options
  const requestedProjectId = String(projectId.value)
  const requestSeq = ++eventRequestSeq
  loadingEvent.value = true
  eventError.value = ''
  try {
    const lookupAuth = !token.value && selectedLookupTask.value
      ? {
          lookup_task_id: selectedLookupTask.value.task_id,
          lookup_phone: lookupPhone.value.trim(),
        }
      : {}
    const first = await api.publicEventInfo(requestedProjectId, '', token.value, lookupAuth)
    if (requestSeq !== eventRequestSeq || String(projectId.value) !== requestedProjectId) return
    if (first.error) {
      eventError.value = first.error
      return
    }
    const catalogTicket = catalogTickets.value.find(ticket => String(ticket.project_id) === requestedProjectId)
    eventName.value = first.name || catalogTicket?.display_name || ''
    eventIdBind.value = Number(first.id_bind ?? 1)
    salesDates.value = first.sales_dates || []
    let combined = []
    const dates = salesDates.value.map(saleDateValue).filter(Boolean)
    if (Number(first.project_type || 1) === 2 && dates.length > 1) {
      const results = await Promise.all(dates.map(d => api.publicEventInfo(requestedProjectId, d, token.value, lookupAuth).catch(err => ({ error: err.message || String(err) }))))
      if (requestSeq !== eventRequestSeq || String(projectId.value) !== requestedProjectId) return
      for (const result of results) {
        if (result.error) continue
        combined.push(...(result.screens || []))
      }
    } else {
      combined = first.screens || []
    }
    screens.value = normalizeScreens(combined)
    if (resetConfigs) configs.value = [emptyConfig()]
    editConfig.value = emptyConfig()
  } catch (e) {
    if (requestSeq === eventRequestSeq) eventError.value = e.message || String(e)
  } finally {
    if (requestSeq === eventRequestSeq) loadingEvent.value = false
  }
}

function clearQrTimer() {
  if (qrTimer) clearInterval(qrTimer)
  qrTimer = null
}

function clearAccountStatusTimer() {
  if (accountStatusTimer) clearTimeout(accountStatusTimer)
  accountStatusTimer = null
}

function scheduleAccountStatusRefresh() {
  clearAccountStatusTimer()
  if (!token.value || account.value?.phone_status !== 'pending') return
  if (accountStatusPolls >= ACCOUNT_STATUS_MAX_POLLS) {
    account.value = { ...account.value, phone_status: 'unavailable' }
    return
  }
  accountStatusTimer = setTimeout(refreshAccountStatus, ACCOUNT_STATUS_REFRESH_MS)
}

async function refreshAccountStatus() {
  accountStatusTimer = null
  if (!token.value || account.value?.phone_status !== 'pending') return
  accountStatusPolls += 1
  try {
    const result = await api.publicBilibiliAccountStatus(token.value)
    if (result.account) account.value = { ...account.value, ...result.account }
  } catch {
    // 登录已经完成；资料补充失败只影响手机号展示，继续按上限重试。
  }
  scheduleAccountStatusRefresh()
}

function clearSmsCountdown() {
  if (smsCountdownTimer) clearInterval(smsCountdownTimer)
  smsCountdownTimer = null
  smsCountdown.value = 0
}

function startSmsCountdown(seconds = 60) {
  clearSmsCountdown()
  smsCountdown.value = seconds
  smsCountdownTimer = setInterval(() => {
    smsCountdown.value -= 1
    if (smsCountdown.value <= 0) clearSmsCountdown()
  }, 1000)
}

function switchLoginMode(mode) {
  if (!authorizationToken.value) return
  loginMode.value = mode
  if (mode === 'sms') clearQrTimer()
}

function sanitizeSmsPhone() {
  const normalized = String(smsPhone.value || '').replace(/\D/g, '').slice(0, 11)
  smsPhone.value = normalized
  if (smsSentPhone.value && smsSentPhone.value !== normalized) {
    smsCaptchaKey.value = ''
    smsSentPhone.value = ''
    smsCode.value = ''
    clearSmsCountdown()
  }
}

function sanitizeSmsCode() {
  smsCode.value = String(smsCode.value || '').replace(/\D/g, '').slice(0, 8)
}

function ensureGeetestScript() {
  if (typeof window.initGeetest === 'function') return Promise.resolve()
  if (geetestScriptPromise) return geetestScriptPromise
  geetestScriptPromise = loadGeetestBootstrap({
    urls: [
      publicGeetestScriptUrl,
      'https://static.geetest.com/static/tools/gt.js',
    ],
  }).catch(error => {
    geetestScriptPromise = null
    throw error
  })
  return geetestScriptPromise
}

async function runGeetest(captcha) {
  if (captcha?.captcha_type !== 'geetest' || !captcha?.geetest?.gt || !captcha?.geetest?.challenge) {
    throw new Error('B站返回了暂不支持的人机验证类型，请切换扫码登录')
  }
  await ensureGeetestScript()
  if (geetestInstance?.destroy) geetestInstance.destroy()
  return new Promise((resolve, reject) => {
    let settled = false
    const finish = (handler, value) => {
      if (settled) return
      settled = true
      handler(value)
    }
    window.initGeetest({
      gt: captcha.geetest.gt,
      challenge: captcha.geetest.challenge,
      offline: false,
      new_captcha: true,
      product: 'bind',
      width: '100%',
      https: true,
      lang: 'zh-cn',
    }, instance => {
      geetestInstance = instance
      instance.onReady(() => instance.verify())
      instance.onSuccess(() => {
        const validation = instance.getValidate?.()
        if (!validation) {
          finish(reject, new Error('人机验证结果无效，请重试'))
          return
        }
        finish(resolve, {
          challenge: validation.geetest_challenge,
          validate: validation.geetest_validate,
          seccode: validation.geetest_seccode,
        })
      })
      instance.onError(() => finish(reject, new Error('人机验证失败，请重试')))
      instance.onClose(() => finish(reject, new Error('已取消人机验证')))
    })
  })
}

async function sendSmsCode() {
  smsPhoneTouched.value = true
  if (!authorizationToken.value || !smsPhoneValid.value || smsSending.value || smsCountdown.value > 0) return
  smsSending.value = true
  smsCaptchaKey.value = ''
  smsSentPhone.value = ''
  smsMsg.value = '正在加载 B站人机验证...'
  smsMsgClass.value = ''
  try {
    const captcha = await api.publicSmsCaptcha(authorizationToken.value)
    const validation = await runGeetest(captcha)
    smsMsg.value = '验证通过，正在发送短信...'
    const result = await api.publicSmsSend({
      phone: smsPhone.value,
      captcha_token: captcha.captcha_token,
      authorization_token: authorizationToken.value,
      ...validation,
    })
    if (!result.sent) throw new Error(result.message || '验证码发送失败，请重试')
    smsCaptchaKey.value = result.captcha_key
    smsSentPhone.value = smsPhone.value
    smsMsg.value = '验证码已发送，请查看手机短信'
    smsMsgClass.value = 'ok'
    startSmsCountdown(60)
  } catch (e) {
    smsMsg.value = e.message || String(e)
    smsMsgClass.value = 'err'
  } finally {
    smsSending.value = false
  }
}

function applyPublicLogin(result) {
  token.value = result.token
  sessionStorage.setItem('bilibiliPublicSessionToken', result.token)
  account.value = result.account
  buyers.value = result.buyers || []
  accountStatusPolls = 0
  scheduleAccountStatusRefresh()
  loadMyTasks()
  if (projectId.value) loadEvent({ resetConfigs: true })
}

async function loginBySms() {
  smsPhoneTouched.value = true
  if (!authorizationToken.value) return
  if (!canSmsLogin.value || smsLoggingIn.value) {
    if (!smsCaptchaKey.value) {
      smsMsg.value = '请先获取短信验证码'
      smsMsgClass.value = 'err'
    }
    return
  }
  smsLoggingIn.value = true
  smsMsg.value = '正在登录 B站...'
  smsMsgClass.value = ''
  try {
    const result = await api.publicSmsLogin(smsPhone.value, smsCode.value, smsCaptchaKey.value, authorizationToken.value)
    if (result.status !== 0) {
      throw new Error(result.message || '短信登录失败，请重新获取验证码')
    }
    applyPublicLogin(result)
    smsMsg.value = '登录成功'
    smsMsgClass.value = 'ok'
  } catch (e) {
    smsMsg.value = e.message || String(e)
    smsMsgClass.value = 'err'
  } finally {
    smsLoggingIn.value = false
  }
}

async function startQr() {
  if (!authorizationToken.value) return
  qrLoading.value = true
  qrMsg.value = ''
  qrClass.value = ''
  try {
    const r = await api.publicQrGen(authorizationToken.value)
    qrUrl.value = r.url || ''
    qrImage.value = r.qr_data_url || ''
    qrKey.value = r.qrcode_key
    clearQrTimer()
    qrTimer = setInterval(pollQr, 2000)
    qrMsg.value = '请扫码并在手机上确认'
  } catch (e) {
    qrMsg.value = '二维码获取失败'
    qrClass.value = 'err'
  } finally {
    qrLoading.value = false
  }
}

async function pollQr() {
  if (!qrKey.value) return
  try {
    const r = await api.publicQrPoll(qrKey.value, authorizationToken.value)
    if (r.status === 0) {
      clearQrTimer()
      applyPublicLogin(r)
      qrMsg.value = '登录成功'
      qrClass.value = 'ok'
    } else if (r.status === 86090) {
      qrMsg.value = '已扫码，请在手机上确认'
    } else if (r.status === 86038) {
      qrMsg.value = '二维码已过期，请刷新'
      qrClass.value = 'err'
      clearQrTimer()
    } else {
      qrMsg.value = r.message || '等待扫码'
    }
  } catch (e) {
    if (e.status === 400 || e.status === 502) clearQrTimer()
    qrMsg.value = e.message || '登录轮询失败'
    qrClass.value = 'err'
  }
}

async function refreshBuyers() {
  if (!token.value) return
  const r = await api.publicBuyerList(token.value)
  buyers.value = r.buyers || []
}

function clearPublicSession() {
  clearAccountStatusTimer()
  accountStatusPolls = 0
  sessionStorage.removeItem('bilibiliPublicSessionToken')
  token.value = ''
  account.value = null
  buyers.value = []
  configs.value = [emptyConfig()]
  myTasks.value = []
  qrUrl.value = ''
  qrImage.value = ''
  qrKey.value = ''
  qrMsg.value = ''
  qrClass.value = ''
  smsPhone.value = ''
  smsPhoneTouched.value = false
  smsCode.value = ''
  smsCaptchaKey.value = ''
  smsSentPhone.value = ''
  smsMsg.value = ''
  smsMsgClass.value = ''
  clearSmsCountdown()
  clearQrTimer()
}

function isBrowserRefresh() {
  const navigation = performance.getEntriesByType?.('navigation')?.[0]
  return navigation?.type === 'reload' || performance.navigation?.type === 1
}

async function restorePublicLogin() {
  const savedToken = sessionStorage.getItem('bilibiliPublicSessionToken')
  if (!savedToken) return
  token.value = savedToken
  try {
    const result = await api.publicBilibiliAccountStatus(savedToken)
    account.value = result.account || null
  } catch {
    sessionStorage.removeItem('bilibiliPublicSessionToken')
    token.value = ''
    account.value = null
    buyers.value = []
    return
  }
  try {
    const result = await api.publicBuyerList(savedToken)
    buyers.value = result.buyers || []
  } catch {
    buyers.value = []
  }
  accountStatusPolls = 0
  scheduleAccountStatusRefresh()
  loadMyTasks().catch(() => {})
}

function invalidateAuthorization() {
  authorizationError.value = ''
  if (!authorizationToken.value) return
  authorizationToken.value = ''
  clearPublicSession()
}

async function verifyAuthorization() {
  if (authorizationLoading.value) return
  if (authorizationCode.value.length < 6) {
    authorizationError.value = '授权码错误'
    return
  }
  authorizationLoading.value = true
  authorizationError.value = ''
  try {
    const result = await api.publicAuthorizationVerify(authorizationCode.value)
    authorizationToken.value = result.authorization_token || ''
  } catch (error) {
    if (error.status === 401) authorizationError.value = '授权码错误'
    else if (error.status === 429) authorizationError.value = '操作频繁，请稍后再试'
    else authorizationError.value = '服务繁忙，请稍后重试'
  } finally {
    authorizationLoading.value = false
  }
}

async function logoutPublic() {
  const oldToken = token.value
  clearPublicSession()
  if (oldToken) {
    try { await api.publicLogout(oldToken) } catch { /* ignore */ }
  }
  authorizationToken.value = ''
}

function isConfigSku(cfg, screen, sku) {
  return String(cfg.screen_id) === String(screen.screen_id)
    && String(cfg.sku_id) === String(sku.sku_id)
    && String(cfg.sale_date || '') === String(screen.sale_date || sku.sale_date || '')
}

function pickConfigSku(cfg, screen, sku) {
  if (!isTicketSelectable(screen, sku)) return
  cfg.screen_id = String(screen.screen_id)
  cfg.sku_id = String(sku.sku_id)
  cfg.sale_date = String(sku.sale_date || screen.sale_date || '')
  cfg.meta = {
    screen_name: screen.name,
    sku_desc: sku.desc,
    price: sku.price || 0,
    sale_start: sku.sale_start || screen.sale_start || '',
    sale_status: sku.sale_status || screen.sale_status || '',
    max_per_order: Math.max(1, Number(sku.max_per_order || 1) || 1),
    selectable: true,
  }
  clampConfigCount(cfg)
  if (cfg.buyer_ids.length > configLimit(cfg)) cfg.buyer_ids = cfg.buyer_ids.slice(0, configLimit(cfg))
}

function configLimit(cfg) {
  return Math.max(1, Number(cfg.meta?.max_per_order || 1) || 1)
}

function clampConfigCount(cfg) {
  cfg.count = Math.max(1, Math.min(configLimit(cfg), Number(cfg.count || 1) || 1))
}

function sanitizeConfigCount(cfg) {
  const digits = String(cfg.count ?? '').replace(/\D/g, '')
  if (!digits) {
    cfg.count = ''
    return
  }
  const n = Number(digits) || 0
  if (n < 1) {
    cfg.count = ''
    return
  }
  const next = Math.min(configLimit(cfg), n)
  cfg.count = String(next)
}

function configOrderCount(cfg, idBind = eventIdBind.value) {
  if (Number(idBind) === 0) {
    const count = Number(cfg.count)
    return count > 0 ? Math.min(configLimit(cfg), count) : 0
  }
  return cfg.buyer_ids.length
}

function toggleConfigBuyer(cfg, id) {
  const i = cfg.buyer_ids.indexOf(id)
  if (i >= 0) cfg.buyer_ids.splice(i, 1)
  else if (configLimit(cfg) === 1) cfg.buyer_ids = [id]
  else if (cfg.buyer_ids.length < configLimit(cfg)) cfg.buyer_ids.push(id)
  else {
    submitOk.value = false
    submitMsg.value = `该票档限购 ${configLimit(cfg)} 张，不能再选择更多购买人`
  }
}

function isConfigValid(cfg, idBind = eventIdBind.value) {
  if (!cfg.screen_id || !cfg.sku_id || !cfg.meta?.selectable) return false
  if (Number(idBind) === 0) {
    const count = Number(cfg.count || 0)
    return Boolean(cfg.contact_name?.trim())
      && /^\d{11}$/.test(String(cfg.contact_tel || '').trim())
      && count > 0
      && count <= configLimit(cfg)
  }
  return cfg.buyer_ids.length > 0 && cfg.buyer_ids.length <= configLimit(cfg)
}

function configSummary(cfg) {
  if (!cfg.screen_id || !cfg.sku_id) return '未选择票务'
  const ticket = [
    cfg.sale_date,
    cfg.meta.screen_name,
    cfg.meta.sku_desc,
    cfg.meta.price ? `${(cfg.meta.price / 100).toFixed(0)}元/张` : '',
    `共 ${configOrderCount(cfg)} 张`,
  ].filter(Boolean).join(' · ')
  const buyer = selectedBuyerTextForConfig(cfg)
  return [ticket, buyer ? `购票人：${buyer}` : ''].filter(Boolean).join('；')
}

function selectedBuyerTextForConfig(cfg, idBind = eventIdBind.value) {
  if (Number(idBind) === 0) return [cfg.contact_name?.trim(), cfg.contact_tel?.trim(), `${configOrderCount(cfg, idBind)} 张`].filter(Boolean).join(' · ')
  const names = buyers.value
    .filter(b => cfg.buyer_ids.includes(b.id))
    .map(b => [b.name, b.personal_id, b.tel].filter(Boolean).join(' · '))
  return names.join('、') || '未选择购买人'
}

function payloadForConfig(cfg) {
  const idBind = configIdBind(cfg)
  return {
    token: token.value,
    project_id: Number(projectId.value),
    screen_id: Number(cfg.screen_id),
    sku_id: Number(cfg.sku_id),
    pay_money: Number(cfg.meta.price || 0) * configOrderCount(cfg),
    deadline: cfg.meta.sale_start || '',
    screen_name: cfg.meta.screen_name || '',
    sku_desc: cfg.meta.sku_desc || '',
    // 活动、场次、票档分字段保存；label 只承担活动名，避免管理卡片重复拼接。
    label: eventName.value,
    action: 'rush',
    id_bind: idBind,
    buyer_ids: idBind === 0 ? [] : cfg.buyer_ids,
    contact_name: cfg.contact_name?.trim() || '',
    contact_tel: cfg.contact_tel?.trim() || '',
    count: configOrderCount(cfg),
    prefill_phone: submitPhoneForConfig(cfg),
    xianyu_order_id: xianyuOrder.value.trim(),
    sale_date: cfg.sale_date || '',
  }
}

function configIdBind(cfg) {
  if (cfg.contact_name?.trim() && cfg.contact_tel?.trim() && Number(cfg.count || 0) > 0 && !cfg.buyer_ids.length) return 0
  return Number(eventIdBind.value ?? 1)
}

function submitPhoneForConfig(cfg) {
  if (configIdBind(cfg) === 0) return String(cfg.contact_tel || '').trim()
  const picked = buyers.value.find(b => cfg.buyer_ids.includes(b.id) && b.tel)
  return picked?.tel || ''
}

async function submitTask() {
  submitting.value = true
  submitMsg.value = ''
  submitOk.value = false
  try {
    if (!xianyuOrder.value.trim()) {
      throw new Error('请填写闲鱼订单号')
    }
    const valid = configs.value.filter(cfg => isConfigValid(cfg, eventIdBind.value))
    let createdCount = 0
    let updatedCount = 0
    let unchangedCount = 0
    for (let i = 0; i < valid.length; i += 1) {
      try {
        const result = await api.publicSubmitTask(payloadForConfig(valid[i]))
        if (result.updated) updatedCount += 1
        else if (result.duplicate) unchangedCount += 1
        else createdCount += 1
      } catch (e) {
        throw new Error(`配置 ${configs.value.indexOf(valid[i]) + 1} 提交失败：${e.message || e}`)
      }
    }
    submitOk.value = true
    const outcomes = [
      createdCount ? `已提交 ${createdCount} 个抢票配置` : '',
      updatedCount ? `已更新 ${updatedCount} 个原申请的闲鱼订单号` : '',
      unchangedCount ? `${unchangedCount} 个相同申请未重复提交` : '',
    ].filter(Boolean)
    submitMsg.value = `${outcomes.join('，')}。当前状态：进行中。`
    loadMyTasks()
  } catch (e) {
    submitMsg.value = e.message || String(e)
  } finally {
    submitting.value = false
  }
}

const myTasksRefreshCoordinator = createRefreshCoordinator(async () => {
  if (!token.value) return
  const r = await api.publicTasks(token.value)
  myTasks.value = r.tasks || []
})

function loadMyTasks() {
  return myTasksRefreshCoordinator.request()
}

function clearPublicTaskTimer() {
  if (publicTaskTimer) clearTimeout(publicTaskTimer)
  publicTaskTimer = null
}

function schedulePublicTaskRefresh() {
  clearPublicTaskTimer()
  const backoff = Math.min(
    PUBLIC_TASK_REFRESH_MAX_MS,
    PUBLIC_TASK_REFRESH_BASE_MS * (2 ** publicTaskRefreshFailures),
  )
  const delay = backoff + Math.floor(Math.random() * PUBLIC_TASK_REFRESH_JITTER_MS)
  publicTaskTimer = setTimeout(runPublicTaskRefresh, delay)
}

async function runPublicTaskRefresh() {
  if (document.hidden) return schedulePublicTaskRefresh()
  if (token.value) {
    try {
      await loadMyTasks()
      publicTaskRefreshFailures = 0
    } catch {
      publicTaskRefreshFailures = Math.min(publicTaskRefreshFailures + 1, 3)
    }
  }
  schedulePublicTaskRefresh()
}

function taskBuyerText(task) {
  const buyersText = (task.buyer_snapshot || [])
    .map(b => [b.name, b.personal_id, b.tel].filter(Boolean).join(' · '))
    .join('、')
  if (buyersText) return buyersText
  if (task.contact_name || task.contact_tel) return [task.contact_name, task.contact_tel, task.count ? `${task.count} 张` : ''].filter(Boolean).join(' · ')
  return '—'
}

async function queryTasks() {
  const lookupToken = token.value
  lookupLoading.value = true
  lookupMsg.value = ''
  lookupOk.value = false
  lookupTasks.value = []
  selectedLookupTaskId.value = ''
  updateSuccessMsg.value = ''
  try {
    const r = await api.publicQueryTasks(lookupPhone.value.trim(), lookupToken)
    if (token.value !== lookupToken) return
    lookupTasks.value = r.tasks || []
    lookupOk.value = true
    lookupMsg.value = lookupTasks.value.length
      ? `查询到 ${lookupTasks.value.length} 个抢票配置`
      : lookupToken ? '当前 B 站账号没有可更新的配置' : '未通过完整手机号找到配置。扫码提交过的配置，请登录原 B 站账号后查询。'
    if (lookupTasks.value.length) await selectLookupTask(lookupTasks.value[0])
  } catch (e) {
    if (token.value !== lookupToken) return
    lookupTasks.value = []
    lookupMsg.value = e.message || String(e)
  } finally {
    lookupLoading.value = false
  }
}

watch(token, () => {
  lookupTasks.value = []
  selectedLookupTaskId.value = ''
  lookupMsg.value = ''
  updateSuccessMsg.value = ''
})

async function selectLookupTask(task) {
  selectedLookupTaskId.value = task.task_id
  updateXianyuOrder.value = task.xianyu_order_id || ''
  updateSuccessMsg.value = ''
  if (task.project_id) {
    projectId.value = String(task.project_id)
    await loadEvent({ resetConfigs: false })
    const screen = screens.value.find(s => String(s.screen_id) === String(task.screen_id) && String(s.sale_date || '') === String(task.sale_date || ''))
      || screens.value.find(s => String(s.screen_id) === String(task.screen_id))
    const sku = screen?.skus?.find(x => String(x.sku_id) === String(task.sku_id))
    editConfig.value = emptyConfig({
      screen_id: String(task.screen_id || ''),
      sku_id: String(task.sku_id || ''),
      sale_date: String(task.sale_date || screen?.sale_date || ''),
      buyer_ids: [...(task.buyer_ids || [])],
      contact_name: task.contact_name || '',
      contact_tel: task.contact_tel || '',
      count: Math.max(1, Number(task.count || 1) || 1),
      meta: {
        screen_name: task.screen_name || screen?.name || '',
        sku_desc: task.sku_desc || sku?.desc || '',
        price: sku?.price || (task.count ? Math.floor(Number(task.pay_money || 0) / Number(task.count || 1)) : Number(task.pay_money || 0)),
        sale_start: task.deadline || sku?.sale_start || screen?.sale_start || '',
        sale_status: sku?.sale_status || task.ticket_status || '',
        max_per_order: Math.max(1, Number(sku?.max_per_order || task.max_per_order || 1) || 1),
        selectable: sku ? isTicketSelectable(screen, sku) : false,
      },
    })
    clampConfigCount(editConfig.value)
    if (editConfig.value.buyer_ids.length > configLimit(editConfig.value)) {
      editConfig.value.buyer_ids = editConfig.value.buyer_ids.slice(0, configLimit(editConfig.value))
    }
  }
}

async function updateTask() {
  if (!selectedLookupTask.value) return
  updatingTask.value = true
  lookupMsg.value = ''
  lookupOk.value = false
  updateSuccessMsg.value = ''
  if (!updateXianyuOrder.value.trim()) {
    lookupMsg.value = '请填写闲鱼订单号'
    updatingTask.value = false
    return
  }
  const idBind = editConfigIdBind()
  const updateCount = configOrderCount(editConfig.value, idBind)
  const payload = {
    authorization_token: authorizationToken.value,
    token: token.value,
    phone: token.value ? '' : lookupPhone.value.trim(),
    task_id: selectedLookupTask.value.task_id,
    xianyu_order_id: updateXianyuOrder.value.trim(),
    project_id: Number(projectId.value || selectedLookupTask.value.project_id || 0),
    screen_id: Number(editConfig.value.screen_id),
    sku_id: Number(editConfig.value.sku_id),
    pay_money: Number(editConfig.value.meta.price || 0) * updateCount,
    deadline: editConfig.value.meta.sale_start || selectedLookupTask.value.deadline || '',
    screen_name: editConfig.value.meta.screen_name || '',
    sku_desc: editConfig.value.meta.sku_desc || '',
    label: eventName.value,
    id_bind: idBind,
    buyer_ids: idBind === 0 ? [] : editConfig.value.buyer_ids,
    contact_name: editConfig.value.contact_name?.trim() || '',
    contact_tel: editConfig.value.contact_tel?.trim() || '',
    count: updateCount,
    prefill_phone: idBind === 0 ? editConfig.value.contact_tel?.trim() : '',
    sale_date: editConfig.value.sale_date || '',
  }
  try {
    const r = await api.publicUpdateTask(payload)
    const successText = `${r.message || '上号成功！'} 已提交抢票申请，当前状态：进行中。`
    lookupOk.value = true
    lookupMsg.value = successText
    updateSuccessMsg.value = successText
    await queryTasks()
    lookupMsg.value = successText
    updateSuccessMsg.value = successText
    if (token.value) loadMyTasks().catch(() => {})
  } catch (e) {
    lookupMsg.value = e.message || String(e)
  } finally {
    updatingTask.value = false
  }
}

function editConfigIdBind() {
  if (editConfig.value.contact_name?.trim() && editConfig.value.contact_tel?.trim() && Number(editConfig.value.count || 0) > 0 && !editConfig.value.buyer_ids.length) return 0
  return updateIdBind.value
}

onMounted(() => {
  myTasksRefreshCoordinator.start()
  document.title = 'bilibili抢票申请'
  // 刷新公共用户端应回到登录页；只移除本机令牌，不调用退出接口，
  // 避免把已经提交的申请或后台会话一并清掉。
  if (isBrowserRefresh()) clearPublicSession()
  else restorePublicLogin()
  loadCatalog()
  schedulePublicTaskRefresh()
})

onUnmounted(() => {
  myTasksRefreshCoordinator.stop()
  clearQrTimer()
  clearAccountStatusTimer()
  clearSmsCountdown()
  if (geetestInstance?.destroy) geetestInstance.destroy()
  clearPublicTaskTimer()
})
</script>

<style scoped>
.public-page {
  --panel: rgba(255, 255, 255, .86);
  --ink: #172033;
  --muted: #667085;
  --soft: #eef5fb;
  --line: #dbe7f3;
  --blue: #2c73e8;
  --cyan: #0f9fcb;
  --violet: #6657e8;
  --pink: #e75b9b;
  --ok: #0f8f83;
  --danger: #a94675;
  --shadow: 0 18px 48px rgba(42, 78, 122, .13);
  min-height: 100vh;
  min-height: 100dvh;
  color: var(--ink);
  font-size: 15px;
  line-height: 1.48;
  background:
    radial-gradient(circle at 12% -8%, rgba(15, 159, 203, .2), transparent 32%),
    radial-gradient(circle at 92% 2%, rgba(102, 87, 232, .16), transparent 30%),
    linear-gradient(180deg, #fffafd 0%, #f7fbff 48%, #f1f7ff 100%);
}
* { box-sizing: border-box; }
button, input, select { font: inherit; }
button { cursor: pointer; }
button:focus-visible, input:focus-visible, select:focus-visible {
  outline: 0;
  border-color: rgba(44, 115, 232, .56);
  box-shadow: 0 0 0 4px rgba(44, 115, 232, .16);
}
.shell {
  width: min(100%, 520px);
  margin: 0 auto;
  padding: 14px 12px 38px;
}
.login-only .shell {
  min-height: 100vh;
  min-height: 100dvh;
  display: grid;
  align-content: start;
  padding-top: clamp(18px, 6vh, 72px);
}
.topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.brand {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
}
.brand-mark {
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  border-radius: 14px;
  color: #fff;
  background: linear-gradient(135deg, var(--blue), var(--violet));
  font-weight: 900;
  box-shadow: 0 12px 24px rgba(44, 115, 232, .18);
}
.brand b, .brand span {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.brand b { font-size: 17px; line-height: 1.2; }
.brand span { color: var(--muted); font-size: 12px; }
.status-dot, .tag {
  display: inline-flex;
  align-items: center;
  min-height: 26px;
  padding: 4px 9px;
  border-radius: 999px;
  color: #096f68;
  background: rgba(15, 159, 143, .12);
  font-size: 12px;
  font-weight: var(--font-medium);
  white-space: nowrap;
}
.tag { color: #31506e; background: var(--soft); }
.panel {
  margin-bottom: 12px;
  padding: 16px;
  border: 1px solid rgba(255, 255, 255, .78);
  border-radius: 20px;
  background: var(--panel);
  box-shadow: var(--shadow);
  backdrop-filter: blur(16px);
}
h1, h2, h3, h4, p { margin: 0; }
h1 { font-size: 24px; line-height: 1.18; letter-spacing: 0; }
h2 { font-size: 18px; line-height: 1.3; letter-spacing: 0; }
h3 { font-size: 16px; line-height: 1.25; }
h4 { font-size: 14px; line-height: 1.3; }
.desc, .login-title p, .account-head p {
  margin-top: 4px;
  color: var(--muted);
  font-size: 13px;
}
.login-panel {
  padding: 18px;
  border-radius: 24px;
}
.login-title {
  text-align: center;
  margin-bottom: 12px;
}
.login-title h1 { font-size: 26px; }
.authorization-form {
  width: min(100%, 380px);
  display: grid;
  margin: 0 auto 14px;
}
.authorization-field { margin: 0; }
.authorization-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 88px;
  gap: 8px;
}
.authorization-input {
  letter-spacing: .04em;
  font-weight: 700;
}
.authorization-input.verified {
  color: #096f68;
  border-color: rgba(15, 143, 131, .4);
  background: rgba(255, 255, 255, .92);
}
.authorization-verify {
  min-width: 88px;
  color: #fff;
  border-color: transparent;
  background: linear-gradient(135deg, var(--blue), var(--violet));
}
.authorization-verify.verified,
.authorization-verify.verified:disabled {
  color: #096f68;
  border-color: rgba(15, 143, 131, .22);
  background: rgba(15, 159, 143, .12);
  opacity: 1;
}
.authorization-error { margin: 8px 0 0; }
.login-tabs {
  width: min(100%, 380px);
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  padding: 2px;
  margin: 0 auto 12px;
  border-radius: 14px;
  background: rgba(238, 245, 251, .78);
}
.tab {
  min-height: 44px;
  border: 1px solid transparent;
  border-radius: 12px;
  color: #61708a;
  background: transparent;
  font-size: 14px;
  font-weight: 800;
}
.tab.active {
  color: #fff;
  background: linear-gradient(135deg, var(--blue), var(--violet));
  box-shadow: 0 12px 24px rgba(44, 115, 232, .18);
}
.tab:disabled {
  opacity: .46;
  cursor: not-allowed;
}
.login-body {
  display: grid;
  align-content: start;
  justify-items: center;
  gap: 12px;
  text-align: center;
}
.sms-login-body {
  width: min(100%, 380px);
  margin: 0 auto;
  justify-items: stretch;
  gap: 10px;
  text-align: left;
}
.qr-login-body {
  gap: 10px;
}
.qr-login-body h2 {
  font-size: 16px;
}
.sms-field {
  width: 100%;
  margin: 0;
}
.phone-input {
  display: grid;
  grid-template-columns: 58px minmax(0, 1fr);
}
.phone-input > span {
  min-height: 44px;
  display: grid;
  place-items: center;
  border: 1px solid var(--line);
  border-right: 0;
  border-radius: 14px 0 0 14px;
  color: #475467;
  background: var(--soft);
  font-size: 14px;
}
.phone-input .input {
  border-radius: 0 14px 14px 0;
}
.input.invalid {
  border-color: var(--danger);
}
.field-error {
  color: var(--danger);
  font-size: 12px;
  font-weight: 650;
}
.sms-code-line {
  grid-template-columns: minmax(0, 1fr) minmax(116px, auto);
}
.sms-send {
  min-height: 44px;
  white-space: nowrap;
}
.sms-login-body .login-msg {
  text-align: center;
}
.qr {
  width: 116px;
  aspect-ratio: 1;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: #fff;
  box-shadow: 0 10px 22px rgba(23, 32, 51, .08);
}
.qr-large {
  width: clamp(176px, 52vw, 210px);
  padding: 10px;
  border-radius: 18px;
}
.qr img { width: 100%; height: 100%; display: block; border-radius: 12px; }
.qr-grid {
  width: 100%;
  height: 100%;
  display: grid;
  grid-template-columns: repeat(8, 1fr);
  gap: 5px;
}
.qr-grid span { border-radius: 4px; background: #121826; }
.qr-grid span:nth-child(2n) { opacity: .24; }
.qr-grid span:nth-child(5n) { background: var(--blue); opacity: .9; }
.qr-grid span:nth-child(7n) { background: var(--pink); opacity: .86; }
.btn {
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 13px;
  border: 1px solid var(--line);
  border-radius: 13px;
  color: var(--ink);
  background: #fff;
  font-size: 14px;
  font-weight: var(--font-semibold);
  transition: transform .16s ease, border-color .16s ease, background .16s ease;
}
.btn:hover { border-color: rgba(44, 115, 232, .42); }
.btn:active { transform: scale(.98); }
.btn:disabled { opacity: .5; cursor: not-allowed; }
.btn.primary {
  width: 100%;
  color: #fff;
  border-color: transparent;
  background: linear-gradient(135deg, var(--blue), var(--violet));
  box-shadow: 0 14px 28px rgba(44, 115, 232, .2);
}
.btn.small { min-height: 38px; padding: 7px 11px; font-size: 13px; }
.login-action { max-width: 320px; }
.mini-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
}
.account-head, .head, .config-head, .section-title {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.account-lines {
  display: grid;
  gap: 8px;
  margin-top: 14px;
}
.account-lines div {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 10px;
}
.account-lines span,
.row span {
  color: var(--muted);
  font-weight: 730;
}
.account-lines strong,
.row strong {
  overflow-wrap: anywhere;
}
.field {
  display: grid;
  gap: 6px;
  margin-bottom: 10px;
  color: var(--muted);
  font-size: 13px;
  font-weight: var(--font-medium);
}
.required {
  color: var(--danger);
  font-weight: 900;
}
.input, input, select {
  width: 100%;
  height: 44px;
  padding: 0 13px;
  border: 1px solid var(--line);
  border-radius: 14px;
  color: var(--ink);
  background: #fff;
  font-weight: 400;
}
.form-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
}
.catalog-refresh { min-height: 44px; flex: 0 0 auto; }
.catalog-ticket-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  margin-top: 12px;
}
.catalog-ticket {
  min-width: 0;
  min-height: 66px;
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 15px;
  color: var(--ink);
  background: rgba(255, 255, 255, .82);
  text-align: left;
  touch-action: manipulation;
  transition: transform .16s ease, border-color .16s ease, background .16s ease;
}
.catalog-ticket:hover { border-color: rgba(44, 115, 232, .42); }
.catalog-ticket:active { transform: scale(.985); }
.catalog-ticket.selected {
  color: #1b55bd;
  border-color: rgba(44, 115, 232, .5);
  background: rgba(44, 115, 232, .08);
}
.catalog-ticket:disabled { cursor: wait; opacity: .72; }
.catalog-ticket-icon {
  width: 38px;
  height: 38px;
  display: grid;
  place-items: center;
  border-radius: 12px;
  color: var(--violet);
  background: rgba(102, 87, 232, .1);
}
.catalog-ticket-icon svg {
  width: 21px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}
.catalog-ticket-copy { min-width: 0; }
.catalog-ticket-copy b,
.catalog-ticket-copy small {
  display: block;
  overflow-wrap: anywhere;
}
.catalog-ticket-copy b { font-size: 14px; }
.catalog-ticket-copy small {
  margin-top: 2px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 650;
}
.catalog-ticket-arrow { color: var(--muted); font-size: 24px; line-height: 1; }
.catalog-state {
  min-height: 76px;
  display: grid;
  place-items: center;
  align-content: center;
  gap: 3px;
  margin-top: 12px;
  padding: 14px;
  border: 1px dashed var(--line);
  border-radius: 15px;
  color: var(--muted);
  background: rgba(238, 245, 251, .46);
  text-align: center;
  font-size: 13px;
}
.catalog-state b { color: var(--ink); font-size: 14px; }
.catalog-state span { font-size: 12px; }
.event-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin: 10px 0 12px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 15px;
  background: rgba(255, 255, 255, .68);
}
.event-title b { min-width: 0; overflow-wrap: anywhere; }
.event-title span { color: var(--muted); font-size: 12px; font-weight: 760; white-space: nowrap; }
.config-stack, .sku-stack, .buyer-grid {
  display: grid;
  gap: 10px;
}
.config-card {
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: rgba(255, 255, 255, .72);
}
.sku-group { display: grid; gap: 7px; }
.sku-group h4 { color: #41546f; }
.choice-grid, .field-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.choice {
  min-height: 48px;
  display: grid;
  gap: 4px;
  align-content: center;
  padding: 10px 11px;
  border: 1px solid var(--line);
  border-radius: 14px;
  color: var(--ink);
  background: #fff;
  text-align: left;
  font-weight: 760;
}
.choice span,
.choice small {
  overflow-wrap: anywhere;
}
.choice small {
  color: var(--muted);
  font-size: 12px;
  font-weight: 650;
}
.choice.selected {
  border-color: rgba(44, 115, 232, .5);
  background: rgba(44, 115, 232, .08);
  color: #1b55bd;
}
.choice.unavailable {
  color: #7b8798;
  background: rgba(238, 245, 251, .74);
  border-color: rgba(213, 224, 237, .9);
}
.choice:disabled {
  cursor: not-allowed;
  opacity: .72;
}
.buyer-section {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
}
.section-title {
  align-items: center;
  margin-bottom: 8px;
}
.section-title span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.buyer-card {
  width: 100%;
  min-height: 54px;
  display: grid;
  gap: 2px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
  text-align: left;
}
.buyer-card span { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.buyer-card.selected {
  color: #1b55bd;
  border-color: rgba(44, 115, 232, .5);
  background: rgba(44, 115, 232, .08);
}
.summary {
  display: grid;
  gap: 7px;
  margin: 10px 0;
  color: var(--muted);
  font-size: 13px;
}
.summary strong { color: var(--ink); }
.meta {
  display: grid;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 15px;
  background: rgba(255, 255, 255, .66);
}
.row {
  display: grid;
  grid-template-columns: 84px minmax(0, 1fr);
  gap: 10px;
  min-height: 42px;
  align-items: center;
  padding: 9px 11px;
  border-top: 1px solid var(--line);
}
.row:first-child { border-top: 0; }
.success {
  margin-top: 10px;
  padding: 12px;
  border: 1px solid rgba(15, 159, 143, .24);
  border-radius: 15px;
  color: #075f59;
  background: linear-gradient(135deg, rgba(15, 159, 143, .12), rgba(44, 115, 232, .08));
}
.success.error {
  color: var(--danger);
  border-color: rgba(169, 70, 117, .22);
  background: rgba(169, 70, 117, .08);
}
.success b { display: block; margin-bottom: 2px; font-size: 16px; }
.success p { color: inherit; font-size: 13px; }
.msg { margin-top: 8px; color: var(--muted); font-size: 13px; }
.msg.ok { color: var(--ok); }
.msg.err { color: var(--danger); }
.login-msg { min-height: 20px; margin-top: 0; }
.lookup {
  margin-top: 14px;
  border-color: rgba(15, 159, 203, .22);
  background:
    linear-gradient(135deg, rgba(255, 255, 255, .88), rgba(239, 251, 255, .8)),
    radial-gradient(circle at 100% 0%, rgba(15, 159, 203, .12), transparent 36%);
}
.lookup-result { margin-top: 10px; }
.lookup-result .meta { border-radius: 12px; }
.lookup-result .row {
  grid-template-columns: 72px minmax(0, 1fr);
  gap: 8px;
  min-height: 36px;
  padding: 6px 10px;
  font-size: 13px;
  line-height: 1.4;
}
.lookup-result .row span { font-size: 13px; }
.lookup-result .row strong {
  min-width: 0;
  font-size: 14px;
  overflow-wrap: anywhere;
}
.lookup-search-line { margin-top: 10px; }
.lookup-search-line.account-lookup { grid-template-columns: 1fr; }
.account-lookup .btn { justify-self: start; }
.lookup-edit { margin-top: 12px; }
.lookup-config { margin-top: 12px; }
.task-tabs {
  display: flex;
  gap: 8px;
  overflow-x: auto;
  margin-top: 10px;
  padding-bottom: 2px;
}
.task-tab {
  min-height: 34px;
  padding: 6px 10px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--muted);
  background: #fff;
  white-space: nowrap;
  font-weight: 760;
}
.task-tab.active {
  color: #fff;
  border-color: transparent;
  background: linear-gradient(135deg, var(--blue), var(--violet));
}
@media (max-width: 420px) {
  .shell { padding-inline: 10px; }
  .catalog-ticket-grid, .choice-grid, .field-grid { grid-template-columns: 1fr; }
  .account-head, .head { align-items: stretch; flex-direction: column; }
  .mini-actions { justify-content: flex-start; }
  .row { grid-template-columns: 72px minmax(0, 1fr); }
  .login-title h1 { font-size: 27px; }
}
@media (prefers-reduced-motion: reduce) {
  .public-page *, .public-page *::before, .public-page *::after { transition: none !important; }
}
</style>

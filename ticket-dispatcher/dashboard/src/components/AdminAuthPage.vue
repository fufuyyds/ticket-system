<template>
  <div class="auth-page">
    <header class="auth-header">
      <div class="auth-header-inner">
        <router-link class="brand" to="/login" aria-label="票务后台登录首页">
          <span class="brand-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3a2 2 0 0 0 0 4v3a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-3a2 2 0 0 0 0-4V7Z"/>
              <path d="M14 5v3m0 3v2m0 3v3"/>
            </svg>
          </span>
          <span>票务后台</span><small class="brand-context">管理端</small>
        </router-link>
        <nav class="auth-nav" aria-label="账号入口">
          <router-link to="/login" :class="{ active: loginMode }" :aria-current="loginMode ? 'page' : undefined">登录</router-link>
          <router-link to="/register" :class="{ active: registering }" :aria-current="registering ? 'page' : undefined">注册</router-link>
          <router-link to="/forgot-password" :class="{ active: resettingPassword }" :aria-current="resettingPassword ? 'page' : undefined">找回密码</router-link>
        </nav>
      </div>
    </header>

    <main class="auth-main">
      <section class="auth-card" :class="{ 'register-card': registering }" aria-labelledby="auth-page-title">
        <div class="auth-intro">
          <span class="auth-intro-icon" aria-hidden="true">
            <svg viewBox="0 0 24 24">
              <template v-if="registering"><circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0M18 8v6m-3-3h6"/></template>
              <template v-else-if="resettingPassword"><circle cx="8" cy="9" r="4"/><path d="m11 12 8 8m-4-4 2-2m0 4 2-2"/></template>
              <template v-else><path d="M13 5h6v14h-6M4 12h11m-4-4 4 4-4 4"/></template>
            </svg>
          </span>
          <div><h1 id="auth-page-title">{{ pageTitle }}</h1><p>{{ pageDescription }}</p></div>
        </div>
        <form v-if="loginMode" class="auth-form login-form" @submit.prevent="submitLogin">
          <label class="field">
            <span>邮箱</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/></svg>
              <input
                v-model.trim="login.email"
                name="email"
                type="email"
                autocomplete="email"
                inputmode="email"
                placeholder="请输入邮箱"
                required
              >
            </span>
          </label>

          <label class="field">
            <span>密码</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
              <input
                v-model="login.password"
                name="password"
                :type="showPassword ? 'text' : 'password'"
                autocomplete="current-password"
                placeholder="请输入密码"
                required
              >
              <button class="icon-button" type="button" :aria-pressed="showPassword" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/><path v-if="showPassword" d="m4 4 16 16"/></svg>
              </button>
            </span>
          </label>

          <div class="form-options">
            <label class="remember">
              <input v-model="rememberPassword" type="checkbox">
              <span title="下次打开时保持登录，无需再次输入密码">保持登录</span>
            </label>
            <span class="text-actions">
              <router-link to="/forgot-password">忘记密码？</router-link>
            </span>
          </div>

          <p v-if="message" class="form-message" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? '正在登录…' : '登录后台' }}
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M14 7l5 5-5 5"/></svg>
          </button>

          <p class="switch-auth">还没有账号？<router-link to="/register">创建账号</router-link></p>
        </form>

        <form v-else-if="registering" class="auth-form register-form" @submit.prevent="submitRegistration">
          <div class="field-grid">
            <label class="field">
              <span>用户名</span>
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M5 21a7 7 0 0 1 14 0"/></svg>
                <input v-model.trim="registration.username" autocomplete="username" minlength="2" maxlength="20" placeholder="2–20 位中英文字符" required>
              </span>
            </label>
            <label class="field">
              <span>邮箱</span>
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/></svg>
                <input v-model.trim="registration.email" type="email" autocomplete="email" inputmode="email" placeholder="name@example.com" required>
              </span>
            </label>
          </div>

          <label class="field">
            <span>邀请码</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8.5h16v11H4z"/><path d="M8 8.5V6a4 4 0 0 1 8 0v2.5M9 14h6"/></svg>
              <input
                v-model.trim="registration.invitationCode"
                type="text"
                inputmode="text"
                autocomplete="one-time-code"
                minlength="6"
                maxlength="6"
                pattern="(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9]{6}"
                placeholder="6 位，需包含字母和数字"
                required
                @input="registration.invitationCode = registration.invitationCode.toUpperCase()"
              >
            </span>
          </label>

          <label class="field">
            <span>邮箱验证码</span>
            <span class="code-row">
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h4"/></svg>
                <input v-model.trim="registration.code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" placeholder="6 位验证码" required>
              </span>
              <button type="button" :disabled="!canSendRegistrationCode" @click="sendRegistrationCode">
                {{ countdown ? `${countdown}s 后重发` : sendingCode ? '正在安全验证…' : '发送验证码' }}
              </button>
            </span>
          </label>

          <div class="field-grid">
            <label class="field">
              <span>设置密码</span>
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
                <input v-model="registration.password" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="至少 12 位" required>
              </span>
            </label>
            <label class="field">
              <span>确认密码</span>
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5.5 6v5.3c0 4 2.6 7.7 6.5 9.2 3.9-1.5 6.5-5.2 6.5-9.2V6L12 3Z"/><path d="m9 12 2 2 4-4"/></svg>
                <input v-model="registration.confirmPassword" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="再次输入密码" required>
              </span>
            </label>
          </div>

          <div class="role-note">
            <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M5 21a7 7 0 0 1 14 0"/></svg>
            <span>账号的代理层级由邀请码自动确定</span>
          </div>

          <p v-if="message" class="form-message" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? '正在注册…' : '创建账号' }}
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M14 7l5 5-5 5"/></svg>
          </button>

          <p class="switch-auth">已有账号？<router-link to="/login">返回登录</router-link></p>
        </form>

        <form v-else class="auth-form login-form" @submit.prevent="submitPasswordReset">
          <label class="field">
            <span>注册邮箱</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/></svg>
              <input
                v-model.trim="passwordReset.email"
                type="email"
                autocomplete="email"
                inputmode="email"
                placeholder="请输入注册邮箱"
                required
              >
            </span>
          </label>

          <label class="field">
            <span>邮箱验证码</span>
            <span class="code-row">
              <span class="input-shell">
                <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h4"/></svg>
                <input v-model.trim="passwordReset.code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" pattern="[0-9]{6}" placeholder="6 位验证码" required>
              </span>
              <button type="button" :disabled="!canSendResetCode" @click="sendPasswordResetCode">
                {{ countdown ? `${countdown}s 后重发` : sendingCode ? '正在安全验证…' : '发送验证码' }}
              </button>
            </span>
          </label>

          <label class="field">
            <span>新密码</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
              <input v-model="passwordReset.password" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="至少 12 位" required>
            </span>
          </label>

          <label class="field">
            <span>确认新密码</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5.5 6v5.3c0 4 2.6 7.7 6.5 9.2 3.9-1.5 6.5-5.2 6.5-9.2V6L12 3Z"/><path d="m9 12 2 2 4-4"/></svg>
              <input v-model="passwordReset.confirmPassword" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="再次输入新密码" required>
            </span>
          </label>

          <p v-if="message" class="form-message" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? '正在重置…' : '重置密码' }}
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M14 7l5 5-5 5"/></svg>
          </button>

          <p class="switch-auth">想起密码了？<router-link to="/login">返回登录</router-link></p>
        </form>
      </section>
    </main>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { adminGeetest4ScriptUrl, api } from '../api'
import { loadGeetest4 } from '../geetest4Loader'
import { safeAdminRedirect } from '../safeRedirect'

const route = useRoute()
const router = useRouter()
const registering = computed(() => route.name === 'register')
const resettingPassword = computed(() => route.name === 'forgot-password')
const loginMode = computed(() => !registering.value && !resettingPassword.value)
const pageTitle = computed(() => {
  if (registering.value) return '创建账号'
  if (resettingPassword.value) return '找回密码'
  return '登录后台'
})
const pageDescription = computed(() => {
  if (registering.value) return '填写邀请码并验证邮箱，创建你的管理账号。'
  if (resettingPassword.value) return '验证注册邮箱，为账号设置新的登录密码。'
  return '使用邮箱登录，管理任务、账号与收益。'
})
const submitting = ref(false)
const sendingCode = ref(false)
const countdown = ref(0)
const message = ref('')
const messageType = ref('info')
const showPassword = ref(false)
const rememberPassword = ref(false)
let countdownTimer = null

const login = reactive({
  email: '',
  password: '',
})
const registration = reactive({
  username: '',
  email: '',
  invitationCode: '',
  code: '',
  password: '',
  confirmPassword: '',
})
const passwordReset = reactive({
  email: '',
  code: '',
  password: '',
  confirmPassword: '',
})
const geetestReady = ref(false)
const geetestLoading = ref(false)
let geetestInstance = null
let geetestLoadedScene = ''
let geetestInitPromise = null
let pendingGeetest = null

const canSendRegistrationCode = computed(() => (
  !sendingCode.value
  && countdown.value === 0
  && registration.username.length >= 2
  && registration.email.includes('@')
  && /^(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9]{6}$/.test(registration.invitationCode)
))
const canSendResetCode = computed(() => (
  !sendingCode.value
  && countdown.value === 0
  && passwordReset.email.includes('@')
))

function setMessage(text, type = 'info') {
  message.value = text
  messageType.value = type
}

function rejectPendingGeetest(error) {
  if (!pendingGeetest) return
  const pending = pendingGeetest
  pendingGeetest = null
  pending.reject(error)
}

function destroyGeetest() {
  rejectPendingGeetest(new Error('验证已取消'))
  geetestInstance?.destroy?.()
  geetestInstance = null
  geetestLoadedScene = ''
  geetestInitPromise = null
  geetestReady.value = false
}

async function initializeGeetest(scene) {
  if (geetestInstance && geetestLoadedScene === scene) return
  if (geetestInitPromise && geetestLoadedScene === scene) return geetestInitPromise
  destroyGeetest()
  geetestLoadedScene = scene
  geetestLoading.value = true
  geetestInitPromise = (async () => {
    const config = await api.authGeetestConfig(scene)
    if (!config.configured || !config.captcha_id) throw new Error('极验服务尚未配置')
    await loadGeetest4({
      urls: [adminGeetest4ScriptUrl, 'https://static.geetest.com/v4/gt4.js'],
    })
    await new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => reject(new Error('极验初始化超时')), 12000)
      window.initGeetest4({
        captchaId: config.captcha_id,
        product: 'bind',
        language: 'zho',
      }, instance => {
        window.clearTimeout(timer)
        geetestInstance = instance
        instance.onSuccess(() => {
          const result = instance.getValidate()
          if (!pendingGeetest) {
            instance.reset?.()
            return
          }
          if (!result) {
            rejectPendingGeetest(new Error('极验结果无效，请重新验证'))
            return
          }
          const pending = pendingGeetest
          pendingGeetest = null
          pending.resolve(result)
        })
        instance.onError(() => {
          rejectPendingGeetest(new Error('极验组件异常，请刷新后重试'))
        })
        instance.onClose(() => {
          rejectPendingGeetest(new Error('请完成极验验证后再继续'))
        })
        resolve()
      })
    })
    geetestReady.value = true
  })()
  try {
    await geetestInitPromise
  } catch (error) {
    geetestInitPromise = null
    geetestLoadedScene = ''
    throw error
  } finally {
    geetestLoading.value = false
  }
}

async function runGeetest(scene) {
  await initializeGeetest(scene)
  if (!geetestInstance || !geetestReady.value) throw new Error('极验服务不可用')
  return new Promise((resolve, reject) => {
    pendingGeetest = { resolve, reject }
    geetestInstance.showCaptcha()
  })
}

function resetGeetestChallenge() {
  geetestInstance?.reset?.()
}

function startCountdown() {
  countdown.value = 60
  if (countdownTimer) window.clearInterval(countdownTimer)
  countdownTimer = window.setInterval(() => {
    countdown.value -= 1
    if (countdown.value <= 0) {
      window.clearInterval(countdownTimer)
      countdownTimer = null
    }
  }, 1000)
}

async function sendRegistrationCode() {
  if (!canSendRegistrationCode.value) return
  sendingCode.value = true
  setMessage('')
  try {
    const geetest = await runGeetest('register')
    const result = await api.authRegistrationCode({
      username: registration.username,
      email: registration.email,
      invitation_code: registration.invitationCode.toUpperCase(),
      geetest,
    })
    setMessage(result.debug_code ? `开发验证码：${result.debug_code}` : '验证码已发送，请检查邮箱')
    startCountdown()
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    resetGeetestChallenge()
    sendingCode.value = false
  }
}

async function submitLogin() {
  submitting.value = true
  setMessage('')
  try {
    const geetest = await runGeetest('login')
    await api.authLogin({
      email: login.email,
      password: login.password,
      remember_password: rememberPassword.value,
      geetest,
    })
    await router.replace(safeAdminRedirect(route.query.redirect))
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    resetGeetestChallenge()
    submitting.value = false
  }
}

async function submitRegistration() {
  if (registration.password !== registration.confirmPassword) {
    setMessage('两次输入的密码不一致', 'error')
    return
  }
  submitting.value = true
  setMessage('')
  try {
    await api.authRegister({
      username: registration.username,
      email: registration.email,
      password: registration.password,
      code: registration.code,
      invitation_code: registration.invitationCode.toUpperCase(),
    })
    await router.replace({ name: 'login', query: { registered: '1' } })
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    submitting.value = false
  }
}

async function sendPasswordResetCode() {
  if (!canSendResetCode.value) return
  sendingCode.value = true
  setMessage('')
  try {
    const geetest = await runGeetest('login')
    const result = await api.authPasswordResetCode({
      email: passwordReset.email,
      geetest,
    })
    setMessage(result.debug_code ? `开发验证码：${result.debug_code}` : '如果该邮箱已注册，验证码将发送到该邮箱')
    startCountdown()
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    resetGeetestChallenge()
    sendingCode.value = false
  }
}

async function submitPasswordReset() {
  if (passwordReset.password !== passwordReset.confirmPassword) {
    setMessage('两次输入的新密码不一致', 'error')
    return
  }
  submitting.value = true
  setMessage('')
  try {
    await api.authPasswordReset({
      email: passwordReset.email,
      code: passwordReset.code,
      password: passwordReset.password,
    })
    await router.replace({ name: 'login', query: { reset: '1' } })
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    submitting.value = false
  }
}

watch(() => route.name, () => {
  setMessage('')
  countdown.value = 0
  if (countdownTimer) {
    window.clearInterval(countdownTimer)
    countdownTimer = null
  }
  destroyGeetest()
})

onMounted(() => {
  localStorage.removeItem('ticket-dispatcher.admin-email')
  if (route.query.registered === '1') setMessage('注册成功，请使用邮箱登录')
  if (route.query.reset === '1') setMessage('密码重置成功，请使用新密码登录')
})

onBeforeUnmount(() => {
  if (countdownTimer) window.clearInterval(countdownTimer)
  destroyGeetest()
})
</script>

<style scoped>
.auth-page {
  min-height: 100dvh;
  font-size: 14px;
  font-weight: 400;
  background:
    radial-gradient(ellipse at 12% 8%, rgba(43,187,216,.09), transparent 40%),
    radial-gradient(ellipse at 90% 88%, rgba(112,87,232,.06), transparent 42%),
    var(--bg);
}
.auth-header {
  height: 64px;
  position: sticky;
  top: 0;
  z-index: 10;
  border-bottom: 1px solid var(--border);
  background: rgba(255,255,255,.96);
  backdrop-filter: blur(16px);
}
.auth-header-inner {
  width: min(1420px, calc(100% - 48px));
  min-height: 63px;
  margin: 0 auto;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.brand { display: inline-flex; align-items: center; flex-shrink: 0; gap: 8px; color: var(--ink); text-decoration: none; font-size: 16px; font-weight: 500; white-space: nowrap; }
.brand-icon { display: inline-flex; width: 21px; height: 21px; color: var(--blue); }
.brand-icon svg { width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.brand-context { margin-left: 4px; padding: 2px 7px; border-radius: 6px; color: var(--muted); background: var(--bg); font-size: 12px; font-weight: 400; }
.auth-nav { display: flex; align-items: center; gap: 4px; }
.auth-nav a { min-height: 44px; display: inline-flex; align-items: center; justify-content: center; padding: 8px 14px; border-radius: 10px; color: var(--muted); font-size: 14px; font-weight: 400; text-decoration: none; white-space: nowrap; }
.auth-nav a:hover { color: var(--ink); background: rgba(102,112,133,.06); }
.auth-nav a.active { color: var(--blue); background: var(--soft-blue); font-weight: 500; }
.auth-main { min-height: calc(100dvh - 64px); width: 100%; display: grid; place-items: center; padding: 48px 24px 64px; }
.auth-card { width: min(480px,100%); min-width: 0; padding: 32px; border: 1px solid var(--border); border-radius: 20px; background: var(--solid-card); box-shadow: 0 12px 36px rgba(32,54,86,.07); }
.auth-card.register-card { width: min(640px,100%); }
.auth-intro { display: flex; align-items: flex-start; gap: 12px; margin-bottom: 28px; }
.auth-intro-icon { flex: 0 0 auto; width: 40px; height: 40px; margin-top: 1px; display: grid; place-items: center; border: 1px solid rgba(36,87,214,.08); border-radius: 12px; color: var(--blue); background: var(--soft-blue); }
.auth-intro-icon svg { width: 22px; height: 22px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.auth-intro > div { min-width: 0; }
.auth-intro h1 { margin: 0; color: var(--ink); font-size: 30px; font-weight: 600; line-height: 1.25; letter-spacing: -.02em; }
.auth-intro p { margin: 8px 0 0; color: var(--muted); font-size: 14px; font-weight: 400; line-height: 1.6; }
.auth-form { display: grid; gap: 18px; }
.field { min-width: 0; display: grid; gap: 8px; color: var(--ink); font-size: 14px; font-weight: 500; }
.field-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 16px; }
.input-shell { min-width: 0; min-height: 48px; display: flex; align-items: center; gap: 9px; padding: 0 12px; border: 1px solid var(--border); border-radius: 10px; background: var(--solid-card); transition: border-color var(--transition), box-shadow var(--transition); }
.input-shell:hover { border-color: #b9c8dd; }
.input-shell:focus-within { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(36,87,214,.09); }
.input-shell > svg { width: 18px; height: 18px; flex: 0 0 auto; fill: none; stroke: var(--subtle); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.input-shell input { width: 100%; min-width: 0; height: 46px; padding: 0; border: 0; outline: 0; box-shadow: none; color: var(--ink); background: transparent; font-size: 16px; font-weight: 400; line-height: 1.5; }
.input-shell input::placeholder { color: var(--muted); font-size: 14px; font-weight: 400; opacity: 1; }
.input-shell input::-ms-reveal,
.input-shell input::-ms-clear { display: none; }
.icon-button { width: 44px; height: 44px; flex: 0 0 auto; margin-right: -8px; padding: 0; display: grid; place-items: center; border: 0; border-radius: 8px; background: transparent; color: var(--muted); }
.icon-button:hover { color: var(--blue); background: var(--soft-blue); }
.icon-button svg { width: 19px; height: 19px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.form-options { display: flex; align-items: center; justify-content: space-between; gap: 12px; color: var(--muted); font-size: 13px; font-weight: 400; }
.remember { min-height: 44px; display: inline-flex; align-items: center; gap: 7px; cursor: pointer; }
.remember input { width: 16px; height: 16px; accent-color: var(--blue); }
.text-actions { display: flex; align-items: center; }
.text-actions a,.switch-auth a { min-height: 44px; display: inline-flex; align-items: center; border-radius: 5px; color: var(--blue); font-size: 13px; font-weight: 400; text-decoration: none; }
.text-actions a:hover,.switch-auth a:hover { text-decoration: underline; text-underline-offset: 3px; }
.primary-action { min-height: 48px; width: 100%; display: inline-flex; align-items: center; justify-content: center; gap: 9px; border: 1px solid var(--blue); border-radius: 10px; background: var(--blue); box-shadow: 0 4px 12px rgba(36,87,214,.12); color: #fff; font-size: 16px; font-weight: 500; }
.primary-action:hover:not(:disabled) { background: #1f4bb8; border-color: #1f4bb8; box-shadow: 0 6px 16px rgba(36,87,214,.16); }
.primary-action:active:not(:disabled) { box-shadow: inset 0 2px 4px rgba(0,0,0,.12); }
.primary-action svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.switch-auth { margin: 0; display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 7px; color: var(--muted); font-size: 13px; font-weight: 400; }
.form-message { margin: 0; padding: 10px 12px; border: 1px solid rgba(36,87,214,.12); border-radius: 10px; background: var(--soft-blue); color: var(--blue); font-size: 14px; font-weight: 400; line-height: 1.6; overflow-wrap: anywhere; }
.form-message.error { border-color: rgba(169,70,117,.14); background: #fff1f5; color: var(--danger); }
.code-row { min-width: 0; display: grid; grid-template-columns: minmax(0,1fr) 136px; gap: 10px; }
.code-row > button { min-height: 48px; padding: 0 8px; border: 1px solid var(--border); border-radius: 10px; background: var(--solid-card); color: var(--blue); font-size: 14px; font-weight: 400; white-space: nowrap; }
.code-row > button:hover:not(:disabled) { border-color: #b9c8dd; background: var(--bg); }
.code-row > button:disabled { color: var(--muted); background: var(--bg); }
.role-note { min-height: 44px; display: flex; align-items: center; gap: 8px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; background: var(--bg); color: var(--muted); font-size: 13px; font-weight: 400; }
.role-note svg { width: 17px; height: 17px; flex: 0 0 auto; fill: none; stroke: var(--blue); stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
@media (max-width: 640px) {
  .auth-header-inner { width: calc(100% - 24px); }
  .brand-context { display: none; }
  .auth-nav a { padding-inline: 10px; }
  .auth-main { padding: 28px 12px 40px; }
  .auth-card { padding: 26px 20px 22px; border-radius: 16px; }
  .auth-intro { gap: 10px; margin-bottom: 24px; }
  .auth-intro h1 { font-size: 26px; }
  .auth-intro p { font-size: 13px; }
  .field-grid { grid-template-columns: 1fr; gap: 18px; }
  .code-row { grid-template-columns: minmax(0,1fr) 112px; gap: 8px; }
  .code-row > button { font-size: 13px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; animation: none !important; }
}
</style>

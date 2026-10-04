<template>
  <div class="auth-page">
    <header class="auth-header">
      <div class="brand">
        <span class="brand-icon">
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M5 5.5h14v4a2.5 2.5 0 0 0 0 5v4H5v-4a2.5 2.5 0 0 0 0-5v-4Z"/>
            <path d="M9 8v8M15 8v8"/>
          </svg>
        </span>
        <span><b>Ticket Dispatcher</b><small>运营管理中心</small></span>
      </div>
      <span class="secure-state">
        <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>
        安全连接
      </span>
    </header>

    <main class="auth-main">
      <section class="auth-intro">
        <p>ADMIN ACCESS</p>
        <h1>{{ pageTitle }}</h1>
        <span>{{ pageDescription }}</span>
      </section>

      <section class="auth-card" :class="{ 'register-card': registering }">
        <form v-if="loginMode" class="auth-form login-form" @submit.prevent="submitLogin">
          <label class="field">
            <span>邮箱</span>
            <span class="input-shell">
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M5 21a7 7 0 0 1 14 0"/></svg>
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
              <button class="icon-button" type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/></svg>
              </button>
            </span>
          </label>

          <div class="form-options">
            <label class="remember">
              <input v-model="rememberPassword" type="checkbox">
              <span title="使用安全登录状态，下次打开无需再次输入密码">记住密码</span>
            </label>
            <span class="text-actions">
              <router-link to="/register">没有账号？注册账号</router-link>
              <router-link to="/forgot-password">忘记密码？</router-link>
            </span>
          </div>

          <p v-if="message" class="form-message" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? '正在安全验证…' : '登录管理端' }}
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M14 7l5 5-5 5"/></svg>
          </button>

          <p class="security-copy">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3 5.5 6v5.3c0 4 2.6 7.7 6.5 9.2 3.9-1.5 6.5-5.2 6.5-9.2V6L12 3Z"/><path d="m9 12 2 2 4-4"/></svg>
            登录状态将受到安全保护，敏感操作会被审计
          </p>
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
            <b>代理层级将根据邀请码自动确定</b>
          </div>

          <p v-if="message" class="form-message" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

          <button class="primary-action" type="submit" :disabled="submitting">
            {{ submitting ? '正在注册…' : '完成注册' }}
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
const geetestScene = computed(() => registering.value ? 'register' : 'login')
const pageTitle = computed(() => {
  if (registering.value) return '注册管理账号'
  if (resettingPassword.value) return '重置管理密码'
  return '进入管理端'
})
const pageDescription = computed(() => {
  if (registering.value) return '填写六位邀请码并验证邮箱，系统将自动确定代理层级'
  if (resettingPassword.value) return '通过注册邮箱验证身份并设置新密码'
  return '简洁、可靠的运营身份入口'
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
  min-height: 100vh;
  background:
    radial-gradient(circle at 50% 17%, rgba(43, 187, 216, .13), transparent 28%),
    linear-gradient(145deg, #f8fbff 0%, #f2f7fd 100%);
}
.auth-header {
  height: 76px;
  padding: 0 clamp(22px, 5vw, 82px);
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid #dce7f2;
  background: rgba(255, 255, 255, .72);
  backdrop-filter: blur(16px);
}
.brand {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  color: #172033;
  text-decoration: none;
}
.brand-icon {
  width: 42px;
  height: 42px;
  display: grid;
  place-items: center;
  border: 1px solid #cadcf7;
  border-radius: 13px;
  background: #eff5ff;
  color: #2d5dde;
}
.brand-icon svg { width: 23px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.brand b { display: block; font-size: 17px; line-height: 1.25; }
.brand small { display: block; color: #8491a5; font-size: 12px; }
.secure-state {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: #0c948f;
  font-size: 13px;
  font-weight: 700;
}
.secure-state svg { width: 17px; fill: none; stroke: currentColor; stroke-width: 2; }
.auth-main {
  width: min(720px, calc(100% - 32px));
  margin: 0 auto;
  padding: clamp(36px, 7vh, 74px) 0 44px;
}
.auth-intro { margin-bottom: 24px; text-align: center; }
.auth-intro p {
  margin-bottom: 7px;
  color: #2e5fe0;
  font-size: 12px;
  font-weight: 850;
  letter-spacing: .12em;
}
.auth-intro h1 {
  color: #111a2c;
  font-size: clamp(34px, 5vw, 46px);
  line-height: 1.1;
  letter-spacing: -.035em;
}
.auth-intro span { display: block; margin-top: 9px; color: #78869c; font-size: 14px; }
.auth-card {
  width: min(520px, 100%);
  margin: 0 auto;
  padding: 34px 36px 30px;
  border: 1px solid rgba(255, 255, 255, .9);
  border-radius: 28px;
  background: rgba(255, 255, 255, .94);
  box-shadow: 0 26px 70px rgba(37, 65, 103, .13);
}
.auth-card.register-card { width: 100%; padding: 30px 34px 25px; }
.auth-form { display: grid; gap: 16px; }
.login-form { gap: 17px; }
.field { display: grid; gap: 7px; color: #27354b; font-size: 13px; font-weight: 750; }
.field-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.input-shell {
  min-height: 48px;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 14px;
  border: 1px solid #d7e3f0;
  border-radius: 13px;
  background: #fff;
}
.input-shell:focus-within { border-color: #78a0f3; box-shadow: 0 0 0 3px rgba(45, 95, 224, .1); }
.input-shell > svg {
  width: 19px;
  flex: 0 0 auto;
  fill: none;
  stroke: #91a0b6;
  stroke-width: 1.8;
}
.input-shell input {
  width: 100%;
  min-width: 0;
  height: 46px;
  padding: 0;
  border: 0;
  outline: 0;
  color: #172033;
  background: transparent;
  font-size: 15px;
}
.input-shell input::placeholder { color: #a1aec1; }
.input-shell input::-ms-reveal,
.input-shell input::-ms-clear { display: none; }
.icon-button {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  border: 0;
  background: transparent;
  color: #8291a8;
}
.icon-button svg { width: 20px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.form-options {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: #58687f;
  font-size: 12px;
}
.remember { display: inline-flex; align-items: center; gap: 7px; cursor: pointer; }
.remember input { width: 16px; height: 16px; accent-color: #2e5fe0; }
.text-actions { display: flex; gap: 13px; }
.text-actions a, .text-actions button, .switch-auth a {
  border: 0;
  background: transparent;
  color: #2457d6;
  font-size: inherit;
  font-weight: 750;
  text-decoration: none;
}
.text-actions a:hover, .text-actions button:hover, .switch-auth a:hover { text-decoration: underline; }
.primary-action {
  min-height: 50px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  border: 0;
  border-radius: 13px;
  background: linear-gradient(135deg, #285ddd, #6250df);
  box-shadow: 0 14px 28px rgba(55, 81, 216, .2);
  color: #fff;
  font-size: 15px;
  font-weight: 800;
}
.primary-action:hover:not(:disabled) { transform: translateY(-1px); box-shadow: 0 17px 32px rgba(55, 81, 216, .25); }
.primary-action svg { width: 19px; fill: none; stroke: currentColor; stroke-width: 2; }
.security-copy, .switch-auth {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  color: #7a8799;
  font-size: 11px;
  font-weight: 500;
}
.security-copy svg { width: 16px; fill: none; stroke: #0e9d98; stroke-width: 1.8; }
.form-message {
  min-height: 20px;
  padding: 7px 10px;
  border-radius: 9px;
  background: #eef6ff;
  color: #2457d6;
  font-size: 12px;
  font-weight: 650;
}
.form-message.error { background: #fff1f5; color: #b23f68; }
.code-row { display: grid; grid-template-columns: 1fr 142px; gap: 10px; }
.code-row > button {
  min-height: 48px;
  border: 1px solid #cbdafb;
  border-radius: 13px;
  background: #f3f6ff;
  color: #2457d6;
  font-size: 13px;
  font-weight: 800;
}
.role-note {
  min-height: 48px;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 10px 13px;
  border: 1px solid #d9e4f1;
  border-radius: 13px;
  background: #f7f9fe;
  color: #65758d;
  font-size: 12px;
}
.role-note svg { width: 18px; flex: 0 0 auto; fill: none; stroke: #2457d6; stroke-width: 1.8; }
.role-note b { color: #2457d6; white-space: nowrap; }
@media (max-width: 640px) {
  .auth-header { height: 66px; padding: 0 18px; }
  .secure-state { font-size: 0; }
  .auth-main { padding-top: 30px; }
  .auth-intro { margin-bottom: 18px; }
  .auth-intro h1 { font-size: 34px; }
  .auth-card, .auth-card.register-card { padding: 25px 20px 22px; border-radius: 22px; }
  .field-grid { grid-template-columns: 1fr; }
  .form-options { align-items: flex-start; }
  .text-actions { flex-direction: column; align-items: flex-end; gap: 6px; }
  .code-row { grid-template-columns: 1fr 124px; }
  .role-note { align-items: flex-start; flex-wrap: wrap; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; }
}
</style>

<template>
  <section class="cloud-server-settings" aria-labelledby="cloud-settings-title" :aria-busy="busy">
    <div class="card cloud-settings-intro">
      <ManagementSectionHeader eyebrow="Server configuration" title="服务器配置" title-id="cloud-settings-title">
        <template #actions><span v-if="snapshot" class="cloud-source" :class="{ saved: snapshot.source === 'saved' }">{{ snapshot.source === 'saved' ? '已保存配置' : '当前后台配置' }}</span></template>
      </ManagementSectionHeader>
      <p class="management-section-note">配置任务审批后创建的阿里云服务器，B站与CPP共用。</p>
    </div>
    <p v-if="notice" class="cloud-notice" :class="{ error: noticeType === 'error' }" role="status">{{ notice }}</p>
    <div v-if="loading && !snapshot" class="card cloud-loading">正在读取服务器配置…</div>
    <form v-else-if="snapshot" @submit.prevent="save">
      <article class="card cloud-account-card">
        <div class="cloud-account-heading">
          <div class="cloud-card-heading"><span class="cloud-section-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M16 18a4 4 0 0 0-8 0M12 3a4 4 0 1 0 0 8"/><path d="M18 8a3 3 0 0 1 0 6"/></svg></span><div><h3>{{ adding ? '添加阿里云账号' : '阿里云账号' }}</h3><p>{{ !adding && snapshot.credentials_configured ? `已配置 AccessKey：${snapshot.access_key_hint}` : '填写具备 ECS 和 VPC 资源权限的 AccessKey' }}</p></div></div>
          <div class="cloud-account-controls">
            <label class="cloud-account-selector"><span>切换账号</span><UiSelect :model-value="adding ? '' : snapshot.account_id" :options="accountOptions" aria-label="切换阿里云账号" :placeholder="adding ? '正在添加账号' : '选择阿里云账号'" :disabled="busy" @update:model-value="switchAccount" /></label>
            <button class="btn cloud-add-account" type="button" :disabled="busy" @click="toggleNewAccount">{{ adding ? '取消添加' : '添加账号' }}</button>
          </div>
        </div>
        <p class="cloud-account-note">{{ adding ? '新账号需填写完整密钥并选择服务器配置，保存后启用。' : `当前使用「${snapshot.account_name}」，B站与CPP的后续审批共用此账号。` }}</p>
        <div class="cloud-fields">
          <label class="cloud-field"><span>账号备注</span><input v-model.trim="form.account_name" type="text" maxlength="80" placeholder="例如：生产阿里云账号" :disabled="busy" required></label>
          <label class="cloud-field"><span>AccessKey ID</span><input v-model.trim="form.access_key_id" type="password" name="cloud-access-id" autocomplete="new-password" maxlength="128" :placeholder="!adding && snapshot.credentials_configured ? '留空保留已保存的账号' : '填写 AccessKey ID'" :disabled="busy" :required="adding"></label>
          <label class="cloud-field cloud-wide"><span>AccessKey Secret</span><input v-model.trim="form.access_key_secret" type="password" name="cloud-access-secret" autocomplete="new-password" maxlength="256" :placeholder="!adding && snapshot.credentials_configured ? '留空保留原密钥；更换账号时需填写' : '填写 AccessKey Secret'" :disabled="busy" :required="adding"></label>
        </div>
        <div class="cloud-account-footer"><p>密钥保存后不会回显。</p><button class="btn" type="button" :disabled="busy" @click="loadResources">{{ optionsLoading ? '读取中…' : '连接并读取资源' }}</button></div>
      </article>

      <article class="card cloud-create-card">
        <div class="cloud-card-heading"><span class="cloud-section-icon violet" aria-hidden="true"><svg viewBox="0 0 24 24"><rect x="4" y="3" width="16" height="7" rx="2"/><rect x="4" y="14" width="16" height="7" rx="2"/><path d="M8 6.5h.01M8 17.5h.01"/></svg></span><div><h3>审批创建配置</h3><p>保存后用于后续审批，已创建的服务器继续使用原账号与地域。</p></div></div>
        <div v-if="!adding && presetKey" class="cloud-preset-panel">
          <label class="cloud-field"><span>配置预设</span><UiSelect :model-value="selectedPreset" :options="presetOptions" aria-label="选择配置预设" :disabled="busy" @update:model-value="selectPreset" /></label>
          <div class="cloud-preset-save">
            <label class="cloud-field"><span>预设名称</span><input v-model.trim="presetName" type="text" maxlength="60" placeholder="例如：上海、杭州" :disabled="busy"></label>
            <button class="btn" type="button" :disabled="busy || !presetName" @click="savePreset">{{ presets.some(preset => preset.name === presetName) ? '更新预设' : '保存为预设' }}</button>
          </div>
          <p>预设保存在当前浏览器中。选择预设后可核对下方参数，再点击「验证并应用配置」。</p>
        </div>
        <fieldset :disabled="busy">
          <div class="cloud-fields">
            <label class="cloud-field"><span>地域</span><UiSelect :model-value="form.settings.region_id" :options="fieldOptions('regions', 'region_id')" aria-label="地域" placeholder="请选择地域" :disabled="busy" searchable @update:model-value="changeRegion" /></label>
            <label class="cloud-field"><span>可用区</span><UiSelect :model-value="form.settings.zone_id" :options="fieldOptions('zones', 'zone_id')" aria-label="可用区" placeholder="请选择可用区" :disabled="busy || !form.settings.region_id" searchable @update:model-value="changeZone" /></label>
            <label class="cloud-field cloud-wide"><span>实例规格</span><UiSelect :model-value="form.settings.instance_type" :options="fieldOptions('instance_types', 'instance_type')" aria-label="实例规格" placeholder="请选择实例规格" :disabled="busy || !form.settings.zone_id" searchable @update:model-value="changeInstance" /></label>
            <label class="cloud-field"><span>交换机</span><UiSelect :model-value="form.settings.v_switch_id" :options="fieldOptions('vswitches', 'v_switch_id')" aria-label="交换机" placeholder="请选择交换机" :disabled="busy || !form.settings.zone_id" searchable @update:model-value="changeSwitch" /></label>
            <label class="cloud-field"><span>安全组</span><UiSelect v-model="form.settings.security_group_id" :options="fieldOptions('security_groups', 'security_group_id')" aria-label="安全组" placeholder="请选择同一 VPC 的安全组" :disabled="busy || !form.settings.v_switch_id" searchable /></label>
            <label class="cloud-field cloud-wide"><span>基础镜像</span><UiSelect v-model="form.settings.image_id" :options="imageOptions('image_id', '自动选择 Ubuntu 24.04')" aria-label="基础镜像" :disabled="busy" searchable /></label>
            <label class="cloud-field"><span>系统盘类型</span><UiSelect v-model="form.settings.system_disk_category" :options="fieldOptions('disks', 'system_disk_category')" aria-label="系统盘类型" placeholder="请选择系统盘类型" :disabled="busy || !form.settings.instance_type" /></label>
            <label class="cloud-field"><span>系统盘容量 <small>GiB</small></span><input v-model.number="form.settings.system_disk_size" type="number" min="20" max="2048" step="1" required></label>
            <label class="cloud-field"><span>公网带宽 <small>Mbps</small></span><input v-model.number="form.settings.internet_bandwidth_out" type="number" min="1" max="100" step="1" required></label>
            <label class="cloud-field"><span>实例付费方式</span><UiSelect :model-value="form.settings.spot_strategy" :options="billingOptions" aria-label="实例付费方式" :disabled="busy" @update:model-value="changeBilling" /></label>
            <label class="cloud-field cloud-wide"><span>SSH 密钥对</span><UiSelect v-model="form.settings.key_pair_name" :options="[{ value: '', label: '不绑定密钥对' }, ...fieldOptions('key_pairs', 'key_pair_name')]" aria-label="SSH 密钥对" :disabled="busy" searchable /></label>
          </div>
          <details class="cloud-advanced"><summary>预装运行环境镜像</summary><p>有预装镜像时优先使用；留空时使用基础镜像。</p><div class="cloud-fields"><label class="cloud-field"><span>Biliticket 预装镜像</span><UiSelect v-model="form.settings.biliticket_image_id" :options="imageOptions('biliticket_image_id', '使用基础镜像')" aria-label="Biliticket 预装镜像" :disabled="busy" searchable /></label><label class="cloud-field"><span>CPP 预装镜像</span><UiSelect v-model="form.settings.cppticket_image_id" :options="imageOptions('cppticket_image_id', '使用基础镜像')" aria-label="CPP 预装镜像" :disabled="busy" searchable /></label></div></details>
        </fieldset>
        <footer class="cloud-save-footer"><p>公网按流量计费；每个审批通过的申请创建一台服务器。</p><div><button class="btn" type="button" :disabled="busy" @click="adding ? toggleNewAccount() : reset()">{{ adding ? '返回当前账号' : '恢复生效配置' }}</button><button class="btn primary" type="submit" :disabled="busy || !dirty">{{ saving ? '正在验证并应用…' : (adding ? '保存并使用此账号' : '验证并应用配置') }}</button></div></footer>
      </article>
    </form>
    <button v-else class="btn" type="button" :disabled="busy" @click="reload">重新读取配置</button>
  </section>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../api'
import { useSchedulerStore } from '../stores/scheduler'
import { useAdminAuth } from '../auth'
import { presetSettings, readCloudPresets, writeCloudPresets } from '../cloudConfigPresets.js'
import UiSelect from './UiSelect.vue'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import { confirmAction } from '../uiDialog.js'

const store = useSchedulerStore()
const auth = useAdminAuth()
const snapshot = ref(null), loading = ref(false), saving = ref(false), optionsLoading = ref(false)
const adding = ref(false), switching = ref(false), confirming = ref(false)
const notice = ref(''), noticeType = ref('info')
const form = reactive({ account_name: '', access_key_id: '', access_key_secret: '', settings: {} })
const resources = reactive({ regions: [], zones: [], instance_types: [], vswitches: [], security_groups: [], images: [], key_pairs: [], disks: [] })
const presets = ref([]), selectedPreset = ref(''), presetName = ref('')
const presetKey = computed(() => auth.state.user?.id && snapshot.value?.account_id
  ? `ticket-dispatcher:cloud-presets:${auth.state.user.id}:${snapshot.value.account_id}` : '')
const presetOptions = computed(() => [{ value: '', label: '当前后台配置' },
  ...presets.value.map(preset => ({ value: preset.name, label: preset.name }))])
const busy = computed(() => loading.value || saving.value || optionsLoading.value || switching.value || confirming.value)
const dirty = computed(() => snapshot.value && (adding.value || form.access_key_id || form.access_key_secret || form.account_name !== snapshot.value.account_name || JSON.stringify(form.settings) !== JSON.stringify(snapshot.value.settings)))
const accountOptions = computed(() => (snapshot.value?.accounts || []).map(account => ({ value: account.id, label: `${account.name}${account.active ? ' · 当前使用' : ''}` })))
const billingOptions = [{ value: 'NoSpot', label: '按量付费' }, { value: 'SpotAsPriceGo', label: '抢占式 · 市场价格' }]
const payload = () => ({ revision: snapshot.value?.revision || '', account_id: snapshot.value?.account_id, new_account: adding.value, account_name: form.account_name, access_key_id: form.access_key_id, access_key_secret: form.access_key_secret, settings: { ...form.settings } })
function message(text, error = false) { notice.value = text; noticeType.value = error ? 'error' : 'info' }
function clearResources(...names) { for (const name of names) resources[name] = [] }
function clearCredentials() { form.access_key_id = ''; form.access_key_secret = '' }
function reset() { if (!snapshot.value) return; adding.value = false; form.account_name = snapshot.value.account_name; form.settings = { ...snapshot.value.settings }; clearCredentials(); clearResources(...Object.keys(resources)); loadPresets(); message('') }
function loadPresets() {
  presets.value = readCloudPresets(globalThis.localStorage, presetKey.value)
  const current = JSON.stringify(presetSettings(form.settings))
  selectedPreset.value = presets.value.find(preset => JSON.stringify(preset.settings) === current)?.name || ''
  presetName.value = selectedPreset.value
}
function selectPreset(name) {
  const preset = presets.value.find(item => item.name === name)
  if (name && !preset) return
  selectedPreset.value = name
  presetName.value = name
  form.settings = { ...snapshot.value.settings, ...preset?.settings }
  clearResources(...Object.keys(resources))
  message('')
}
async function savePreset() {
  if (busy.value || !presetKey.value || !presetName.value) return
  const name = presetName.value
  const key = presetKey.value
  if (presets.value.some(preset => preset.name === name)) {
    confirming.value = true
    try {
      if (!await confirmAction(`将当前表单参数保存到预设「${name}」？`, { title: '更新配置预设', confirmText: '更新' })) return
    } finally { confirming.value = false }
  }
  if (presetKey.value !== key) return
  const next = [...presets.value.filter(preset => preset.name !== name), { name, settings: presetSettings(form.settings) }]
  try {
    writeCloudPresets(globalThis.localStorage, key, next)
    presets.value = next
    selectedPreset.value = name
    message(`已保存预设「${name}」`)
  } catch { message('当前浏览器无法保存配置预设', true) }
}
async function discardDraft(title) {
  if (!dirty.value) return true
  confirming.value = true
  try { return await confirmAction('当前表单有未保存的修改，继续将丢弃这些修改。', { title, tone: 'default', confirmText: '继续', cancelText: '保留修改' }) }
  finally { confirming.value = false }
}
async function toggleNewAccount() {
  if (busy.value || !await discardDraft(adding.value ? '取消添加账号' : '添加阿里云账号')) return
  if (adding.value) { reset(); return }
  adding.value = true; form.account_name = ''; clearCredentials(); clearResources(...Object.keys(resources)); message('')
  form.settings = { ...snapshot.value.settings }
  for (const key of ['zone_id', 'instance_type', 'v_switch_id', 'security_group_id', 'image_id', 'biliticket_image_id', 'cppticket_image_id', 'key_pair_name', 'system_disk_category']) form.settings[key] = ''
}
async function switchAccount(accountId) {
  if (busy.value || !accountId || (!adding.value && accountId === snapshot.value.account_id)) return
  if (!await discardDraft('切换阿里云账号')) return
  if (accountId === snapshot.value.account_id) { reset(); return }
  switching.value = true; message('正在验证并切换账号…')
  try {
    snapshot.value = await store.trackPageSync(['cloudSettings'], () => api.activateCloudServerAccount({ account_id: accountId, revision: snapshot.value.revision }))
    reset(); message(`已切换为「${snapshot.value.account_name}」，后续审批使用此账号`)
  } catch (error) { message(error.message || '切换账号失败，继续使用原账号', true) }
  finally { switching.value = false }
}
function fieldOptions(resource, field) {
  const options = [...resources[resource]], current = form.settings[field]
  if (current && !options.some(option => option.value === current)) {
    const name = resource === 'images' && /^ubuntu_24_04_x64_20G_alibase_\d+\.vhd$/i.test(current)
      ? 'Ubuntu 24.04 64位' : current
    options.unshift({ value: current, label: `${name} · 当前配置` })
  }
  return options
}
function imageOptions(field, label) { return [{ value: '', label }, ...fieldOptions('images', field)] }
async function reload() {
  if (busy.value || !await discardDraft('重新读取配置')) return
  loading.value = true
  try { snapshot.value = await store.trackPageSync(['cloudSettings'], () => api.cloudServerSettings()); reset() }
  catch (error) { message(error.message || '读取配置失败', true) }
  finally { loading.value = false }
}
async function fetchOptions(resource, extra = {}) {
  const result = await api.cloudServerOptions({ ...payload(), resource, ...extra })
  resources[resource] = result.options || []
  return resources[resource]
}
async function withOptions(action) {
  if (busy.value) return
  optionsLoading.value = true; message('')
  try { await action() }
  catch (error) { message(error.message || '读取阿里云资源失败', true) }
  finally { optionsLoading.value = false }
}
async function readTogether(...names) {
  const results = await Promise.allSettled(names.map(name => fetchOptions(name)))
  const failure = results.find(result => result.status === 'rejected')
  if (failure) throw failure.reason
}
async function regionResources() { await readTogether('zones', 'images', 'key_pairs') }
async function zoneResources() { await readTogether('instance_types', 'vswitches'); if (form.settings.instance_type) await fetchOptions('disks'); if (form.settings.v_switch_id) await switchResources() }
async function switchResources() {
  const selected = resources.vswitches.find(option => option.value === form.settings.v_switch_id)
  if (!selected) { resources.security_groups = []; return }
  await fetchOptions('security_groups', { vpc_id: selected.vpc_id })
}
async function loadResources() {
  await withOptions(async () => { await fetchOptions('regions'); if (form.settings.region_id) await regionResources(); if (form.settings.zone_id) await zoneResources(); message('账号连接成功，已读取当前可选资源') })
}
async function changeRegion(value) {
  form.settings.region_id = value
  for (const key of ['zone_id', 'instance_type', 'v_switch_id', 'security_group_id', 'image_id', 'biliticket_image_id', 'cppticket_image_id', 'key_pair_name', 'system_disk_category']) form.settings[key] = ''
  clearResources('zones', 'instance_types', 'vswitches', 'security_groups', 'images', 'key_pairs', 'disks')
  await withOptions(regionResources)
}
async function changeZone(value) {
  form.settings.zone_id = value
  for (const key of ['instance_type', 'v_switch_id', 'security_group_id', 'system_disk_category']) form.settings[key] = ''
  clearResources('instance_types', 'vswitches', 'security_groups', 'disks')
  await withOptions(zoneResources)
}
async function changeInstance(value) { form.settings.instance_type = value; form.settings.system_disk_category = ''; clearResources('disks'); await withOptions(() => fetchOptions('disks')) }
async function changeSwitch(value) { form.settings.v_switch_id = value; form.settings.security_group_id = ''; clearResources('security_groups'); await withOptions(switchResources) }
async function changeBilling(value) { form.settings.spot_strategy = value; clearResources('instance_types', 'disks'); if (form.settings.zone_id) await withOptions(zoneResources) }
async function save() {
  if (busy.value || !dirty.value) return
  saving.value = true; message('')
  try { snapshot.value = await store.trackPageSync(['cloudSettings'], () => api.saveCloudServerSettings(payload())); reset(); message('配置已保存，后续审批将使用此配置创建服务器') }
  catch (error) { message(error.message || '保存配置失败', true) }
  finally { saving.value = false }
}
watch(() => form.access_key_id, value => { clearResources(...Object.keys(resources)); if (value) message('') })
watch(presetKey, loadPresets)
onMounted(reload)
defineExpose({ reload, busy })
</script>

<style scoped>
.cloud-server-settings { min-width: 0; }
.cloud-settings-intro { margin: 0 0 14px; padding: 0; overflow: hidden; border-color: rgba(36,87,214,.1); box-shadow: 0 12px 32px rgba(33,68,135,.06); }
.cloud-source { flex: none; padding: 5px 10px; border-radius: 8px; color: var(--muted); background: #f0f4f8; font-size: 12px; }
.cloud-source.saved { color: var(--teal); background: var(--soft-teal); }
.cloud-server-settings form { display: grid; gap: 14px; }
.cloud-account-card, .cloud-create-card { margin: 0; padding: 22px; }
.cloud-card-heading { display: flex; align-items: center; gap: 10px; margin-bottom: 19px; }
.cloud-account-heading { display: flex; align-items: center; justify-content: space-between; gap: 18px; margin-bottom: 14px; }
.cloud-account-heading .cloud-card-heading { min-width: 0; margin: 0; }
.cloud-account-controls { display: flex; align-items: center; gap: 8px; min-width: 0; }
.cloud-account-selector { display: flex; align-items: center; gap: 9px; min-width: 0; }
.cloud-account-selector > span { flex: none; color: var(--muted); font-size: 12px; }
.cloud-account-selector :deep(.ui-select) { width: 220px; min-height: 38px; }
.cloud-add-account { flex: none; }
.cloud-account-note { margin: 0 0 18px; color: var(--muted); font-size: 12px; line-height: 1.55; }
.cloud-section-icon { width: 38px; height: 38px; display: grid; place-items: center; flex: none; border-radius: 11px; color: var(--blue); background: var(--soft-blue); }
.cloud-section-icon.violet { color: var(--violet); background: var(--soft-violet); }
.cloud-section-icon svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.cloud-card-heading h3 { margin: 0; font-size: 15px; font-weight: var(--font-semibold); }
.cloud-card-heading p { margin: 4px 0 0; color: var(--muted); font-size: 12px; }
.cloud-fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }
.cloud-preset-panel { display:grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap:10px 16px; margin-bottom:20px; padding:14px; border:1px solid var(--line-soft); border-radius:12px; background:#f7f9fd; }
.cloud-preset-panel p { grid-column:1 / -1; margin:0; color:var(--muted); font-size:12px; }
.cloud-preset-save { display:flex; align-items:flex-end; gap:8px; min-width:0; }
.cloud-preset-save .cloud-field { flex:1; }
.cloud-preset-save .btn { flex:none; min-height:40px; }
.cloud-field { display: grid; min-width: 0; gap: 7px; }
.cloud-field > span { color: var(--ink); font-size: 12px; font-weight: var(--font-medium); }
.cloud-field small { margin-left: 4px; color: var(--subtle); font-weight: 400; }
.cloud-field input { width: 100%; min-width: 0; min-height: 40px; padding: 9px 11px; border: 1px solid var(--border); border-radius: 10px; color: var(--ink); background: #fff; font: inherit; font-size: 13px; }
.cloud-field input::placeholder { color: var(--subtle); font-size: 12px; font-weight: 400; }
.cloud-field input:focus { outline: 0; border-color: rgba(36,87,214,.45); box-shadow: 0 0 0 3px rgba(36,87,214,.08); }
.cloud-field input:disabled { background: #f8faff; }
.cloud-field :deep(.ui-select) { width: 100%; min-height: 40px; }
.cloud-wide { grid-column: 1 / -1; }
.cloud-server-settings fieldset { min-width: 0; margin: 0; padding: 0; border: 0; }
.cloud-account-footer, .cloud-save-footer { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-top: 18px; }
.cloud-account-footer p, .cloud-save-footer p { margin: 0; color: var(--muted); font-size: 12px; }
.cloud-save-footer { padding-top: 18px; border-top: 1px solid var(--line-soft); }
.cloud-save-footer > div { display: flex; flex: none; gap: 8px; }
.cloud-server-settings .btn { min-height: 38px; font-size: 13px; }
.cloud-advanced { margin-top: 20px; border-top: 1px solid var(--line-soft); padding-top: 14px; }
.cloud-advanced summary { cursor: pointer; color: var(--muted); font-size: 12px; }
.cloud-advanced summary:hover { color: var(--blue); }
.cloud-advanced > p { margin: 10px 0; color: var(--subtle); font-size: 12px; }
.cloud-notice { padding: 10px 13px; margin: 0 0 14px; border-radius: 10px; background: var(--soft-teal); color: var(--teal); font-size: 13px; }
.cloud-notice.error { background: rgba(169,70,117,.08); color: var(--danger); }
.cloud-loading { padding: 26px; color: var(--muted); font-size: 13px; }
@media (max-width: 1180px) {
  .cloud-account-heading { align-items: flex-start; flex-direction: column; gap: 12px; }
}
@media (max-width: 720px) {
  .cloud-account-controls { width: 100%; }
  .cloud-account-selector { flex: 1; }
  .cloud-account-selector > span { display: none; }
  .cloud-account-selector :deep(.ui-select) { width: 100%; min-height: 44px; }
  .cloud-account-card, .cloud-create-card { padding: 17px; }
  .cloud-fields { grid-template-columns: minmax(0, 1fr); gap: 13px; }
  .cloud-preset-panel { grid-template-columns:minmax(0, 1fr); }
  .cloud-account-footer, .cloud-save-footer { align-items: stretch; flex-direction: column; gap: 10px; }
  .cloud-save-footer > div { display: grid; grid-template-columns: 1fr 1fr; }
  .cloud-server-settings .btn, .cloud-field input, .cloud-field :deep(.ui-select) { min-height: 44px; }
  .cloud-field input { font-size: 16px; }
  .cloud-source { font-size: 11px; padding-inline: 7px; }
}
</style>

import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const workerConsole = readFileSync(resolve(root, 'src/components/WorkerConsole.vue'), 'utf8')
const app = readFileSync(resolve(root, 'src/App.vue'), 'utf8')

test('控制台统一为抢票申请工作台并使用真实任务数据', () => {
  assert.match(workerConsole, /const currentSection = computed\(\(\) => 'instances'\)/)
  assert.match(workerConsole, /const sectionTitle = computed\(\(\) => '抢票申请工作台'\)/)
  assert.match(workerConsole, /class="console-dashboard-top"/)
  assert.match(workerConsole, /const campaignGroups = computed/)
  assert.match(workerConsole, /instanceCampaignDisplayNames\(ownerScopedInstances\.value\)/)
  assert.match(workerConsole, /for \(const row of ownerScopedInstances\.value\)/)
  assert.match(workerConsole, /loadPublicTasks\(\{ silent: false \}\)/)
})

test('没有申请记录的一次性 Worker 不再生成残留卡片', () => {
  assert.match(workerConsole, /const dismissedWorkerIds = ref\(new Set\(\)\)/)
  assert.match(workerConsole, /\.filter\(\(\[id\]\) => !dismissedWorkerIds\.value\.has\(String\(id\)\)\)/)
  assert.match(workerConsole, /workerId\.startsWith\('public-worker-'\) \|\| workerId\.startsWith\('cloud-worker-'\)/)
  assert.match(workerConsole, /await Promise\.all\(\[[\s\S]*?store\.refreshAll\(\),[\s\S]*?loadPublicTasks\(\{ silent: true \}\)/)
})

test('任务视图提供四个申请状态且保持在普通文档流中', () => {
  for (const label of ['全部申请', '等待审核', '正在运行', '抢票成功']) {
    assert.match(workerConsole, new RegExp(`<strong>${label}</strong>`))
  }
  assert.match(workerConsole, /\.task-view-card \{[\s\S]*?position: relative;[\s\S]*?top: auto;[\s\S]*?align-self: start;/)
  assert.doesNotMatch(workerConsole, /\.task-view-card \{[^}]*position: sticky;/)
  assert.match(workerConsole, /grid-template-columns: 220px minmax\(0, 1fr\);/)
})

test('活动、批量操作、搜索和代理筛选整合在同一顶部工作区', () => {
  assert.match(workerConsole, /class="card campaign-spotlight"/)
  assert.match(workerConsole, /class="card request-control-card"/)
  const spotlight = workerConsole.match(/<article class="card campaign-spotlight"[\s\S]*?<\/article>/)?.[0] || ''
  const controls = workerConsole.match(/<article class="card request-control-card"[\s\S]*?<\/article>/)?.[0] || ''
  assert.doesNotMatch(spotlight, /campaign-switcher|v-model="selectedCampaignKey"/)
  assert.match(controls, /class="campaign-scope-control"/)
  assert.match(controls, /v-model="selectedCampaignKey"/)
  assert.match(controls, /:options="campaignSelectOptions"/)
  assert.match(workerConsole, /label: `全部活动 · \$\{campaignActivityCount\.value\} 个`/)
  assert.match(workerConsole, /@click="approveAllInstances"/)
  assert.match(workerConsole, /\{\{ approveAllLabel \}\}/)
  assert.match(workerConsole, /@click="releaseAllInstances"/)
  assert.match(workerConsole, /placeholder="搜索闲鱼订单号、抢票账号"/)
  assert.match(workerConsole, /v-model="instanceOwnerFilter"/)
  assert.match(workerConsole, /filterInstanceRowsByCampaign\(/)
})

test('同一活动按开抢时间拆成独立申请范围', () => {
  assert.match(workerConsole, /const key = instanceTaskCampaignScopeKey\(task\)/)
  assert.match(workerConsole, /campaignKey,/)
  assert.match(workerConsole, /campaignNames\.get\(campaignKey\)/)
  assert.match(workerConsole, /formatCampaignDeadline\(campaign\.deadline\)/)
  assert.match(workerConsole, /开抢时间未记录/)
  assert.match(workerConsole, /个开抢批次/)
})

test('一键审批与一键释放保持独立并依次靠右', () => {
  assert.match(workerConsole, /return '一键审批'/)
  assert.doesNotMatch(workerConsole, /一键审批通过/)
  assert.match(workerConsole, /\.redesigned-control-layout \.instance-tools \{[^}]*width: 100%;[^}]*display: flex;[^}]*justify-content: flex-end;[^}]*gap: 16px;/)
  assert.doesNotMatch(workerConsole, /grid-template-columns: repeat\(2,minmax\(118px,max-content\)\)/)
  const controls = workerConsole.match(/<div class="instance-tools">([\s\S]*?)<\/div>/)?.[1] || ''
  assert.ok(controls.indexOf('@click="approveAllInstances"') < controls.indexOf('@click="releaseAllInstances"'))
})

test('一键审批与一键释放默认覆盖全部活动和代理', () => {
  assert.match(workerConsole, /const bulkScopedInstances = computed\(\(\) => filterBulkTaskRows\(instanceRows\.value,/)
  assert.match(workerConsole, /const pendingApprovalTasks = computed\(\(\) => bulkScopedInstances\.value/)
  assert.match(workerConsole, /const releasableCloudTasks = computed\(\(\) => bulkScopedInstances\.value/)
  assert.doesNotMatch(workerConsole, /bulkActionScopeIssue/)
  assert.match(workerConsole, /全部活动/)
  assert.match(workerConsole, /全部代理/)
  assert.match(workerConsole, /adminReleaseAllPublicTaskClouds\(candidates\.map\(task => task\.task_id\)\)/)
})

test('实例保持三列排版并恢复原卡片与日志视觉样式', () => {
  assert.match(workerConsole, /\.instance-workspace \{[\s\S]*?grid-template-columns: minmax\(0, 1fr\) 378px;/)
  assert.match(workerConsole, /\.instances-panel \{[\s\S]*?padding: 12px;/)
  const cardGridBlock = workerConsole.match(/\.instance-card-grid \{[^}]*\}/)?.[0] || ''
  assert.match(cardGridBlock, /grid-template-columns: repeat\(3, minmax\(0, 1fr\)\);/)
  assert.match(cardGridBlock, /align-items: stretch;/)
  assert.match(workerConsole, /\.instance-card \{[\s\S]*?width: 100%;[\s\S]*?min-height: 340px;[\s\S]*?height: auto;[\s\S]*?grid-template-rows: 55px minmax\(0, 1fr\) auto;[\s\S]*?padding: 12px 4px 12px 12px;/)
  assert.match(workerConsole, /\.instance-meta \{[\s\S]*?overflow: visible;/)
  assert.match(workerConsole, /\.instance-card-head b \{[\s\S]*?font-size: 14px;/)
  assert.match(workerConsole, /\.instance-meta dd \{[\s\S]*?font-size: 12px;/)
  assert.match(workerConsole, /class="card log-panel live-log-panel"/)
  assert.match(workerConsole, /class="live-log-output"/)
  assert.match(workerConsole, /class="terminal-qr"/)
  assert.match(workerConsole, /formatWorkerLogSegments/)
  assert.match(workerConsole, /<h2>实时日志<\/h2>/)
  assert.doesNotMatch(workerConsole, /<p class="eyebrow">Logs<\/p>/)
  assert.doesNotMatch(workerConsole, /log-target-line|selectedLogLabel/)
  assert.match(workerConsole, /font: 13px\/1\.6 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;/)
  assert.match(workerConsole, /\.live-log-output \{[\s\S]*?min-height: 520px;/)
  assert.match(workerConsole, /\.live-log-output \{[\s\S]*?padding: 12px 10px;[\s\S]*?font-size: 11px;[\s\S]*?line-height: 1\.55;/)
  assert.match(workerConsole, /\.terminal-qr \{[\s\S]*?shape-rendering: crispEdges;/)
})

test('Worker 容量不包含已释放的历史实例', () => {
  assert.match(workerConsole, /const workerCapacity = computed\(\(\) => summarizeWorkerCapacity\(list\.value, publicTasks\.value\)\)/)
  assert.match(workerConsole, /Worker \{\{ workerCapacity\.ready \}\} \/ \{\{ workerCapacity\.total \}\}/)
  assert.doesNotMatch(workerConsole, /Worker \{\{ onlineCount \}\} \/ \{\{ list\.length \}\}/)
})

test('实时日志只在真正新增内容时自动滚动', () => {
  assert.match(workerConsole, /selectWorkerLogSnapshot/)
  assert.match(workerConsole, /const logTailRevision = computed/)
  assert.match(workerConsole, /watch\(logTailRevision,/)
  assert.doesNotMatch(workerConsole, /watch\(logSegments,/)
  assert.doesNotMatch(workerConsole, /preserveTop/)
})

test('多个购买人在实例卡片中完整换行显示', () => {
  assert.match(workerConsole, /class="instance-meta-multiline instance-meta-buyers"[\s\S]*?<dt>购买人<\/dt>/)
  assert.match(workerConsole, /\.instance-meta-buyers dd \{[\s\S]*?display: block;[\s\S]*?overflow: visible;[\s\S]*?white-space: normal;/)
})

test('购买人手机号作为卡片最靠右的文字锚点', () => {
  assert.match(workerConsole, /class="instance-meta-multiline instance-meta-target"[\s\S]*?<dt>目标票务<\/dt>/)
  assert.match(workerConsole, /@media \(min-width: 561px\) \{[\s\S]*?\.instance-card-head \.state \{[\s\S]*?margin-right: 8px;[\s\S]*?\.instance-meta-target dd \{[\s\S]*?padding-right: 8px;[\s\S]*?\.card-actions \{[\s\S]*?padding-right: 8px;/)
})

test('抢票工具选择器紧凑显示并在后台静默顺序保存', () => {
  const classIndex = workerConsole.indexOf('class="program-select"')
  const selectStart = workerConsole.lastIndexOf('<UiSelect', classIndex)
  const selectEnd = workerConsole.indexOf('/>', classIndex)
  const selectBlock = workerConsole.slice(selectStart, selectEnd + 2)
  assert.match(selectBlock, /@update:model-value="chooseProgram\(row, \$event\)"/)
  assert.doesNotMatch(selectBlock, /:disabled=/)
  assert.doesNotMatch(workerConsole, /审核后锁定|保存中…/)
  assert.doesNotMatch(workerConsole, /programSaving|hasProgramSaving|抢票工具正在保存/)
  assert.match(workerConsole, /\.program-select \{[\s\S]*?width: 148px;[\s\S]*?min-height: 36px;[\s\S]*?font-size: 12px;/)

  const chooseProgram = workerConsole.match(/async function chooseProgram\(row, program\) \{[\s\S]*?\n\}/)?.[0] || ''
  assert.match(chooseProgram, /updatePublicTaskProgram\(taskId, normalizedProgram\)/)
  assert.match(chooseProgram, /programSaveQueues\.get\(taskId\)/)
  assert.ok(
    chooseProgram.indexOf('updatePublicTaskProgram(taskId, normalizedProgram)')
      < chooseProgram.indexOf('await currentSave'),
    '选择后应先更新界面，再等待后台保存',
  )
})

test('创建申请和推送使用非模态操作抽屉并支持键盘关闭', () => {
  assert.match(workerConsole, /@click="toggleCreatePanel"/)
  assert.match(workerConsole, /:aria-expanded="createDialogOpen"/)
  assert.match(workerConsole, /@click="openPushDialog"/)
  assert.match(workerConsole, /:aria-expanded="pushDialogOpen"/)
  assert.match(workerConsole, /v-if="createDialogOpen \|\| pushDialogOpen"/)
  assert.match(workerConsole, /class="console-utility-drawer"/)
  assert.match(workerConsole, /role="complementary"/)
  assert.match(workerConsole, /v-if="createDialogOpen"[\s\S]*?创建抢票申请/)
  assert.match(workerConsole, /@click="createManualTask"/)
  assert.match(workerConsole, /api\.adminCreatePublicTask\(/)
  assert.match(workerConsole, /v-if="pushDialogOpen"[\s\S]*?推送设置/)
  assert.match(workerConsole, /@click="savePushSettings"/)
  assert.match(workerConsole, /api\.pushSettingsSave\(/)
  assert.doesNotMatch(workerConsole, /class="console-dialog-mask"/)
  assert.doesNotMatch(workerConsole, /aria-modal="true" aria-labelledby="(?:create-request|push-settings)-title"/)
  assert.match(workerConsole, /\.console-utility-drawer \{[\s\S]*?position: fixed;[\s\S]*?right: 12px;[\s\S]*?bottom: 12px;/)
  assert.match(workerConsole, /if \(event\.key !== 'Escape'\) return/)
  assert.match(workerConsole, /closeUtilityPanel\(\)/)
  assert.match(workerConsole, /document\.addEventListener\('keydown', onConsoleKeydown\)/)
  assert.match(workerConsole, /document\.removeEventListener\('keydown', onConsoleKeydown\)/)
})

test('创建申请先按代理和最近活动筛选抢票账号', () => {
  const createDrawer = workerConsole.slice(
    workerConsole.indexOf('<section v-if="createDialogOpen"'),
    workerConsole.indexOf('<section v-if="pushDialogOpen"'),
  )
  const ownerIndex = createDrawer.indexOf('v-model="manualOwnerId"')
  const activityIndex = createDrawer.indexOf('v-model="manualActivityKey"')
  const accountIndex = createDrawer.indexOf('v-model="manualForm.account_id"')

  assert.ok(ownerIndex >= 0, '创建申请抽屉应提供代理筛选')
  assert.ok(activityIndex > ownerIndex, '活动筛选应位于代理之后')
  assert.ok(accountIndex > activityIndex, '抢票账号应在代理和活动之后选择')
  assert.match(workerConsole, /latestManualActivityKey\(manualActivities\.value\)/)
  assert.match(workerConsole, /manualOwnerId\.value = manualAccountOwnerId\(account, manualOwnerId\.value\)/)
  assert.match(workerConsole, /filterManualRequestAccounts\(manualAccounts\.value,/)
  assert.match(workerConsole, /manualForm\.value\.project_id = String\(activity\.projectId\)/)
})

test('拒绝申请只进行二次确认且不再填写原因', () => {
  const rejectInstance = workerConsole.match(/async function rejectInstance\(row\) \{([\s\S]*?)\n\}/)?.[1] || ''

  assert.match(rejectInstance, /await confirmAction\(`确认拒绝申请「\$\{taskId\}」\？拒绝后该申请将不再继续处理。`/)
  assert.match(rejectInstance, /api\.adminRejectPublicTask\(taskId, ''\)/)
  assert.doesNotMatch(rejectInstance, /prompt\(|拒绝原因|reason/)
})

test('拒绝成功后立即移除本地卡片且旧任务快照不能将其加回', () => {
  const rejectInstance = workerConsole.match(/async function rejectInstance\(row\) \{([\s\S]*?)\n\}/)?.[1] || ''
  const rejectRequestIndex = rejectInstance.indexOf("await api.adminRejectPublicTask(taskId, '')")
  const dismissIndex = rejectInstance.indexOf('dismissPublicTask(taskId)')

  assert.ok(rejectRequestIndex >= 0, '应先等待拒绝接口成功')
  assert.ok(dismissIndex > rejectRequestIndex, '接口成功后应立即从本地快照移除卡片')
  assert.match(workerConsole, /const dismissedPublicTaskIds = new Set\(\)/)
  assert.match(workerConsole, /function visiblePublicTaskSnapshot\(tasks\)/)
  assert.match(workerConsole, /function commitPublicTasks\(tasks\) \{[\s\S]*?visiblePublicTaskSnapshot\(tasks\)/)
  assert.match(workerConsole, /function hydratePublicTasks\(tasks\) \{[\s\S]*?visiblePublicTaskSnapshot\(tasks\)/)
})

test('单条审批成功后立即更新本地状态且旧轮询不能让卡片回退', () => {
  const approveInstance = workerConsole.match(/async function approveInstance\(row\) \{([\s\S]*?)\n\}/)?.[1] || ''
  const requestIndex = approveInstance.indexOf('await api.adminApprovePublicTask(taskId, program)')
  const rememberIndex = approveInstance.indexOf('rememberApprovedPublicTask(taskId, response?.task)')
  const refreshIndex = approveInstance.indexOf('await refreshConsole()')

  assert.ok(requestIndex >= 0, '应等待审批接口成功')
  assert.ok(rememberIndex > requestIndex, '接口成功后应立即采用返回的新任务状态')
  assert.ok(refreshIndex > rememberIndex, '本地状态更新后再执行后台刷新')
  assert.match(workerConsole, /const pendingApprovedPublicTasks = new Map\(\)/)
  assert.match(workerConsole, /function visiblePublicTaskSnapshot\(tasks\) \{[\s\S]*?applyPendingPublicTaskApprovals/)
})

test('删除记录成功后立即移除本地卡片且旧任务快照不能将其加回', () => {
  const deleteTaskRecord = workerConsole.match(/async function deleteTaskRecord\(row\) \{([\s\S]*?)\n\}/)?.[1] || ''
  const requestIndex = deleteTaskRecord.indexOf('await api.adminDeletePublicTask(taskId)')
  const dismissIndex = deleteTaskRecord.indexOf('dismissPublicTask(taskId)')
  const refreshIndex = deleteTaskRecord.indexOf('await refreshConsole()')

  assert.ok(requestIndex >= 0, '应等待删除接口成功')
  assert.ok(dismissIndex > requestIndex, '接口成功后应立即从本地快照移除卡片')
  assert.ok(refreshIndex > dismissIndex, '本地移除后再执行后台刷新')
})

test('待审核申请卡片只显示通过和拒绝操作', () => {
  const actions = workerConsole.match(/<div class="card-actions">([\s\S]*?)<\/div>\s*<\/article>/)?.[1] || ''

  assert.match(actions, /v-if="canApprove\(row\)"[\s\S]*?'处理中…' : '通过'/)
  assert.match(actions, /v-if="canReject\(row\)"[\s\S]*?>\s*拒绝\s*<\/button>/)
  assert.match(actions, /v-if="!canApprove\(row\) && rowWorkerId\(row\)"[\s\S]*?openLogs\(row\)/)
  assert.doesNotMatch(actions, /:disabled="!rowWorkerId\(row\)"/)
})

test('控制台与其他管理板块使用同一内容宽度和左右留白', () => {
  assert.match(app, /\.admin-content \{ width: min\(1420px, calc\(100% - 48px\)\);/)
  assert.match(app, /\.admin-content\.console-admin-content \{ width: min\(1420px, calc\(100% - 48px\)\);/)
  assert.match(app, /\.admin-content\.console-admin-content \{ width: min\(100% - 24px, 1420px\); padding-top: 16px; \}/)
})

import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import vm from 'node:vm'

const root = resolve(import.meta.dirname, '..')
const component = readFileSync(resolve(root, 'src/components/CppPublicPortal.vue'), 'utf8')
const api = readFileSync(resolve(root, 'src/cppApi.js'), 'utf8')
const css = readFileSync(resolve(root, 'src/cpp.css'), 'utf8')

test('CPP 账号卡只展示账号手机号和真实购买人读取数量', () => {
  const accountPanel = component.match(/<section class="panel account-panel">[\s\S]*?<\/section>/)?.[0] || ''

  assert.match(accountPanel, /\{\{ account\.buyers\?\.length \|\| 0 \}\} 位购买人已读取/)
  assert.match(accountPanel, /<span>账号<\/span>/)
  assert.match(accountPanel, /<span>手机号<\/span>/)
  assert.doesNotMatch(accountPanel, /登录方式|抢票程序|业务状态|ALLCPP 平台接口登录会话/)
})

test('CPP 用户端改为票务选择卡和独立提交卡，不再手填旧配置', () => {
  assert.match(component, /刷新票务/)
  assert.match(component, /class="catalog-ticket-grid"/)
  assert.match(component, /@click="selectCatalogTicket\(ticket\)"/)
  assert.match(component, /<h2>提交抢票申请<\/h2>/)
  assert.match(component, /class="choice-grid"/)
  assert.match(component, /class="buyer-grid"/)
  assert.doesNotMatch(component, /场次名称|票档名称|预计收益（元）|开售时间|多人用逗号分隔/)
  assert.match(api, /eventInfo:/)
  assert.match(api, /refreshAccount:/)
})

test('CPP 票务展开后直接选择票档并显示开售与限购信息', () => {
  assert.doesNotMatch(component, /<h4>选择场次<\/h4>/)
  assert.doesNotMatch(component, /sessionSelected|eventLocation/)
  assert.match(component, /saleStatusText\(ticket\)/)
  assert.match(component, /purchaseLimitText\(ticket\)/)
  assert.doesNotMatch(component, /\$\{ticket\.sale_start\}/)
  assert.match(component, /eventRealnameText/)
  assert.match(component, /'实名票' : '非实名票'/)
  assert.doesNotMatch(component, /<span>CPP 票务<\/span>/)
})

test('CPP 票档价格开售和限购信息固定显示在同一排', () => {
  assert.match(css, /\.ticket-meta\{[^}]*flex-wrap:nowrap[^}]*white-space:nowrap[^}]*\}/)
  assert.doesNotMatch(css, /\.ticket-meta\{[^}]*flex-wrap:wrap(?:;|})/)
})

test('CPP 购买人按整行卡片完整显示证件号和手机号', () => {
  const detailFunction = component.match(/function buyerDetail\(buyer\) \{[^}]+\}/)?.[0] || ''

  assert.match(css, /\.buyer-grid\{[^}]*grid-template-columns:1fr[^}]*\}/)
  assert.doesNotMatch(css, /\.choice-grid,\.buyer-grid\{[^}]*grid-template-columns:1fr 1fr/)
  assert.match(detailFunction, /buyer\.personal_id/)
  assert.match(detailFunction, /buyer\.tel/)
  assert.doesNotMatch(detailFunction, /maskPhone/)
})

test('CPP 购买人使用受控复选卡：未达限购可稳定选中，达到限购有明确提示', () => {
  const runSelection = (functionName, selectedName, limitName, messageName, initialIds, limit, selected) => {
    const source = component.match(new RegExp(`function ${functionName}\\(buyer, selected\\) \\{[^\\n]+\\}`))?.[0] || ''
    const context = {
      [selectedName]: { value: initialIds },
      [limitName]: { value: limit },
      [messageName]: { value: '' },
      String,
    }
    vm.runInNewContext(`${source}; this.toggle = ${functionName}`, context)
    context.toggle({ id: 'buyer-two' }, selected)
    return { ids: context[selectedName].value, message: context[messageName].value }
  }

  const normal = runSelection('setBuyerSelected', 'selectedBuyerIds', 'buyerLimit', 'submitMessage', [], 2, true)
  assert.deepEqual(Array.from(normal.ids), ['buyer-two'])
  assert.equal(normal.message, '')
  const capped = runSelection('setBuyerSelected', 'selectedBuyerIds', 'buyerLimit', 'submitMessage', ['buyer-one'], 1, true)
  assert.match(capped.message, /限购 1 张/)
  const update = runSelection('setUpdateBuyerSelected', 'updateSelectedBuyerIds', 'updateBuyerLimit', 'updateSuccessMessage', ['buyer-one'], 1, false)
  assert.deepEqual(Array.from(update.ids), ['buyer-one'])
  assert.equal(update.message, '')
  assert.match(component, /type="checkbox"[^>]*@change="setBuyerSelected\(buyer, \$event\.target\.checked\)"/)
  assert.match(component, /type="checkbox"[^>]*@change="setUpdateBuyerSelected\(buyer, \$event\.target\.checked\)"/)
  assert.match(css, /\.buyer-check\{[^}]*accent-color:var\(--blue\)[^}]*\}/)
})

test('CPP 底部使用手机号查询卡替代我的申请状态面板', () => {
  const loggedInTemplateEnd = component.indexOf('</template>', component.indexOf('<template v-else>'))
  const lookupPanel = component.indexOf('<section class="panel lookup">')

  assert.match(component, /<h2>查询或更新票种信息<\/h2>/)
  assert.match(component, /v-model="lookupPhone"/)
  assert.match(component, /placeholder="输入CPP绑定手机号"/)
  assert.match(component, /aria-label="CPP绑定手机号"/)
  assert.match(component, /@click="queryTasks"/)
  assert.ok(lookupPanel > loggedInTemplateEnd, '查询卡应在登录态模板外，未登录时也能看到')
  assert.match(component, /cppApi\.queryTasks\(lookupPhone\.value\)/)
  assert.match(api, /queryTasks:\s*phone\s*=>\s*post\('\/tasks\/query',\s*\{ phone \}\)/)
  assert.doesNotMatch(component, /<h2>我的抢票申请<\/h2>/)
})

test('CPP 刷新遇到过期会话时清空恢复请求的错误文案', () => {
  assert.match(component, /sessionStorage\.removeItem\('cppSessionToken'\);\s*sessionToken\.value = '';\s*message\.value = ''/)
})

test('CPP 用户端浏览器刷新清除本地令牌并直接回到登录页面', () => {
  const mountedStart = component.indexOf('onMounted(async () =>')
  const mountedEnd = component.indexOf('onBeforeUnmount', mountedStart)
  const mounted = component.slice(mountedStart, mountedEnd)

  assert.match(component, /function isBrowserRefresh\(\)[\s\S]*?navigation\?\.type === 'reload'/)
  assert.match(component, /const sessionToken = ref\(browserReload \? '' : \(sessionStorage\.getItem\('cppSessionToken'\) \|\| ''\)\)/)
  assert.doesNotMatch(mounted, /sessionToken\.value = sessionStorage\.getItem\('cppSessionToken'\)/)
  assert.match(mounted, /if \(browserReload\) sessionStorage\.removeItem\('cppSessionToken'\)/)
  assert.match(mounted, /if \(sessionToken\.value\) \{ const result = await run\(\(\) => cppApi\.session\(sessionToken\.value\)\)/)
})

test('CPP 提交摘要与 B 站一样展示日期票价数量和完整购票人', () => {
  assert.match(component, /formatEventDate\(selectedTicket\.value\.event_start\)/)
  assert.match(component, /ticketUnitPriceText\(selectedTicket\.value\)/)
  assert.match(component, /`共 \$\{selectedQuantity\.value\} 张`/)
  assert.match(component, /`购票人：\$\{buyer\}`/)
  assert.match(component, /selectedBuyers\.value[\s\S]*buyer\.name[\s\S]*buyer\.personal_id[\s\S]*buyer\.tel/)
  assert.doesNotMatch(component, /return `\$\{eventInfo\.value\?\.name \|\| selectedCatalogTicket\.value\.display_name\} · \$\{selectedTicket\.value\.name\} ·/)
})

test('CPP 购买人标题显示限购并与 B 站用户端对齐字体层级', () => {
  assert.match(component, /<span>限购 \{\{ buyerLimit \}\} 张<\/span>/)
  assert.doesNotMatch(component, /<span>最多 \{\{ buyerLimit \}\} 张<\/span>/)
  assert.match(css, /\.public-page\{[^}]*font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif[^}]*font-size:15px[^}]*line-height:1\.48/)
  assert.match(css, /h3\{font-size:16px;line-height:1\.25\}/)
  assert.match(css, /h4\{font-size:14px;line-height:1\.3\}/)
  assert.match(css, /\.section-title span\{[^}]*font-size:12px[^}]*font-weight:760/)
})

test('CPP 非实名票只选张数而不展示或校验购买人', () => {
  assert.match(component, /const selectedTicketRequiresBuyer = computed/)
  assert.match(component, /const updateTicketRequiresBuyer = computed/)
  assert.match(component, /v-if="selectedTicketRequiresBuyer" class="buyer-grid"/)
  assert.match(component, /v-else-if="!selectedTicketRequiresBuyer" class="quantity-field"/)
  assert.match(component, /v-model="nonRealQuantity"/)
  assert.match(component, /v-model="updateNonRealQuantity"/)
  assert.match(component, /quantity: selectedQuantity\.value/)
  assert.match(component, /buyers: selectedTicketRequiresBuyer\.value \? selectedBuyers\.value\.map/)
  assert.match(component, /buyer_ids: updateTicketRequiresBuyer\.value \? updateSelectedBuyerIds\.value : \[\]/)
  assert.match(component, /quantity: updateSelectedQuantity\.value/)
})

test('CPP 非实名票张数与 B 站一样可直接输入且不显示步进箭头', () => {
  const quantityInputs = [...component.matchAll(/<input v-model="(?:nonRealQuantity|updateNonRealQuantity)"[^>]+>/g)].map(match => match[0])

  assert.equal(quantityInputs.length, 2)
  for (const input of quantityInputs) {
    assert.match(input, /type="text"/)
    assert.match(input, /inputmode="numeric"/)
    assert.match(input, /pattern="\[0-9\]\*"/)
    assert.match(input, /@blur="clamp(?:Update)?NonRealQuantity"/)
    assert.doesNotMatch(input, /type="number"|\smin=|\s:max=/)
  }
  assert.match(component, /function sanitizeQuantity\(value, limit\)[^{]*\{[^}]*replace\(\/\\D\/g, ''\)/)
  assert.match(component, /const selectedQuantity = computed\([^\n]*quantityValue\(nonRealQuantity\.value, buyerLimit\.value\)/)
})

test('CPP 闲鱼订单号只要填写就能提交，不设最少位数', () => {
  const canSubmitBlock = component.match(/const canSubmit = computed\(\(\) => Boolean\([\s\S]*?\n\)\)/)?.[0] || ''

  assert.match(canSubmitBlock, /xianyuOrderId\.value/)
  assert.doesNotMatch(canSubmitBlock, /\{12,24\}|\.length\s*[><=]/)
  assert.doesNotMatch(component, /xianyuOrderId\.value\)\s*>=\s*12/)
})

test('CPP 提交成功文案与 B 站用户端一致', () => {
  assert.match(component, /submitOk \? '上号成功！' : '提交失败'/)
  assert.match(component, /已提交抢票申请，当前状态：进行中。/)
  assert.match(component, /result\.updated \? '已更新上一个抢票申请的闲鱼订单号。'/)
  assert.doesNotMatch(component, /CPP 申请已提交，等待管理端审核/)
  assert.doesNotMatch(component, /messageType === 'err' \? '提交未完成' : '操作成功'/)
})

test('CPP 查询结果与 B 站一样使用配置标签和当前配置明细', () => {
  const lookupPanel = component.slice(component.indexOf('<section class="panel lookup">'), component.indexOf('</main>'))

  assert.match(lookupPanel, /lookupTasks\.length > 1/)
  assert.match(lookupPanel, />\s*配置 \{\{ idx \+ 1 \}\}\s*</)
  assert.match(lookupPanel, /v-if="selectedLookupTask" class="lookup-result"/)
  for (const label of ['当前场次', '当前票种', '购买信息', '闲鱼订单']) assert.match(lookupPanel, new RegExp(`<span>${label}<\\/span>`))
  assert.match(component, /const selectedLookupTask = computed/)
  assert.match(component, /taskBuyerText\(selectedLookupTask\)/)
  assert.doesNotMatch(lookupPanel, /class="request-items"|<span>任务号<\/span>|<span>订单号<\/span>/)
  assert.match(css, /\.lookup-result\{margin-top:10px\}/)
})

test('CPP 查询结果提供与 B 站一致的完整更新配置流程', () => {
  const lookupPanel = component.slice(component.indexOf('<section class="panel lookup">'), component.indexOf('</main>'))

  assert.match(lookupPanel, /重新填写闲鱼订单号/)
  assert.match(lookupPanel, /<h3>更新配置<\/h3>/)
  assert.match(lookupPanel, /v-for="group in updateTicketGroups"/)
  assert.match(lookupPanel, /v-for="buyer in updateAvailableBuyers"/)
  assert.match(lookupPanel, /限购 \{\{ updateBuyerLimit \}\} 张/)
  assert.match(lookupPanel, /提交更新/)
  assert.match(component, /cppApi\.updateTask\(/)
  assert.match(api, /updateTask:\s*data\s*=>\s*post\('\/tasks\/update',\s*data\)/)
  assert.match(css, /\.lookup-result \.row\{[^}]*grid-template-columns:72px minmax\(0,1fr\)[^}]*min-height:36px[^}]*padding:6px 10px/)
  assert.match(component, /availableByName\.get\(buyer\)/)
  assert.match(component, /if \(!sessionToken\.value && !authorizationToken\.value\) \{ lookupMessage\.value = '请先输入并验证授权码'/)
})

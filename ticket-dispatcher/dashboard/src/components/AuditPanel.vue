<template>
  <div class="audit-page">
    <PageHeader title="活动复盘" :sync-state="pageSyncState" :ready="cppAudit ? dataReady : store.auditLoaded" :refreshing="refreshing" @refresh="refreshPage">
      <button class="btn" type="button" @click="exportOrders" :disabled="!filteredOrders.length">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 19h14"/></svg>
        导出当前活动
      </button>
    </PageHeader>

    <section v-if="currentCampaign" class="analytics-grid" aria-label="当前活动成功订单分析">
      <article class="card order-time-panel">
        <div class="analytics-head">
          <div>
            <p class="eyebrow">Order time window</p>
            <h2>成功订单下单时间分布</h2>
            <p>{{ chartSubtitle }}</p>
          </div>
          <div class="peak-chip"><small>当前窗口峰值</small><b>{{ peakText }}</b></div>
        </div>

        <div class="time-filter">
          <div class="time-modes" role="group" aria-label="下单时间查看方式">
            <button v-for="mode in timeModes" :key="mode.value" type="button" :class="{ active: timeMode === mode.value }" :aria-pressed="timeMode === mode.value" @click="setTimeMode(mode.value)">{{ mode.label }}</button>
          </div>
          <div v-if="timeMode === 'minute'" class="time-select-fields">
            <div class="time-select-field"><span class="time-select-label">选择分钟</span><AuditTimeSelect v-model="selectedOrderMinute" :options="orderTimeOptions" aria-label="选择下单分钟"/></div>
          </div>
          <div v-else-if="timeMode === 'range'" class="time-select-fields range-fields">
            <div class="time-select-field"><span class="time-select-label">起始时间</span><AuditTimeSelect v-model="selectedOrderStart" :options="orderTimeOptions" aria-label="选择下单起始时间"/></div>
            <i aria-hidden="true"></i>
            <div class="time-select-field"><span class="time-select-label">结束时间</span><AuditTimeSelect v-model="selectedOrderEnd" :options="orderEndTimeOptions" aria-label="选择下单结束时间"/></div>
          </div>
          <p>{{ timeWindowStatus }}</p>
        </div>

        <div class="chart-meta"><span><i></i>成功订单数</span><strong>当前窗口 {{ orderTimeWindow.total }} 笔</strong><small>显示粒度：{{ orderTimeWindow.granularity }}</small></div>
        <div ref="chartWrap" class="line-chart-wrap">
          <svg class="line-chart" viewBox="0 0 1000 300" role="img" aria-label="成功订单下单时间分布折线图" aria-describedby="audit-chart-desc">
            <desc id="audit-chart-desc">可查看全部下单时间、某一分钟或自定义时间段；长时间无订单的区间会自动断轴。</desc>
            <defs><linearGradient id="auditAreaGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5d83ef" stop-opacity=".62"/><stop offset="1" stop-color="#edf4ff" stop-opacity=".04"/></linearGradient></defs>
            <template v-if="!orderChart.empty">
              <g v-for="grid in orderChart.grids" :key="grid.y"><line class="grid-line" x1="54" x2="982" :y1="grid.y" :y2="grid.y"/><text class="axis-label" x="44" :y="grid.y + 3" text-anchor="end">{{ chartAxisValue(grid.value) }}</text></g>
              <line class="axis-line" x1="54" x2="982" :y1="orderChart.baseline" :y2="orderChart.baseline"/>
              <g v-for="gap in orderChart.gaps" :key="`gap-${gap.x}`"><rect class="break-bg" :x="gap.x - 24" y="26" width="48" height="224" rx="8"/><line class="break-slash" :x1="gap.x - 9" :x2="gap.x - 1" y1="239" y2="256"/><line class="break-slash" :x1="gap.x + 2" :x2="gap.x + 10" y1="239" y2="256"/><text class="break-label" :x="gap.x" y="280">{{ gap.gap }}</text></g>
              <g v-for="(series, index) in orderChart.series" :key="`series-${index}`"><path class="chart-area" :d="series.area"/><path class="chart-series" :d="series.path"/></g>
              <text v-for="label in orderChart.labels" :key="`label-${label.value}`" class="x-label" :x="label.x" y="275" text-anchor="middle">{{ label.axisLabel }}</text>
              <g
                v-for="point in orderChart.points"
                :key="point.value"
                class="point-target"
                :class="{ selected: isSelectedChartPoint(point) }"
                role="button"
                :aria-pressed="isSelectedChartPoint(point)"
                tabindex="0"
                :aria-label="`${point.label}，${point.orders} 笔成功订单，查看对应订单明细`"
                @pointerenter="showChartPoint($event, point)"
                @pointerleave="hideChartPoint"
                @focus="showChartPoint($event, point)"
                @blur="hideChartPoint"
                @click="focusChartOrders($event, point)"
                @keydown.enter.prevent="focusChartOrders($event, point)"
                @keydown.space.prevent="focusChartOrders($event, point)"
              >
                <circle class="point-hit" :cx="point.x" :cy="point.y" r="16"/><circle class="chart-point" :cx="point.x" :cy="point.y" r="5.5"/>
              </g>
              <text v-for="point in orderChart.points.filter(item => item.peak)" :key="`peak-${point.value}`" class="value-label" :x="point.x" :y="point.y - 13">{{ point.orders }}</text>
            </template>
            <template v-else><line class="axis-line" x1="54" x2="982" y1="250" y2="250"/><rect class="empty-chart-bg" x="245" y="72" width="510" height="110" rx="18"/><text class="empty-chart-title" x="500" y="116">所选时间没有成功订单</text><text class="empty-chart-copy" x="500" y="145">可选择其他分钟或时间段继续查看</text></template>
          </svg>
          <div v-if="chartTooltip.visible" class="chart-tooltip" :class="{ below: chartTooltip.below }" :style="{ left: `${chartTooltip.left}px`, top: `${chartTooltip.top}px` }" aria-live="polite"><b>{{ chartTooltip.label }}</b><span>{{ chartTooltip.orders }} 笔成功订单</span></div>
        </div>
        <div class="chart-summary"><span><i></i>有下单时间 <b>{{ orderTimeWindow.total }}</b> 单</span><span><i></i>峰值 <b>{{ orderChart.peak?.orders || 0 }}</b> 单</span></div>
      </article>

      <aside class="analytics-side">
        <section class="metric-mosaic" aria-label="当前活动关键指标">
          <article class="analytics-kpi success"><span class="metric-icon teal"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg></span><div><small>成功订单</small><strong>{{ currentCampaign.success }}</strong><p :title="currentCampaign.reviewAdjustment?.note || '开票前终止的测试不计入成功率。同票务、同购买人任一账号成功即计成功。'">{{ auditRateText(currentCampaign) }} · {{ currentCampaign.demandSuccess }}/{{ currentCampaign.demandStarted }} {{ currentCampaign.reviewAdjustment ? '组购买人' : '组需求' }}</p></div></article>
          <article class="analytics-kpi"><span class="metric-icon blue"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v14H5zM9 9h6M9 13h4"/></svg></span><div><small>总抢票申请</small><strong>{{ currentCampaign.applications }}</strong><p>{{ applicationSourceText(currentCampaign) }}</p></div></article>
          <article class="analytics-kpi"><span class="metric-icon violet"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 5 11 7-11 7Z"/></svg></span><div><small>实际启动</small><strong>{{ currentCampaign.started }}</strong><p>{{ percent(currentCampaign.started, currentCampaign.applications) }} 启动进程</p></div></article>
        </section>

        <article class="card breakdown-panel">
          <div class="breakdown-head">
            <div class="breakdown-title"><button v-if="breakdownDrill" class="breakdown-back" type="button" aria-label="返回订单构成" @click="breakdownDrill = null"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><div><p class="eyebrow">Order breakdown</p><h2>{{ breakdownTitle }}</h2></div></div>
            <div v-if="!breakdownDrill" class="breakdown-tabs" role="tablist" aria-label="成功订单构成维度"><button type="button" role="tab" :class="{ active: breakdownDimension === 'sessions' }" :aria-selected="breakdownDimension === 'sessions'" @click="setBreakdownDimension('sessions')">订单场次</button><button type="button" role="tab" :class="{ active: breakdownDimension === 'tiers' }" :aria-selected="breakdownDimension === 'tiers'" @click="setBreakdownDimension('tiers')">订单票档</button></div>
          </div>
          <p class="breakdown-note">{{ breakdownNote }}</p>
          <div class="breakdown-list" :class="{ picker: breakdownDrill?.kind === 'picker' }">
            <component :is="row.action ? 'button' : 'div'" v-for="(row, index) in breakdownRows" :key="row.label" class="breakdown-row" :class="{ readonly: !row.action, other: row.other }" :type="row.action ? 'button' : undefined" @click="row.action && drillBreakdown(row)">
              <span class="rank-index">{{ row.other ? '·' : index + 1 }}</span><span class="rank-main"><b>{{ row.label }}</b><i><em :style="{ width: breakdownBarWidth(row.orders) }"></em></i></span><strong>{{ row.orders }} 单</strong><small>{{ percent(row.orders, breakdownTotal) }}</small><svg v-if="row.action" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
            </component>
          </div>
        </article>
      </aside>
    </section>

    <section v-if="campaigns.length" class="audit-workspace">
      <aside class="campaign-panel card" aria-labelledby="campaign-list-title">
        <div class="campaign-directory-head">
          <div><p class="eyebrow">Campaigns</p><h2 id="campaign-list-title">活动分类</h2></div>
          <span>{{ campaigns.length }}</span>
        </div>
        <div class="campaign-list">
          <div v-for="(campaign, index) in campaigns" :key="campaign.key" class="campaign-tree">
            <div class="campaign-tree-row" :class="{ childActive: campaign.key === selectedCampaignKey && selectedSaleWindow !== 'all', expandable: campaignBatches(campaign).length }">
              <button
                class="campaign-item"
                :class="{ active: campaign.key === selectedCampaignKey && selectedSaleWindow === 'all' }"
                type="button"
                :aria-pressed="campaign.key === selectedCampaignKey && selectedSaleWindow === 'all'"
                :aria-label="`${campaign.title}，${campaign.status.label}，${campaign.applications} 申请，${campaign.success} 成功，${campaign.tickets} 张票`"
                @click="selectCampaign(campaign.key)"
              >
                <span class="campaign-directory-icon" :class="['violet', 'blue', 'teal', 'cyan'][index % 4]"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
                <span class="campaign-item-copy">
                  <strong :title="campaign.title">{{ campaign.title }}</strong>
                  <small :title="`${campaignDateLabel(campaign)} · ${campaignSubtitle(campaign)}`">{{ campaignDateLabel(campaign) }}</small>
                </span>
              </button>
              <button v-if="campaignBatches(campaign).length" class="campaign-expand" type="button" :aria-expanded="isCampaignExpanded(campaign.key)" :aria-label="`${isCampaignExpanded(campaign.key) ? '收起' : '展开'} ${campaign.title} 的开抢时间`" @click="toggleCampaignExpanded(campaign.key)">
                <svg :class="{ expanded: isCampaignExpanded(campaign.key) }" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
              </button>
            </div>
            <div v-show="isCampaignExpanded(campaign.key)" class="campaign-batches" aria-label="切换开抢时间">
              <button
                v-for="window in campaignBatches(campaign)"
                :key="window.deadline"
                type="button"
                :class="{ active: campaign.key === selectedCampaignKey && selectedSaleWindow === String(window.deadline) }"
                :aria-pressed="campaign.key === selectedCampaignKey && selectedSaleWindow === String(window.deadline)"
                :title="`${window.status.label} · ${window.applications} 申请 · ${window.success} 成功 · ${window.tickets} 张票`"
                @click="selectCampaignBatch(campaign, window)"
              >
                <span class="batch-dot" aria-hidden="true"></span>
                <span class="campaign-batch-copy"><strong>{{ saleWindowButtonLabel(window.deadline) }}</strong><small>开抢批次</small></span>
              </button>
            </div>
          </div>
        </div>
      </aside>

      <div v-if="currentCampaign" class="audit-detail">
        <section class="campaign-hero card">
          <div>
            <div class="hero-meta">
              <span class="campaign-status" :class="currentCampaign.status.code">{{ currentCampaign.status.label }}</span>
              <span>{{ campaignSaleWindowText(currentCampaign) }}</span>
              <span v-if="currentCampaign.projectId">项目 #{{ currentCampaign.projectId }}</span>
            </div>
            <h2>{{ currentCampaign.title }}</h2>
            <p>{{ campaignSubtitle(currentCampaign) }}</p>
            <p v-if="currentCampaign.reviewAdjustment">{{ currentCampaign.reviewAdjustment.scopeLabel }} · {{ currentCampaign.reviewAdjustment.note }}</p>
          </div>
          <div class="comparison" :class="currentCampaign.comparison.tone">
            <span>本次结论</span>
            <strong>{{ currentCampaign.comparison.label }}</strong>
            <small>{{ currentCampaign.comparison.note }}</small>
          </div>
        </section>

        <section class="card lifecycle-card">
          <div class="panel-head lifecycle-head">
            <div>
              <p class="eyebrow">Actual lifecycle</p>
              <h2>真实执行进度</h2>
            </div>
          </div>
          <div class="lifecycle-grid">
            <article v-for="(stage, index) in lifecycleStages" :key="stage.label" class="lifecycle-stage" :class="{ success: index === lifecycleStages.length - 1 }">
              <span>{{ stage.label }}</span>
              <strong>{{ stage.value }}</strong>
              <small>{{ stage.ratio }}</small>
              <p>{{ stage.note }}</p>
            </article>
          </div>
        </section>

        <section class="card manager-panel">
          <div class="panel-head manager-head">
            <div>
              <p class="eyebrow">Admin performance</p>
              <h2>{{ canViewTeam ? '代理抢票表现' : '我的抢票表现' }}</h2>
            </div>
            <button v-if="canViewTeam" class="owner-filter" :class="{ active: selectedManagerId === 'all' }" type="button" @click="selectManager('all')">全部代理</button>
          </div>
          <div class="manager-table">
            <div class="manager-table-head" aria-hidden="true">
              <span>代理</span><span>总申请</span><span>已启动</span><span>已结束执行</span><span>成功订单</span><span>成功票数</span><span>成功率</span>
            </div>
            <button
              v-for="(manager, index) in currentCampaign.managers"
              :key="manager.id"
              class="manager-row"
              :class="{ active: selectedManagerId === manager.id }"
              type="button"
              :aria-pressed="selectedManagerId === manager.id"
              :disabled="!canViewTeam"
              @click="canViewTeam && selectManager(manager.id)"
            >
              <span class="manager-name"><i :style="{ background: managerColor(index) }">{{ manager.name.slice(0, 1) }}</i><span><b>{{ manager.name }}</b><small>排名 #{{ index + 1 }}</small></span></span>
              <span><b>{{ manager.applications }}</b><small>总申请</small></span>
              <span><b>{{ manager.started }}</b><small>已启动</small></span>
              <span><b>{{ manager.finished }}</b><small>人工终止 {{ manager.terminated }}</small></span>
              <span><b>{{ manager.success }}</b><small>成功订单</small></span>
              <span><b>{{ manager.tickets }}</b><small>成功票数</small></span>
              <span class="manager-rate" :title="manager.reviewAdjustment ? `${manager.reviewAdjustment.scopeLabel} · ${manager.demandSuccess}/${manager.demandStarted} 组购买人成功` : `${manager.demandSuccess}/${manager.demandStarted} 组需求成功 · 排除开票前终止 ${manager.excludedBeforeOpening} 条`"><b>{{ manager.reviewAdjustment && !manager.demandStarted ? '未参与本次' : auditRateText(manager) }}</b><i><em :style="{ width: rateBarWidth(manager.successRate) }"></em></i></span>
            </button>
          </div>
        </section>

        <section ref="ordersPanel" class="card orders-panel" tabindex="-1" aria-label="成功订单明细">
          <div class="panel-head orders-head">
            <div class="orders-head-title">
              <p class="eyebrow">Success orders</p>
              <h2>成功订单明细 <span class="count-badge">{{ filteredOrders.length }}</span></h2>
              <p>{{ orderScopeText }}</p>
              <div v-if="selectedChartPoint" class="chart-order-filter" aria-live="polite">
                <span>图表定位：{{ selectedChartPoint.label }} · {{ filteredOrders.length }} 笔订单</span>
                <button type="button" @click="clearChartOrderFilter">清除时间筛选</button>
              </div>
            </div>
            <label class="order-search" for="success-order-xianyu-search">
              <span class="sr-only">按闲鱼订单号搜索成功订单</span>
              <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg>
              <input
                id="success-order-xianyu-search"
                v-model.trim="orderSearchKeyword"
                type="search"
                inputmode="numeric"
                autocomplete="off"
                placeholder="搜索闲鱼订单号"
              />
            </label>
            <div class="status-refresh">
              <span :class="{ error: Boolean(orderStatusError) }">{{ orderStatusMessage }}</span>
              <button class="btn small" type="button" @click="refreshOrderStatuses(true)" :disabled="orderStatusLoading || !visibleStatusTargets.length">
                {{ orderStatusLoading ? '查询中...' : '刷新当前页状态' }}
              </button>
            </div>
          </div>

          <div v-if="!filteredOrders.length" class="orders-empty">
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16v12H4zM8 3h8v4"/><path d="m9 13 2 2 4-4"/></svg>
            <strong>{{ orderSearchKeyword ? '没有找到匹配的闲鱼订单' : currentCampaign.success ? '没有符合筛选条件的订单' : '当前活动暂无成功订单' }}</strong>
            <span>{{ orderSearchKeyword ? '请检查闲鱼订单号关键字，或清空搜索后重试。' : selectedChartPoint ? '该时间点在当前代理范围内没有订单，可清除时间筛选。' : currentCampaign.success ? '请切换代理。' : '成功订单产生后会自动出现在这里。' }}</span>
          </div>
          <template v-else>
            <div class="orders-table-wrap">
              <table class="orders-table" :class="{ 'with-owner': canViewTeam }">
                <colgroup>
                  <col class="order-number-column" />
                  <col v-if="canViewTeam" class="owner-column" />
                  <col class="account-column" />
                  <col class="ticket-column" />
                  <col class="quantity-column" />
                  <col class="amount-column" />
                  <col class="placed-time-column" />
                  <col class="action-column" />
                </colgroup>
                <thead><tr><th>订单号 / 实际状态</th><th v-if="canViewTeam">归属代理</th><th>账号 / 购票人</th><th>场次与票档</th><th>张数</th><th>金额</th><th>下单时间</th><th><span class="sr-only">操作</span></th></tr></thead>
                <tbody>
                  <tr v-for="order in pagedOrders" :key="order.job_id">
                    <td data-label="订单与状态">
                      <div class="order-main"><b>{{ order.order_id || '订单号核对中' }}</b><span class="order-status" :class="orderStatusMeta(order).className"><i></i>{{ orderStatusMeta(order).text }}</span></div>
                    </td>
                    <td v-if="canViewTeam" data-label="归属代理"><span class="owner-chip">{{ order.owner.name }}</span></td>
                    <td data-label="账号与购票人"><div class="cell-stack"><b>{{ order.account_label || order.account_id || '—' }}</b><small>{{ buyerText(order) }}</small></div></td>
                    <td data-label="场次与票档"><div class="cell-stack"><b>{{ order.screen_name || `场次 ${order.screen_id || '—'}` }}</b><small>{{ order.sku_desc || `票档 ${order.sku_id || '—'}` }}</small></div></td>
                    <td data-label="张数"><b>{{ order.ticket_count }} 张</b></td>
                    <td data-label="金额"><span class="tabular">{{ moneyText(order.pay_money) }}</span></td>
                    <td data-label="下单时间"><div class="cell-stack"><b class="tabular">{{ orderPlacedTime(order) }}</b><small>{{ durationText(order) }}</small></div></td>
                    <td data-label="操作"><button class="row-detail" type="button" :disabled="openingOrderKey === auditOrderStatusKey(order)" @click="openOrder(order, $event)">{{ openingOrderKey === auditOrderStatusKey(order) ? '读取状态…' : '查看' }}<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="orders-footer">
              <span>显示 {{ pageStart }}—{{ pageEnd }}，共 {{ filteredOrders.length }} 笔成功订单</span>
              <div class="pagination" v-if="totalPages > 1">
                <button type="button" @click="currentPage--" :disabled="currentPage <= 1">上一页</button>
                <span>第 {{ currentPage }} / {{ totalPages }} 页</span>
                <button type="button" @click="currentPage++" :disabled="currentPage >= totalPages">下一页</button>
              </div>
            </div>
          </template>
        </section>
      </div>
    </section>

    <ReportState
      v-else
      title="活动复盘"
      :ready="cppAudit ? dataReady : store.auditLoaded"
      :sync-state="pageSyncState"
      empty-title="暂无可复盘的活动"
      empty-hint="分配任务后，系统会按活动和开抢时间汇总记录。"
      @retry="refreshPage"
    />

    <Transition name="order-detail">
      <aside v-if="drawerOrder" class="order-drawer" role="complementary" :class="`side-${drawerSide}`" ref="orderDrawer" aria-labelledby="order-drawer-title">
        <div class="drawer-head">
          <div><p class="eyebrow">Order detail</p><h2 id="order-drawer-title">订单详情</h2></div>
          <button ref="drawerClose" class="drawer-close" type="button" aria-label="关闭订单详情" @click="closeOrder"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </div>
        <div class="drawer-state" :class="orderStatusMeta(drawerOrder).className">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><path v-if="['closed', 'cancelled', 'refunded', 'error'].includes(orderStatusMeta(drawerOrder).className)" d="M7 7l10 10M17 7 7 17"/><path v-else d="m5 12 4 4L19 6"/></svg></span>
          <div><strong>{{ orderStatusMeta(drawerOrder).text }}</strong><small>{{ orderStatusDetail(drawerOrder) }}</small></div>
        </div>
        <section class="drawer-section">
          <h3>票务信息</h3>
          <dl>
            <div><dt>活动</dt><dd>{{ currentCampaign?.title }}</dd></div>
            <div><dt>订单号</dt><dd>{{ drawerOrder.order_id || '核对中' }}</dd></div>
            <div><dt>场次</dt><dd>{{ drawerOrder.screen_name || drawerOrder.screen_id || '—' }}</dd></div>
            <div><dt>票档</dt><dd>{{ drawerOrder.sku_desc || drawerOrder.sku_id || '—' }}</dd></div>
            <div><dt>张数</dt><dd>{{ drawerOrder.ticket_count }} 张</dd></div>
            <div><dt>订单金额</dt><dd>{{ moneyText(drawerOrder.pay_money) }}</dd></div>
          </dl>
        </section>
        <section class="drawer-section">
          <h3>归属与执行</h3>
          <dl>
            <div><dt>归属代理</dt><dd>{{ drawerOrder.owner.name }}</dd></div>
            <div><dt>执行账号</dt><dd>{{ drawerOrder.account_label || drawerOrder.account_id || '—' }}</dd></div>
            <div><dt>购票人</dt><dd>{{ buyerText(drawerOrder) }}</dd></div>
            <div><dt>Worker</dt><dd>{{ drawerOrder.worker_id || '—' }}</dd></div>
            <div><dt>任务 ID</dt><dd>{{ drawerOrder.job_id }}</dd></div>
            <div><dt>闲鱼订单号</dt><dd>{{ drawerOrder.xianyu_order_id || '—' }}</dd></div>
            <div><dt>下单时间</dt><dd>{{ orderPlacedTime(drawerOrder, true) }}</dd></div>
            <div><dt>确认来源</dt><dd>{{ resultSourceText(drawerOrder) }}</dd></div>
          </dl>
        </section>
        <section class="drawer-section">
          <h3>真实执行时间线</h3>
          <ol class="order-timeline">
            <li v-for="event in auditOrderTimeline(drawerOrder)" :key="`${event.ts}-${event.order}`">
              <time>{{ fullTime(event.ts) }}</time><span>{{ event.label }}</span>
            </li>
          </ol>
        </section>
      </aside>
    </Transition>
  </div>
</template>

<script setup>
import PageHeader from './PageHeader.vue'
import ReportState from './ReportState.vue'
import { computed, nextTick, onUnmounted, onActivated, onDeactivated, ref, watch } from 'vue'
import { useSchedulerStore } from '../stores/scheduler'
import { useAdminAuth } from '../auth'
import { api } from '../api'
import { auditOrderStatusKey, auditOrderTimeline, auditPreferredOrderStatus, buildAuditCampaigns, buildAuditSaleWindowViews, filterAuditOrders, filterAuditOrdersByXianyu, mergeAuditApplicationRows } from '../auditCampaigns'
import { buildOrderLineChart, buildOrderTimeOptions, buildOrderTimeWindow, filterOrdersForTimePoint, groupAuditOrders } from '../auditOrderAnalytics'
import { bilibiliMainOrderStatus } from '../bilibiliOrderStatus.js'
import AuditTimeSelect from './AuditTimeSelect.vue'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'

const props = defineProps({
  campaignsOverride: { type: Array, default: null },
  dataReady: { type: Boolean, default: true },
  refreshOverride: { type: Function, default: null },
  cppAudit: { type: Boolean, default: false },
})

const PAGE_SIZE = 20
const store = useSchedulerStore()
const pageSyncState = computed(() => store.pageSyncState(props.cppAudit ? ['cpp'] : ['audit'], props.cppAudit ? [] : ['auditStatuses']))
const auth = useAdminAuth()
const canViewTeam = auth.canViewTeam
const campaigns = computed(() => props.campaignsOverride ?? buildAuditCampaigns(
  mergeAuditApplicationRows(store.auditResults, store.auditApplications),
))
const campaignBatchViews = computed(() => new Map(campaigns.value.map(campaign => [
  campaign.key, buildAuditSaleWindowViews(campaign).sort((left, right) => right.deadline - left.deadline),
])))
const expandedCampaignKey = ref('')
const selectedCampaignKey = ref('')
const selectedSaleWindow = ref('all')
const selectedManagerId = ref('all')
const orderSearchKeyword = ref('')
const currentPage = ref(1)
const refreshing = ref(false)
const auditUpdatedAt = ref(0)
const orderStatuses = ref({})
const orderStatusLoading = ref(false)
const orderStatusError = ref('')
const orderStatusesUpdatedAt = ref(0)
const orderStatusRequestSeq = ref(0)
const openingOrderKey = ref('')
const drawerOrder = ref(null)
const orderDrawer = ref(null)
const drawerClose = ref(null)
const drawerSide = ref('right')
const chartWrap = ref(null)
const ordersPanel = ref(null)
const timeMode = ref('all')
const selectedOrderMinute = ref('')
const selectedOrderStart = ref('')
const selectedOrderEnd = ref('')
const selectedChartPoint = ref(null)
const chartTooltip = ref({ visible: false, left: 0, top: 0, below: false, label: '', orders: 0 })
const breakdownDimension = ref('sessions')
const breakdownDrill = ref(null)
let lastDrawerTrigger = null
let orderStatusRefreshQueued = false
let orderStatusForceQueued = false
let orderStatusRefreshPromise = null

const timeModes = [
  { value: 'all', label: '全部' },
  { value: 'minute', label: '单分钟' },
  { value: 'range', label: '时间段' },
]

const currentActivity = computed(() => (
  campaigns.value.find(campaign => campaign.key === selectedCampaignKey.value)
  || campaigns.value[0]
  || null
))
const saleWindowViews = computed(() => buildAuditSaleWindowViews(currentActivity.value))
const currentCampaign = computed(() => {
  if (selectedSaleWindow.value === 'all') return currentActivity.value
  return saleWindowViews.value.find(window => String(window.deadline) === selectedSaleWindow.value)
    || currentActivity.value
})
const analyticsOrders = computed(() => currentCampaign.value?.orders || [])
const normalizedAnalyticsOrders = computed(() => analyticsOrders.value.map(order => ({
  ...order,
  analytics_session: String(order.screen_name || '').trim() || `场次 ${order.screen_id || '待核对'}`,
  analytics_tier: String(order.sku_desc || '').trim() || `票档 ${order.sku_id || '待核对'}`,
})))
const orderTimeOptions = computed(() => buildOrderTimeOptions(analyticsOrders.value))
const orderEndTimeOptions = computed(() => orderTimeOptions.value.map(option => ({
  ...option,
  disabled: Number(option.value) < Number(selectedOrderStart.value),
})))
const orderTimeWindow = computed(() => buildOrderTimeWindow(analyticsOrders.value, {
  mode: timeMode.value,
  minute: Number(selectedOrderMinute.value),
  start: Number(selectedOrderStart.value),
  end: Number(selectedOrderEnd.value),
}))
const orderChart = computed(() => buildOrderLineChart(orderTimeWindow.value))
const chartSubtitle = computed(() => {
  if (!orderTimeWindow.value.start) return '当前成功订单尚无平台下单时间'
  return `${campaignDateLabel(currentCampaign.value)} 开抢 · ${orderTimeRangeText.value}`
})
const orderTimeRangeText = computed(() => {
  if (!orderTimeWindow.value.start) return '下单时间待核对'
  if (timeMode.value === 'minute') return `查看 ${shortOrderTime(Number(selectedOrderMinute.value))} 这一分钟`
  if (timeMode.value === 'range') return `${shortOrderTime(Number(selectedOrderStart.value))}—${shortOrderTime(Number(selectedOrderEnd.value))}`
  return '全部真实下单时间'
})
const timeWindowStatus = computed(() => {
  if (!orderTimeOptions.value.length) return '当前活动没有可选择的下单时间'
  if (timeMode.value === 'minute') return `正在查看 ${shortOrderTime(Number(selectedOrderMinute.value))}`
  if (timeMode.value === 'range') return `正在查看 ${shortOrderTime(Number(selectedOrderStart.value))}—${shortOrderTime(Number(selectedOrderEnd.value))}`
  return '已显示当前开抢时间的全部下单时间'
})
const peakText = computed(() => orderChart.value.peak
  ? `${orderChart.value.peak.label} · ${orderChart.value.peak.orders} 单`
  : '暂无峰值')
const rootTierRows = computed(() => groupAuditOrders(normalizedAnalyticsOrders.value, 'analytics_tier', '票档待核对'))
const hiddenTierLabels = computed(() => rootTierRows.value.slice(4).map(row => row.label))
const breakdownRows = computed(() => {
  const drill = breakdownDrill.value
  if (drill?.kind === 'picker') {
    return rootTierRows.value.filter(row => hiddenTierLabels.value.includes(row.label)).map(row => ({ ...row, action: 'tier' }))
  }
  if (drill?.kind === 'session') {
    return groupAuditOrders(
      normalizedAnalyticsOrders.value.filter(order => order.analytics_session === drill.value),
      'analytics_tier',
      '票档待核对',
    )
  }
  if (drill?.kind === 'tier') {
    return groupAuditOrders(
      normalizedAnalyticsOrders.value.filter(order => order.analytics_tier === drill.value),
      'analytics_session',
      '场次待核对',
    )
  }
  if (breakdownDimension.value === 'sessions') {
    return groupAuditOrders(normalizedAnalyticsOrders.value, 'analytics_session', '场次待核对')
      .map(row => ({ ...row, action: 'session' }))
  }
  const visible = rootTierRows.value.slice(0, 4).map(row => ({ ...row, action: 'tier' }))
  if (!hiddenTierLabels.value.length) return visible
  return [...visible, {
    label: `其他 ${hiddenTierLabels.value.length} 个票档`,
    orders: rootTierRows.value.slice(4).reduce((sum, row) => sum + row.orders, 0),
    action: 'other',
    other: true,
  }]
})
const breakdownTotal = computed(() => {
  const drill = breakdownDrill.value
  if (drill?.kind === 'session') return normalizedAnalyticsOrders.value.filter(order => order.analytics_session === drill.value).length
  if (drill?.kind === 'tier') return normalizedAnalyticsOrders.value.filter(order => order.analytics_tier === drill.value).length
  if (drill?.kind === 'picker') return rootTierRows.value.slice(4).reduce((sum, row) => sum + row.orders, 0)
  return normalizedAnalyticsOrders.value.length
})
const breakdownTitle = computed(() => {
  const drill = breakdownDrill.value
  if (drill?.kind === 'picker') return '选择具体票档'
  if (drill?.kind === 'session') return `${drill.value} · 票档`
  if (drill?.kind === 'tier') return `${drill.value} · 场次`
  return '成功订单构成'
})
const breakdownNote = computed(() => {
  const drill = breakdownDrill.value
  if (drill?.kind === 'picker') return `从其他 ${hiddenTierLabels.value.length} 个票档中选择一个查看场次分布`
  if (drill?.kind === 'session') return `该场次共 ${breakdownTotal.value} 笔订单，以下为各票档构成`
  if (drill?.kind === 'tier') return `该票档共 ${breakdownTotal.value} 笔订单，以下为各比赛场次构成`
  return breakdownDimension.value === 'sessions'
    ? '点击场次查看该场次下各票档的订单'
    : '点击票档查看该票档下各场次的订单'
})
const managerFilteredOrders = computed(() => filterAuditOrders(
  currentCampaign.value,
  selectedManagerId.value,
))
const timeFilteredOrders = computed(() => {
  const point = selectedChartPoint.value
  if (!point) return managerFilteredOrders.value
  return filterOrdersForTimePoint(
    managerFilteredOrders.value,
    point.value,
    point.granularity,
  )
})
const filteredOrders = computed(() => (
  filterAuditOrdersByXianyu(timeFilteredOrders.value, orderSearchKeyword.value)
))
const totalPages = computed(() => Math.max(1, Math.ceil(filteredOrders.value.length / PAGE_SIZE)))
const pagedOrders = computed(() => {
  const start = (currentPage.value - 1) * PAGE_SIZE
  return filteredOrders.value.slice(start, start + PAGE_SIZE)
})
const pageStart = computed(() => filteredOrders.value.length ? (currentPage.value - 1) * PAGE_SIZE + 1 : 0)
const pageEnd = computed(() => Math.min(currentPage.value * PAGE_SIZE, filteredOrders.value.length))
const visibleStatusTargets = computed(() => pagedOrders.value
  .filter(order => order.order_id && order.account_id)
  .map(order => ({ order_id: String(order.order_id), account_id: String(order.account_id) })))
const lifecycleStages = computed(() => {
  const campaign = currentCampaign.value
  if (!campaign) return []
  return [
    { label: '抢票申请', value: campaign.applications, ratio: '100%', note: '用户端与管理端提交的全部申请' },
    { label: '进程已启动', value: campaign.started, ratio: percent(campaign.started, campaign.applications), note: 'Worker 返回实际启动证据' },
    { label: '已结束执行', value: campaign.finished, ratio: percent(campaign.finished, campaign.started), note: `成功 ${campaign.success} · 人工终止 ${campaign.terminated}` },
    { label: '抢票成功', value: campaign.success, ratio: auditRateText(campaign), note: campaign.reviewAdjustment ? `${campaign.reviewAdjustment.scopeLabel} · ${campaign.demandSuccess}/${campaign.demandStarted} 组购买人成功` : `${campaign.demandSuccess}/${campaign.demandStarted} 组需求成功${campaign.excludedBeforeOpening ? ` · 排除开票前终止 ${campaign.excludedBeforeOpening} 条` : ''}` },
  ]
})
const orderScopeText = computed(() => {
  const campaign = currentCampaign.value
  if (!campaign) return ''
  const manager = selectedManagerId.value === 'all'
    ? '全部代理'
    : campaign.managers.find(item => item.id === selectedManagerId.value)?.name || '所选代理'
  return `${campaignDateLabel(campaign)} · ${manager}`
})
const orderStatusMessage = computed(() => {
  if (props.cppAudit) return visibleStatusTargets.value.length ? 'CPP 成功结果已确认' : '当前页没有可查询的订单号'
  if (orderStatusLoading.value) return '正在查询 B 站实际订单状态'
  if (orderStatusError.value) return orderStatusError.value
  if (orderStatusesUpdatedAt.value) return `平台状态 ${relativeTime(orderStatusesUpdatedAt.value)}`
  return visibleStatusTargets.value.length ? '等待查询平台订单状态' : '当前页没有可查询的订单号'
})

watch(campaigns, values => {
  if (!values.length) {
    selectedCampaignKey.value = ''
    selectedSaleWindow.value = 'all'
    expandedCampaignKey.value = ''
    return
  }
  if (!values.some(campaign => campaign.key === selectedCampaignKey.value)) {
    selectedCampaignKey.value = values[0].key
    selectedSaleWindow.value = 'all'
  }
  if (!values.some(campaign => campaign.key === expandedCampaignKey.value)) expandedCampaignKey.value = ''
  auditUpdatedAt.value = Date.now()
}, { immediate: true })
watch(selectedCampaignKey, () => {
  selectedManagerId.value = 'all'
  currentPage.value = 1
  closeOrder()
})
watch(saleWindowViews, values => {
  if (
    selectedSaleWindow.value !== 'all'
    && !values.some(window => String(window.deadline) === selectedSaleWindow.value)
  ) selectedSaleWindow.value = 'all'
})
watch(selectedSaleWindow, () => {
  selectedManagerId.value = 'all'
  currentPage.value = 1
  closeOrder()
})
watch(selectedManagerId, () => { currentPage.value = 1 })
watch(orderSearchKeyword, () => { currentPage.value = 1 })
watch(
  () => `${currentCampaign.value?.key || ''}|${currentCampaign.value?.deadline || 0}|${currentCampaign.value?.saleWindowCount || 0}`,
  resetOrderAnalytics,
  { immediate: true },
)
watch(selectedOrderStart, value => {
  if (Number(selectedOrderEnd.value) < Number(value)) selectedOrderEnd.value = String(value)
})
watch(totalPages, pages => { if (currentPage.value > pages) currentPage.value = pages })
watch(
  () => visibleStatusTargets.value.map(item => `${item.account_id}|${item.order_id}`).join(','),
  value => { if (value) refreshOrderStatuses(false) },
  { immediate: true },
)

function campaignBatches(campaign) { return campaignBatchViews.value.get(campaign.key) || [] }
function isCampaignExpanded(key) { return expandedCampaignKey.value === key }
function toggleCampaignExpanded(key) { expandedCampaignKey.value = isCampaignExpanded(key) ? '' : key }
function selectCampaign(key) {
  selectedCampaignKey.value = key
  selectedSaleWindow.value = 'all'
  expandedCampaignKey.value = campaignBatchViews.value.get(key)?.length ? key : ''
}
function selectCampaignBatch(campaign, window) {
  selectedCampaignKey.value = campaign.key
  selectedSaleWindow.value = String(window.deadline)
  expandedCampaignKey.value = campaign.key
}
function selectManager(id) { selectedManagerId.value = selectedManagerId.value === id ? 'all' : String(id) }
function resetOrderAnalytics() {
  const options = orderTimeOptions.value
  const minuteCounts = new Map()
  for (const order of analyticsOrders.value) {
    const timestamp = Number(order.order_created_at || 0)
    if (!timestamp) continue
    const minute = Math.floor(timestamp / 60) * 60
    minuteCounts.set(minute, (minuteCounts.get(minute) || 0) + 1)
  }
  const peakMinute = [...minuteCounts.entries()].sort((left, right) => right[1] - left[1] || left[0] - right[0])[0]?.[0]
  selectedOrderMinute.value = String(peakMinute || options[0]?.value || '')
  selectedOrderStart.value = String(options[0]?.value || '')
  selectedOrderEnd.value = String(options.at(-1)?.value || '')
  timeMode.value = 'all'
  breakdownDimension.value = 'sessions'
  breakdownDrill.value = null
  selectedChartPoint.value = null
  hideChartPoint()
}
function setTimeMode(mode) {
  timeMode.value = mode
  selectedChartPoint.value = null
  hideChartPoint()
}
function shortOrderTime(timestamp, withSeconds = false) {
  if (!timestamp) return '时间待核对'
  return new Date(Number(timestamp) * 1000).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    ...(withSeconds ? { second: '2-digit' } : {}),
  })
}
function chartAxisValue(value) {
  return Number.isInteger(value) ? value : Number(value).toFixed(1)
}
function showChartPoint(event, point) {
  const wrap = chartWrap.value
  const circle = event.currentTarget?.querySelector?.('.chart-point')
  if (!wrap || !circle) return
  const wrapRect = wrap.getBoundingClientRect()
  const pointRect = circle.getBoundingClientRect()
  const rawX = pointRect.left + pointRect.width / 2 - wrapRect.left
  const rawY = pointRect.top + pointRect.height / 2 - wrapRect.top
  const halfWidth = 69
  chartTooltip.value = {
    visible: true,
    left: Math.max(halfWidth + 6, Math.min(wrapRect.width - halfWidth - 6, rawX)),
    top: rawY,
    below: rawY < 58,
    label: point.label,
    orders: point.orders,
  }
}
function hideChartPoint() { chartTooltip.value = { ...chartTooltip.value, visible: false } }
function isSelectedChartPoint(point) {
  return Number(selectedChartPoint.value?.value) === Number(point?.value)
    && selectedChartPoint.value?.granularity === orderTimeWindow.value.granularity
}
async function focusChartOrders(event, point) {
  showChartPoint(event, point)
  selectedChartPoint.value = {
    value: Number(point.value),
    label: point.label,
    granularity: orderTimeWindow.value.granularity,
  }
  currentPage.value = 1
  await nextTick()
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  const behavior = reduceMotion ? 'auto' : 'smooth'
  ordersPanel.value?.focus({ preventScroll: true })
  ordersPanel.value?.scrollIntoView({ behavior, block: 'start' })
}
function clearChartOrderFilter() {
  selectedChartPoint.value = null
  currentPage.value = 1
}
function setBreakdownDimension(dimension) {
  breakdownDimension.value = dimension
  breakdownDrill.value = null
}
function drillBreakdown(row) {
  if (row.action === 'other') breakdownDrill.value = { kind: 'picker' }
  if (row.action === 'session') breakdownDrill.value = { kind: 'session', value: row.label }
  if (row.action === 'tier') breakdownDrill.value = { kind: 'tier', value: row.label }
}
function breakdownBarWidth(value) {
  const max = Math.max(...breakdownRows.value.map(row => row.orders), 1)
  return `${Number(value || 0) / max * 100}%`
}
function percent(value, total) { return total ? `${(Number(value || 0) / Number(total) * 100).toFixed(1)}%` : '—' }
function auditRateText(entry) {
  return entry.demandStarted ? `${(entry.successRate * 100).toFixed(1)}%` : '—'
}
function applicationSourceText(campaign) {
  return `用户端 ${campaign.userApplications || 0} · 管理端 ${campaign.adminApplications || 0}`
}
function managerColor(index) { return ['#2457d6', '#7057e8', '#0f9f9a', '#b96d08', '#a94675'][index % 5] }
function rateBarWidth(value) { return `${Math.min(100, Math.max(4, Number(value || 0) * 100))}%` }
function shortSaleTime(ts) { return dateParts(ts, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) }
function saleWindowButtonLabel(ts) { return shortSaleTime(ts) }
function campaignDateLabel(campaign) {
  if (campaign.saleWindowCount > 1) {
    const latest = dateParts(campaign.saleWindows[0], { month: '2-digit', day: '2-digit' })
    return `${latest} · ${campaign.saleWindowCount} 次开抢`
  }
  return shortSaleTime(campaign.deadline || campaign.latestTs)
}
function campaignSaleWindowText(campaign) {
  if (!campaign.saleWindows.length) return `${shortSaleTime(campaign.latestTs)} · 开抢时间未记录`
  if (campaign.saleWindowCount === 1) {
    return dateParts(campaign.saleWindows[0], { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) + ' 开抢'
  }
  const visible = campaign.saleWindows.slice().reverse().slice(0, 3).map(shortSaleTime)
  const remaining = campaign.saleWindowCount - visible.length
  return `${visible.join('、')}${remaining > 0 ? ` 等 ${campaign.saleWindowCount} 次` : ''}开抢`
}
function campaignSubtitle(campaign) {
  const screen = campaign.screenNames.length ? `${campaign.screenNames.length} 个场次` : '场次信息待补充'
  const sku = campaign.skuNames.length ? `${campaign.skuNames.length} 个票档` : '票档信息待补充'
  const windows = campaign.saleWindowCount > 1 ? `${campaign.saleWindowCount} 次开抢 · ` : ''
  return `${windows}${screen} · ${sku}`
}
function dateParts(ts, options) { return ts ? new Date(Number(ts) * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false, ...options }) : '时间未知' }
function resultTime(ts) { return dateParts(ts, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) }
function fullTime(ts) { return dateParts(ts, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit' }) }
function orderPlacedTime(order, full = false) {
  const ts = Number(order?.order_created_at || 0)
  if (!ts) return '平台下单时间待核对'
  return full ? fullTime(ts) : resultTime(ts)
}
function resultSourceText(order) {
  if (props.cppAudit) return 'CPP Worker 原始成功结果'
  if (order?.detail === 'confirmed_by_bilibili_order_list') return '平台订单列表兜底确认'
  if (order?.detail === 'recovered_from_bilibili_cancelled_order') return '平台已关闭订单恢复核对'
  return 'Worker 原始成功结果'
}
function relativeTime(value) {
  const seconds = Math.max(0, Math.round((Date.now() - Number(value)) / 1000))
  if (seconds < 8) return '刚刚更新'
  if (seconds < 60) return `${seconds} 秒前更新`
  return `${Math.floor(seconds / 60)} 分钟前更新`
}
function buyerText(order) { return (order.buyer_names || []).filter(Boolean).join('、') || '未记录购票人' }
function moneyText(value) {
  const cents = Number(value)
  return Number.isFinite(cents) && cents > 0 ? `¥${(cents / 100).toFixed(2)}` : '—'
}
function durationText(order) {
  const start = Number(order.started_at || order.created_at || 0)
  const end = Number(order.order_created_at || 0)
  return start && end && end >= start ? `耗时 ${Math.round(end - start)} 秒` : '耗时未知'
}

function orderStatusMeta(order) {
  if (props.cppAudit) return { text: 'CPP 已确认', className: 'completed' }
  if (!order.order_id) return { text: '订单号核对中', className: 'checking' }
  const value = auditPreferredOrderStatus(
    order,
    orderStatuses.value[auditOrderStatusKey(order)],
  )
  if (!value) return { text: '平台状态待核对', className: 'warning' }
  if (value.error) return { text: value.error, className: 'error' }
  if (!value.found) return { text: value.status_text || '近期订单未找到', className: 'warning' }
  const mainStatus = bilibiliMainOrderStatus(value.status, value.refund_status)
  if (mainStatus) return { text: mainStatus.text, className: mainStatus.className }
  const text = String(value.status_text || '')
  const state = String(value.state || '').toLowerCase()
  if (state === 'refunded' || text.includes('退款')) return { text: text || '已退款', className: 'refunded' }
  if (state === 'cancelled' || text.includes('取消')) return { text: text || '已取消', className: 'cancelled' }
  if (state === 'success') return { text: '成功', className: 'completed' }
  if (state === 'pending' || Number(value.status) === 1) return { text: text || '待支付', className: 'pending' }
  if (state === 'completed' || Number(value.status) === 2) return { text: text || '已完成', className: 'completed' }
  if (state === 'closed' || Number(value.status) === 4) return { text: text || '已关闭', className: 'closed' }
  if (state === 'created') return { text: '平台最终状态未核对', className: 'warning' }
  return { text: value.status_text || `状态 ${value.status}`, className: 'unknown' }
}
function orderStatusDetail(order) {
  if (props.cppAudit) return 'CPP Worker 已确认成功；不查询 B 站订单接口'
  const value = auditPreferredOrderStatus(
    order,
    orderStatuses.value[auditOrderStatusKey(order)],
  )
  if (!order.order_id) return '抢票结果已确认，订单号仍在后台核对'
  if (value?.error) return `${value.error}，可关闭详情后手动刷新当前页状态`
  if (value?.stale && value?.refreshed_at) {
    return `最后检测于 ${fullTime(value.refreshed_at)}；本次刷新：${value.refresh_error || '未取得最新状态'}`
  }
  if (value?.source === 'audit_result') return `订单列表确认于 ${fullTime(value.refreshed_at)}`
  if (value?.refreshed_at) return `平台状态查询于 ${fullTime(value.refreshed_at)}`
  return '审计记录已确认订单创建'
}

async function refreshOrderStatuses(force = false) {
  if (props.cppAudit) {
    orderStatusesUpdatedAt.value = Date.now()
    return
  }
  const targets = visibleStatusTargets.value
  if (!targets.length) return
  if (orderStatusLoading.value) {
    orderStatusRefreshQueued = true
    orderStatusForceQueued = orderStatusForceQueued || force
    return orderStatusRefreshPromise
  }
  const requestSeq = ++orderStatusRequestSeq.value
  orderStatusLoading.value = true
  orderStatusError.value = ''
  const request = store.trackPageSync(['auditStatuses'], () => api.bilibiliOrderStatuses(targets, force))
  orderStatusRefreshPromise = request
  try {
    const response = await request
    if (requestSeq !== orderStatusRequestSeq.value) return
    const incoming = { ...(response.statuses || {}) }
    for (const order of pagedOrders.value) {
      const key = auditOrderStatusKey(order)
      if (Object.hasOwn(incoming, key)) {
        incoming[key] = auditPreferredOrderStatus(order, incoming[key])
      }
    }
    orderStatuses.value = { ...orderStatuses.value, ...incoming }
    orderStatusesUpdatedAt.value = Number(response.refreshed_at || Date.now() / 1000) * 1000
  } catch (error) {
    if (requestSeq === orderStatusRequestSeq.value) orderStatusError.value = error.message || '平台订单状态刷新失败'
  } finally {
    if (requestSeq === orderStatusRequestSeq.value) {
      if (orderStatusRefreshPromise === request) orderStatusRefreshPromise = null
      orderStatusLoading.value = false
      if (orderStatusRefreshQueued) {
        const queuedForce = orderStatusForceQueued
        orderStatusRefreshQueued = false
        orderStatusForceQueued = false
        queueMicrotask(() => refreshOrderStatuses(queuedForce))
      }
    }
  }
}

async function refreshPage() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    if (props.refreshOverride) await props.refreshOverride()
    else await store.refreshAudit()
    auditUpdatedAt.value = Date.now()
    await refreshOrderStatuses(true)
  } catch {
    // 请求错误由统一同步标签显示，保留现有数据并允许再次刷新。
  } finally {
    refreshing.value = false
  }
}

function exportOrders() {
  if (!currentCampaign.value || !filteredOrders.value.length) return
  const rows = [['活动开抢时间', '活动', '订单号', '平台状态', '代理', '账号', '购票人', '场次', '票档', '张数', '金额(分)', '下单时间', '结果确认来源', 'Worker']]
  for (const order of filteredOrders.value) {
    rows.push([
      campaignSaleWindowText(currentCampaign.value), currentCampaign.value.title, order.order_id,
      orderStatusMeta(order).text, order.owner.name, order.account_label || order.account_id,
      buyerText(order), order.screen_name, order.sku_desc, order.ticket_count,
      order.pay_money, orderPlacedTime(order, true), resultSourceText(order), order.worker_id,
    ])
  }
  const csv = '\ufeff' + rows.map(row => row.map(value => `"${String(value ?? '').replaceAll('"', '""')}"`).join(',')).join('\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `审计记录-${currentCampaign.value.projectId || 'activity'}-${Math.round(currentCampaign.value.deadline || currentCampaign.value.latestTs)}.csv`
  link.click()
  URL.revokeObjectURL(url)
}

function isDetectedPlatformStatus(status) {
  return Boolean(
    status?.found
    && !status?.error
    && String(status?.state || '').toLowerCase() !== 'created'
  )
}

async function ensureOrderStatus(order) {
  const key = auditOrderStatusKey(order)
  let status = auditPreferredOrderStatus(order, orderStatuses.value[key])
  if (isDetectedPlatformStatus(status)) return status
  if (orderStatusRefreshPromise) {
    try { await orderStatusRefreshPromise } catch { /* 单笔请求会再次给出明确错误 */ }
    status = auditPreferredOrderStatus(order, orderStatuses.value[key])
    if (isDetectedPlatformStatus(status)) return status
  }
  const response = await api.bilibiliOrderStatuses([{
    account_id: String(order.account_id),
    order_id: String(order.order_id),
  }], true)
  status = auditPreferredOrderStatus(order, response.statuses?.[key]) || {
    account_id: String(order.account_id),
    order_id: String(order.order_id),
    found: false,
    error: '平台订单状态查询未返回结果',
  }
  orderStatuses.value = { ...orderStatuses.value, [key]: status }
  orderStatusesUpdatedAt.value = Number(response.refreshed_at || Date.now() / 1000) * 1000
  return status
}

async function openOrder(order, event) {
  lastDrawerTrigger = event?.currentTarget || document.activeElement
  drawerSide.value = drawerSideFromTrigger(lastDrawerTrigger)
  if (props.cppAudit) {
    drawerOrder.value = order
    await nextTick()
    drawerClose.value?.focus()
    return
  }
  const key = auditOrderStatusKey(order)
  const persistedStatus = auditPreferredOrderStatus(order, orderStatuses.value[key])
  if (isDetectedPlatformStatus(persistedStatus)) {
    drawerOrder.value = order
    await nextTick()
    drawerClose.value?.focus()
    return
  }
  if (openingOrderKey.value === key) return
  openingOrderKey.value = key
  try {
    await ensureOrderStatus(order)
  } catch (error) {
    orderStatuses.value = {
      ...orderStatuses.value,
      [key]: {
        account_id: String(order.account_id || ''),
        order_id: String(order.order_id || ''),
        found: false,
        error: error.message || '平台订单状态查询失败',
      },
    }
  } finally {
    openingOrderKey.value = ''
  }
  drawerOrder.value = order
  await nextTick()
  drawerClose.value?.focus()
}
function closeOrder() {
  if (!drawerOrder.value) return
  drawerOrder.value = null
  nextTick(() => lastDrawerTrigger?.focus?.())
}
function onKeydown(event) { if (event.key === 'Escape' && drawerOrder.value) closeOrder() }
function onDrawerPointerdown(event) {
  if (drawerOrder.value && pointerIsOutsideDrawer(event, orderDrawer.value, lastDrawerTrigger)) closeOrder()
}

onActivated(() => {
  document.addEventListener('keydown', onKeydown)
  document.addEventListener('pointerdown', onDrawerPointerdown, true)
})
onDeactivated(() => {
  document.removeEventListener('keydown', onKeydown)
  document.removeEventListener('pointerdown', onDrawerPointerdown, true)
})
onUnmounted(() => {
  document.removeEventListener('keydown', onKeydown)
  document.removeEventListener('pointerdown', onDrawerPointerdown, true)
})
</script>

<style scoped>
.sr-only { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
.spinning { animation:audit-spin .8s linear infinite; }
@keyframes audit-spin { to { transform:rotate(360deg); } }
.analytics-grid { display:grid; grid-template-columns:minmax(620px,2.15fr) minmax(330px,1fr); gap:12px; align-items:stretch; margin-bottom:14px; }
.order-time-panel { min-width:0; min-height:500px; height:auto; padding:17px 18px 13px; margin:0; overflow:hidden; }
.analytics-head { min-height:52px; display:flex; align-items:flex-start; justify-content:space-between; gap:18px; }
.analytics-head h2, .breakdown-head h2 { margin:0 0 2px; font-size:17px; letter-spacing:-.02em; }
.analytics-head p:last-child { margin:0; color:var(--muted); font-size:10px; }
.peak-chip { min-width:172px; display:grid; gap:1px; padding:8px 11px; border-left:3px solid var(--blue); border-radius:0 10px 10px 0; background:var(--soft-blue); }
.peak-chip small { color:var(--muted); font-size:9px; }
.peak-chip b { font-size:10px; font-variant-numeric:tabular-nums; }
.time-filter { height:82px; display:flex; align-items:center; gap:8px 10px; margin-top:7px; padding:8px; border:1px solid var(--line-soft); border-radius:14px; background:#f7f9fc; }
.time-modes { min-height:44px; display:flex; flex:0 0 auto; align-items:center; padding:3px; border:1px solid var(--border); border-radius:10px; background:#edf2f8; }
.time-modes button, .breakdown-tabs button { min-height:44px; padding:6px 11px; border:0; border-radius:7px; color:var(--muted); background:transparent; font-size:10px; font-weight:var(--font-medium); }
.time-modes button:hover, .breakdown-tabs button:hover { color:var(--blue); }
.time-modes button.active, .breakdown-tabs button.active { color:var(--blue); background:#fff; box-shadow:0 3px 10px rgba(35,57,91,.1); }
.time-modes button:focus-visible, .breakdown-tabs button:focus-visible, .breakdown-back:focus-visible, .breakdown-row:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
.time-filter > p { margin:0 0 0 auto; color:var(--muted); font-size:9px; }
.time-select-fields, .range-fields { min-height:64px; display:flex; align-items:flex-end; gap:9px; }
.time-select-field { display:grid; gap:4px; }
.time-select-label { color:var(--muted); font-size:8px; font-weight:750; }
.range-fields > i { width:22px; height:48px; position:relative; }
.range-fields > i::before { content:""; position:absolute; top:24px; right:2px; left:2px; height:1px; background:#c7d3e3; }
.range-fields > i::after { content:""; position:absolute; top:20px; right:1px; width:7px; height:7px; border-top:1px solid #9aa9bd; border-right:1px solid #9aa9bd; transform:rotate(45deg); }
.chart-meta { height:31px; display:flex; align-items:center; gap:15px; padding:5px 3px 1px; color:var(--muted); font-size:9px; }
.chart-meta span { display:flex; align-items:center; gap:6px; }
.chart-meta span i { width:18px; height:3px; border-radius:999px; background:var(--blue); }
.chart-meta strong { color:var(--ink); font-size:10px; }
.chart-meta small { margin-left:auto; color:var(--subtle); font-size:9px; }
.line-chart-wrap { position:relative; height:260px; }
.line-chart { width:100%; height:260px; display:block; overflow:visible; }
.line-chart .grid-line { stroke:#e5ecf5; stroke-width:1; }
.line-chart .axis-line { stroke:#cbd6e5; stroke-width:1; }
.line-chart .axis-label { fill:var(--subtle); font-family:inherit; font-size:10px; }
.line-chart .x-label { fill:var(--muted); font-family:inherit; font-size:9px; }
.line-chart .chart-area { fill:url(#auditAreaGradient); opacity:.4; }
.line-chart .chart-series { fill:none; stroke:var(--blue); stroke-width:3; stroke-linejoin:round; stroke-linecap:round; }
.line-chart .point-target { cursor:pointer; outline:none; }
.line-chart .point-hit { fill:transparent; stroke:none; pointer-events:all; }
.line-chart .chart-point { fill:var(--teal); stroke:#fff; stroke-width:3; pointer-events:none; }
.line-chart .point-target:hover .chart-point, .line-chart .point-target:focus .chart-point { fill:var(--teal); stroke:#fff; }
.line-chart .point-target.selected .chart-point { fill:var(--soft-blue); stroke:var(--blue); stroke-width:4; }
.line-chart .break-bg { fill:#f6f8fb; }
.line-chart .break-slash { stroke:var(--subtle); stroke-width:2; }
.line-chart .break-label { fill:var(--subtle); font-family:inherit; font-size:8px; text-anchor:middle; }
.line-chart .value-label { fill:var(--ink); font-family:inherit; font-size:10px; font-weight:850; text-anchor:middle; pointer-events:none; }
.line-chart .empty-chart-bg { fill:#f7f9fc; stroke:#e3eaf3; }
.line-chart .empty-chart-title { fill:var(--ink); font-family:inherit; font-size:15px; font-weight:800; text-anchor:middle; }
.line-chart .empty-chart-copy { fill:var(--muted); font-family:inherit; font-size:10px; text-anchor:middle; }
.chart-tooltip { min-width:138px; position:absolute; z-index:4; padding:8px 9px; border-radius:9px; color:#fff; background:rgba(20,31,52,.94); box-shadow:0 12px 28px rgba(17,28,48,.22); pointer-events:none; transform:translate(-50%,calc(-100% - 9px)); }
.chart-tooltip.below { transform:translate(-50%,10px); }
.chart-tooltip b, .chart-tooltip span { display:block; font-size:10px; }
.chart-tooltip span { color:#dbe4f4; font-size:9px; }
.chart-summary { height:29px; display:flex; align-items:center; justify-content:space-between; gap:9px; padding:8px 3px 0; border-top:1px solid var(--line-soft); color:var(--muted); font-size:9px; }
.chart-summary span { display:flex; align-items:center; gap:5px; white-space:nowrap; }
.chart-summary i { width:6px; height:6px; border-radius:50%; background:var(--teal); }
.chart-summary span:first-child i { background:var(--blue); }
.chart-summary span:last-child i { background:#b96d08; }
.chart-summary b { color:var(--ink); }
.analytics-side { min-width:0; display:grid; grid-template-rows:142px 346px; gap:12px; }
.metric-mosaic { display:grid; grid-template-columns:1.1fr .9fr; grid-template-rows:1fr 1fr; gap:8px; }
.analytics-kpi { min-width:0; display:flex; align-items:center; gap:10px; padding:8px 10px; border:1px solid rgba(255,255,255,.94); border-radius:16px; background:var(--card); box-shadow:0 10px 27px rgba(38,61,98,.065); }
.analytics-kpi.success { grid-row:1/3; align-items:flex-start; flex-direction:column; justify-content:center; padding:11px 12px; background:linear-gradient(145deg,var(--soft-teal),rgba(255,255,255,.97)); }
.analytics-kpi > div { min-width:0; display:grid; grid-template-columns:1fr auto; align-items:end; gap:0 6px; }
.analytics-kpi.success > div { display:block; }
.analytics-kpi small { display:block; color:var(--muted); font-size:10px; font-weight:750; }
.analytics-kpi strong { grid-column:2; grid-row:1; display:block; margin:0; font-size:22px; line-height:1; font-variant-numeric:tabular-nums; }
.analytics-kpi.success strong { margin:3px 0; font-size:38px; }
.analytics-kpi p { grid-column:1/-1; margin:2px 0 0; overflow:hidden; color:var(--subtle); font-size:8px; white-space:nowrap; text-overflow:ellipsis; }
.breakdown-panel { height:346px; min-height:346px; max-height:346px; padding:15px; margin:0; overflow:hidden; }
.breakdown-head { height:47px; min-height:47px; display:flex; align-items:flex-start; justify-content:space-between; gap:8px; }
.breakdown-title { min-width:0; display:flex; align-items:center; gap:7px; }
.breakdown-title > div { min-width:0; }
.breakdown-title h2 { overflow:hidden; white-space:nowrap; text-overflow:ellipsis; }
.breakdown-back { width:44px; height:44px; display:grid; flex:0 0 auto; place-items:center; border:1px solid var(--border); border-radius:11px; color:var(--blue); background:#f7f9fc; }
.breakdown-back:hover { background:var(--soft-blue); }
.breakdown-back svg, .breakdown-row > svg { width:16px; fill:none; stroke:currentColor; stroke-width:2; stroke-linecap:round; stroke-linejoin:round; }
.breakdown-tabs { min-height:44px; display:flex; padding:3px; border:1px solid var(--border); border-radius:10px; background:#f5f8fc; }
.breakdown-tabs button { padding:5px 8px; }
.breakdown-note { height:21px; min-height:21px; margin:3px 0 4px; overflow:hidden; color:var(--muted); font-size:9px; white-space:nowrap; text-overflow:ellipsis; }
.breakdown-list { height:238px; max-height:238px; display:grid; align-content:start; gap:4px; overflow-y:auto; overscroll-behavior:contain; scrollbar-gutter:stable; scrollbar-width:thin; scrollbar-color:#c9d5e4 transparent; }
.breakdown-list.picker { grid-template-columns:1fr 1fr; gap:7px; }
.breakdown-row { width:100%; min-height:43px; display:grid; grid-template-columns:23px minmax(0,1fr) 42px 38px 18px; gap:7px; align-items:center; padding:4px; border:1px solid transparent; border-radius:9px; color:var(--ink); background:transparent; text-align:left; }
.breakdown-row:hover { border-color:#d7e2f2; background:#f5f8fd; }
.breakdown-row.readonly { grid-template-columns:23px minmax(0,1fr) 42px 38px; cursor:default; }
.breakdown-row.readonly:hover { border-color:transparent; background:transparent; }
.breakdown-row.other { margin-top:2px; border-top:1px dashed var(--border); border-radius:0; }
.rank-index { width:22px; height:22px; display:grid; place-items:center; border-radius:7px; color:var(--blue); background:var(--soft-blue); font-size:9px; font-weight:850; }
.rank-main { min-width:0; display:grid; gap:4px; }
.rank-main b { overflow:hidden; font-size:9px; white-space:nowrap; text-overflow:ellipsis; }
.rank-main i { height:5px; overflow:hidden; border-radius:999px; background:#edf1f6; }
.rank-main em { height:100%; display:block; border-radius:inherit; background:linear-gradient(90deg,var(--blue),var(--violet)); }
.breakdown-row > strong { font-size:9px; text-align:right; }
.breakdown-row > small { color:var(--subtle); font-size:8px; text-align:right; }
.breakdown-row > svg { color:#8a9ab2; }
.metric-icon { width:36px; height:36px; display:grid; flex:0 0 auto; place-items:center; border-radius:11px; }
.metric-icon svg { width:18px; height:18px; fill:none; stroke:currentColor; stroke-width:1.9; stroke-linecap:round; stroke-linejoin:round; }
.metric-icon.blue { color:var(--blue); background:var(--soft-blue); }
.metric-icon.violet { color:var(--violet); background:var(--soft-violet); }
.metric-icon.teal { color:var(--teal); background:var(--soft-teal); }
.audit-workspace { display:grid; grid-template-columns:280px minmax(0,1fr); gap:14px; align-items:start; }
.campaign-panel { position:sticky; top:74px; padding:0; overflow:hidden; }
.campaign-directory-head { min-height:78px; display:flex; align-items:center; justify-content:space-between; gap:10px; padding:14px 16px; border-bottom:1px solid var(--border); }
.campaign-directory-head h2 { margin:0; font-size:19px; }
.campaign-directory-head > span { display:grid; place-items:center; min-width:28px; height:28px; border-radius:9px; color:var(--blue); background:var(--soft-blue); font-size:12px; font-weight:800; }
.panel-head h2 { font-size:18px; }
.count-badge { display:inline-flex; align-items:center; justify-content:center; min-width:25px; min-height:25px; padding:2px 7px; border-radius:999px; color:var(--blue); background:var(--soft-blue); font-size:12px; font-weight:800; }
.campaign-list { display:grid; gap:4px; max-height:calc(100vh - 172px); overflow-y:auto; padding:10px; }
.campaign-item { width:100%; min-height:58px; display:grid; grid-template-columns:36px minmax(0,1fr); align-items:center; gap:9px; padding:8px 9px; border:1px solid transparent; border-radius:12px; color:var(--ink); background:transparent; text-align:left; transition:background-color .18s ease,border-color .18s ease,box-shadow .18s ease; }
.campaign-item:hover { border-color:var(--border); background:rgba(255,255,255,.7); }
.campaign-item.active { border-color:rgba(36,87,214,.18); background:linear-gradient(135deg,rgba(238,245,255,.96),rgba(242,240,255,.84)); box-shadow:0 7px 18px rgba(36,87,214,.07); }
.campaign-directory-icon { display:grid; place-items:center; width:36px; height:36px; border-radius:11px; color:var(--blue); background:var(--soft-blue); }
.campaign-directory-icon svg { width:17px; height:17px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.campaign-directory-icon.violet { color:var(--violet); background:var(--soft-violet); }
.campaign-directory-icon.teal { color:var(--teal); background:var(--soft-teal); }
.campaign-directory-icon.cyan { color:#1687a4; background:rgba(43,187,216,.12); }
.campaign-item-copy { min-width:0; display:grid; gap:2px; }
.campaign-item-copy strong,.campaign-item-copy small { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.campaign-item-copy strong { font-size:13px; }
.campaign-item-copy small { color:var(--subtle); font-size:11px; }
.campaign-tree { min-width:0; }
.campaign-tree-row { display:grid; grid-template-columns:minmax(0,1fr); align-items:stretch; gap:2px; border-radius:12px; }
.campaign-tree-row.expandable { grid-template-columns:minmax(0,1fr) 34px; }
.campaign-tree-row.childActive .campaign-item { color:var(--blue); background:rgba(238,245,255,.62); }
.campaign-expand { display:grid; place-items:center; width:34px; min-height:44px; padding:0; border:0; border-radius:9px; color:var(--subtle); background:transparent; }
.campaign-expand:hover { color:var(--blue); background:var(--soft-blue); }
.campaign-expand svg { width:14px; height:14px; fill:none; stroke:currentColor; stroke-width:2; transition:transform .18s ease; }
.campaign-expand svg.expanded { transform:rotate(90deg); }
.campaign-batches { display:grid; gap:2px; margin:2px 8px 5px 27px; padding-left:13px; border-left:1px solid rgba(36,87,214,.18); }
.campaign-batches button { width:100%; display:grid; grid-template-columns:8px minmax(0,1fr); align-items:center; gap:8px; min-height:44px; padding:5px 8px; border:0; border-radius:9px; color:var(--muted); background:transparent; text-align:left; }
.campaign-batches button:hover { color:var(--ink); background:rgba(238,245,255,.58); }
.campaign-batches button.active { color:var(--blue); background:var(--soft-blue); }
.batch-dot { width:6px; height:6px; border-radius:50%; background:var(--blue); box-shadow:0 0 0 3px rgba(36,87,214,.09); }
.campaign-batch-copy { min-width:0; display:grid; gap:1px; }
.campaign-batch-copy strong,.campaign-batch-copy small { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.campaign-batch-copy strong { font-size:11px; }
.campaign-batch-copy small { color:var(--subtle); font-size:9px; }
.campaign-status { display:inline-flex; align-items:center; min-height:24px; padding:2px 8px; border-radius:999px; font-size:10px; font-weight:800; white-space:nowrap; }
.campaign-status.running { color:var(--blue); background:var(--soft-blue); }
.campaign-status.pending { color:#9a5c08; background:#fff4df; }
.campaign-status.ended { color:var(--teal); background:var(--soft-teal); }
.audit-detail { min-width:0; display:grid; gap:14px; }
.campaign-hero { min-height:122px; display:flex; align-items:center; justify-content:space-between; gap:22px; padding:20px 22px; margin:0; background:linear-gradient(125deg,rgba(255,255,255,.95),rgba(238,245,255,.9)); }
.campaign-hero h2 { margin:5px 0 3px; font-size:24px; letter-spacing:-.02em; }
.campaign-hero p { color:var(--muted); }
.hero-meta { display:flex; align-items:center; flex-wrap:wrap; gap:8px 11px; color:var(--muted); font-size:11px; }
.hero-meta > span:not(:first-child) { padding-left:11px; border-left:1px solid var(--border); }
.comparison { min-width:220px; display:grid; gap:2px; padding:11px 14px; border-left:3px solid var(--subtle); border-radius:0 11px 11px 0; background:rgba(255,255,255,.7); }
.comparison span, .comparison small { color:var(--muted); font-size:10px; }
.comparison strong { font-size:14px; }
.comparison.positive { border-left-color:var(--teal); }
.comparison.positive strong { color:var(--teal); }
.comparison.negative { border-left-color:var(--danger); }
.comparison.negative strong { color:var(--danger); }
.lifecycle-card, .manager-panel, .orders-panel { margin:0; }
.orders-panel { min-width:0; scroll-margin-top:18px; }
.orders-panel:focus-visible { outline:2px solid var(--blue); outline-offset:3px; }
.chart-order-filter { display:flex; align-items:center; gap:8px; margin-top:7px; flex-wrap:wrap; }
.chart-order-filter span { min-height:30px; display:inline-flex; align-items:center; padding:4px 10px; border:1px solid rgba(36,87,214,.18); border-radius:999px; color:var(--blue); background:var(--soft-blue); font-size:11px; font-weight:760; }
.chart-order-filter button { min-height:44px; padding:6px 10px; border:0; border-radius:9px; color:var(--blue); background:transparent; font:inherit; font-size:11px; font-weight:var(--font-medium); }
.chart-order-filter button:hover, .chart-order-filter button:focus-visible { background:var(--soft-blue); }
.chart-order-filter button:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
.lifecycle-head { align-items:flex-start; }
.lifecycle-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:9px; }
.lifecycle-stage { position:relative; height:126px; min-height:126px; display:grid; align-content:center; gap:2px; padding:10px; overflow:hidden; border:1px solid var(--line-soft); border-radius:14px; background:#f9fbfe; }
.lifecycle-stage:not(:last-child)::after { content:""; position:absolute; z-index:2; top:50%; right:-6px; width:12px; height:12px; border-top:1px solid var(--border); border-right:1px solid var(--border); background:#fff; transform:translateY(-50%) rotate(45deg); }
.lifecycle-stage > span { color:var(--muted); font-size:11px; font-weight:700; }
.lifecycle-stage strong { font-size:26px; line-height:1.1; font-variant-numeric:tabular-nums; }
.lifecycle-stage small { color:var(--blue); font-size:11px; font-weight:760; }
.lifecycle-stage p { margin-top:4px; color:var(--subtle); font-size:10px; }
.lifecycle-stage.success { border-color:rgba(15,159,154,.2); background:var(--soft-teal); }
.lifecycle-stage.success small { color:var(--teal); }
.manager-head { align-items:center; }
.orders-head { align-items:center; flex-wrap:wrap; }
.owner-filter { min-height:34px; padding:5px 11px; border:1px solid var(--border); border-radius:999px; color:var(--muted); background:#fff; font-size:11px; font-weight:700; }
.owner-filter.active, .owner-filter:hover { color:var(--blue); border-color:rgba(36,87,214,.22); background:var(--soft-blue); }
.manager-table { overflow:hidden; border:1px solid var(--border); border-radius:14px; }
.manager-table-head, .manager-row { display:grid; grid-template-columns:minmax(170px,1.25fr) repeat(5,minmax(70px,.55fr)) minmax(120px,.85fr); gap:10px; align-items:center; }
.manager-table-head { min-height:38px; padding:0 12px; color:var(--muted); background:#f2f6fb; font-size:10px; font-weight:760; }
.manager-row { width:100%; min-height:65px; padding:9px 12px; border:0; border-top:1px solid var(--line-soft); color:var(--ink); background:rgba(255,255,255,.46); text-align:left; }
.manager-row:hover, .manager-row.active { background:#f7faff; }
.manager-row.active { box-shadow:inset 3px 0 0 var(--blue); }
.manager-row:disabled { opacity:1; cursor:default; }
.manager-row:disabled:hover { background:rgba(255,255,255,.46); }
.manager-row > span { display:grid; gap:1px; }
.manager-row b { font-size:13px; font-variant-numeric:tabular-nums; }
.manager-row small { color:var(--subtle); font-size:9px; }
.manager-name { display:flex!important; align-items:center; gap:9px; }
.manager-name > i { width:33px; height:33px; display:grid; place-items:center; border-radius:10px; color:#fff; font-style:normal; font-size:11px; font-weight:800; }
.manager-name > span { display:grid; }
.manager-rate i { height:6px; overflow:hidden; border-radius:999px; background:#edf1f5; }
.manager-rate em { display:block; height:100%; border-radius:inherit; background:linear-gradient(90deg,var(--blue),var(--violet)); }
.orders-head-title { min-width:190px; flex:1 1 230px; }
.orders-head h2 { display:flex; align-items:center; gap:7px; }
.order-search { position:relative; min-width:240px; max-width:320px; display:flex; flex:0 1 320px; align-items:center; }
.order-search svg { position:absolute; left:13px; width:20px; height:20px; fill:none; stroke:var(--muted); stroke-width:1.8; stroke-linecap:round; pointer-events:none; }
.order-search input { width:100%; min-width:0; min-height:44px; padding:9px 8px 9px 42px; border:1px solid var(--border); border-radius:12px; color:var(--ink); background:var(--solid-card,#fff); font:inherit; font-size:12px; }
.order-search input::placeholder { color:var(--subtle); }
.order-search input:focus-visible { outline:3px solid rgba(36,87,214,.2); outline-offset:2px; border-color:rgba(36,87,214,.52); }
.status-refresh { display:flex; flex:0 0 auto; align-items:center; justify-content:flex-end; gap:10px; flex-wrap:wrap; margin-left:auto; }
.status-refresh > span { color:var(--muted); font-size:10px; }
.status-refresh > span.error { color:var(--danger); }
.btn.small { min-width:0; min-height:34px; padding:5px 9px; font-size:11px; }
.orders-table-wrap { position:relative; overflow-x:auto; border:1px solid var(--border); border-radius:14px; }
table { width:100%; min-width:1030px; border-collapse:collapse; }
.orders-table { table-layout:fixed; }
.orders-table.with-owner .order-number-column { width:18%; }
.orders-table.with-owner .owner-column { width:10.5%; }
.orders-table.with-owner .account-column { width:18%; }
.orders-table.with-owner .ticket-column { width:16%; }
.orders-table.with-owner .quantity-column { width:6%; }
.orders-table.with-owner .amount-column { width:8.5%; }
.orders-table.with-owner .placed-time-column { width:15%; }
.orders-table.with-owner .action-column { width:8%; }
.orders-table:not(.with-owner) .order-number-column { width:20%; }
.orders-table:not(.with-owner) .account-column { width:20%; }
.orders-table:not(.with-owner) .ticket-column { width:19%; }
.orders-table:not(.with-owner) .quantity-column { width:7%; }
.orders-table:not(.with-owner) .amount-column { width:10%; }
.orders-table:not(.with-owner) .placed-time-column { width:16%; }
.orders-table:not(.with-owner) .action-column { width:8%; }
th { height:42px; padding:0 11px; color:var(--muted); background:#f2f6fb; text-align:left; font-size:10px; font-weight:var(--font-medium); white-space:nowrap; }
td { height:67px; overflow:hidden; padding:9px 11px; border-top:1px solid var(--line-soft); background:rgba(255,255,255,.45); vertical-align:middle; }
tbody tr:hover td { background:#f8fbff; }
.order-main, .cell-stack { min-width:0; display:grid; gap:2px; }
.order-main > b { font:700 11px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace; white-space:nowrap; }
.cell-stack b { overflow:hidden; font-size:11px; font-weight:700; text-overflow:ellipsis; white-space:nowrap; }
.cell-stack small { max-width:230px; overflow:hidden; color:var(--subtle); font-size:10px; text-overflow:ellipsis; white-space:nowrap; }
.order-status { display:inline-flex; width:max-content; align-items:center; gap:5px; color:var(--muted); font-size:10px; font-weight:var(--font-medium); }
.order-status i { width:6px; height:6px; border-radius:50%; background:currentColor; }
.order-status.completed { color:var(--teal); }
.order-status.created { color:var(--blue); }
.order-status.pending { color:#a86108; }
.order-status.closed, .order-status.cancelled, .order-status.refunded, .order-status.error { color:var(--danger); }
.order-status.warning { color:var(--violet); }
.owner-chip { display:inline-flex; min-height:26px; align-items:center; padding:3px 8px; border:1px solid rgba(36,87,214,.16); border-radius:999px; color:var(--blue); background:var(--soft-blue); font-size:10px; font-weight:var(--font-medium); white-space:nowrap; }
.tabular { font-variant-numeric:tabular-nums; white-space:nowrap; }
.row-detail { min-width:58px; min-height:34px; display:inline-flex; align-items:center; gap:3px; padding:4px 7px; border:0; border-radius:9px; color:var(--blue); background:transparent; font-size:10px; font-weight:var(--font-medium); white-space:nowrap; }
.row-detail:hover { background:var(--soft-blue); }
.row-detail svg { width:14px; height:14px; flex:0 0 14px; fill:none; stroke:currentColor; stroke-width:1.9; }
.orders-footer { min-height:45px; display:flex; align-items:center; justify-content:space-between; gap:12px; padding:7px 2px 0; color:var(--subtle); font-size:10px; }
.pagination { display:flex; align-items:center; gap:7px; }
.pagination button { min-height:32px; padding:4px 8px; border:1px solid var(--border); border-radius:8px; color:var(--ink); background:#fff; font-size:10px; }
.pagination button:disabled { opacity:.45; cursor:not-allowed; }
.orders-empty { min-height:240px; display:grid; place-items:center; align-content:center; gap:7px; color:var(--muted); text-align:center; }
.orders-empty svg { width:38px; height:38px; color:var(--subtle); fill:none; stroke:currentColor; stroke-width:1.8; }
.orders-empty span { font-size:11px; }
.order-drawer { position:fixed; top:76px; right:12px; bottom:12px; z-index:70; width:min(470px,calc(100vw - 24px)); display:flex; flex-direction:column; overflow-y:auto; padding:18px; border:1px solid rgba(191,205,231,.86); border-radius:20px; background:rgba(249,251,253,.98); box-shadow:0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); overscroll-behavior:contain; }
.order-drawer.side-left { right:auto; left:12px; }
.order-detail-enter-active,.order-detail-leave-active { transition:transform .22s ease,opacity .18s ease; }
.order-detail-enter-from,.order-detail-leave-to { transform:translateX(28px); opacity:0; }
.order-drawer.side-left.order-detail-enter-from,.order-drawer.side-left.order-detail-leave-to { transform:translateX(-28px); }
.drawer-head { display:flex; align-items:flex-start; justify-content:space-between; gap:14px; padding-bottom:12px; border-bottom:1px solid var(--border); }
.drawer-head h2 { font-size:22px; }
.drawer-close { display:grid; flex:0 0 auto; place-items:center; width:44px; height:44px; padding:0; border:1px solid var(--border); border-radius:12px; color:var(--muted); background:#fff; cursor:pointer; transition:color .18s ease,border-color .18s ease,background .18s ease; }
.drawer-close:hover:not(:disabled) { border-color:rgba(36,87,214,.3); color:var(--blue); background:var(--soft-blue); }
.drawer-close:focus-visible { outline:3px solid rgba(36,87,214,.22); outline-offset:2px; }
.drawer-close:disabled { opacity:.45; cursor:wait; }
.drawer-close svg { width:19px; height:19px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.drawer-state { display:flex; align-items:center; gap:9px; margin:12px 0; padding:10px; border:1px solid var(--border); border-radius:12px; background:#fff; }
.drawer-state > span { width:30px; height:30px; display:grid; flex:0 0 auto; place-items:center; border-radius:50%; color:#fff; background:var(--subtle); }
.drawer-state > span svg { width:16px; height:16px; fill:none; stroke:currentColor; stroke-width:2; }
.drawer-state > div { display:grid; gap:2px; }
.drawer-state strong { font-size:13px; }
.drawer-state small { color:var(--muted); font-size:10px; }
.drawer-state.completed { border-color:rgba(15,159,154,.2); background:var(--soft-teal); }
.drawer-state.completed > span { background:var(--teal); }
.drawer-state.created { border-color:rgba(36,87,214,.2); background:var(--soft-blue); }
.drawer-state.created > span { background:var(--blue); }
.drawer-state.pending { border-color:rgba(185,109,8,.2); background:#fff4df; }
.drawer-state.pending > span { background:#b96d08; }
.drawer-state.closed, .drawer-state.cancelled, .drawer-state.refunded, .drawer-state.error { border-color:rgba(169,70,117,.2); background:rgba(169,70,117,.06); }
.drawer-state.closed > span, .drawer-state.cancelled > span, .drawer-state.refunded > span, .drawer-state.error > span { background:var(--danger); }
.drawer-section { padding:12px 0; border-top:1px solid var(--line-soft); }
.drawer-section:last-child { flex:1 0 auto; display:flex; flex-direction:column; }
.drawer-section h3 { margin:0 0 7px; font-size:13px; }
.drawer-section dl { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px 11px; margin:0; }
.drawer-section dl > div { display:grid; gap:1px; }
.drawer-section dt { color:var(--subtle); font-size:9px; }
.drawer-section dd { margin:0; overflow-wrap:anywhere; font-size:11px; font-weight:680; }
.order-timeline { flex:1; display:grid; align-content:space-between; gap:0; margin:0; padding:0; list-style:none; }
.order-timeline li { position:relative; min-height:40px; display:grid; grid-template-columns:120px 1fr; gap:15px; padding-bottom:5px; font-size:10px; }
.order-timeline li::before { content:""; position:absolute; top:7px; bottom:-2px; left:126px; width:1px; background:var(--border); }
.order-timeline li::after { content:""; position:absolute; top:5px; left:123px; width:7px; height:7px; border-radius:50%; background:var(--blue); box-shadow:0 0 0 3px var(--soft-blue); }
.order-timeline li:last-child::before { display:none; }
.order-timeline time { color:var(--muted); font-variant-numeric:tabular-nums; }
.order-timeline span { padding-left:9px; }

/* 审计页字号统一提升；仅改变文字，不调整既有卡片、图表和列表尺寸。 */
.audit-page { font-size:14px; }
.audit-page .eyebrow { font-size:12px; }
.analytics-head h2, .breakdown-head h2 { font-size:19px; }
.analytics-head p:last-child { font-size:12px; }
.peak-chip small, .time-filter > p, .chart-meta, .chart-meta small,
.chart-summary, .breakdown-note { font-size:11px; }
.peak-chip b, .time-modes button, .breakdown-tabs button,
.chart-meta strong, .chart-tooltip b, .chart-tooltip span { font-size:12px; }
.time-select-label { font-size:11px; }
.line-chart .axis-label, .line-chart .value-label { font-size:12px; }
.line-chart .x-label, .line-chart .break-label { font-size:11px; }
.line-chart .empty-chart-title { font-size:17px; }
.line-chart .empty-chart-copy { font-size:12px; }
.analytics-kpi small { font-size:12px; }
.analytics-kpi strong { font-size:26px; }
.analytics-kpi.success strong { font-size:42px; }
.analytics-kpi p { font-size:10px; }
.rank-index, .rank-main b, .breakdown-row > strong { font-size:11px; }
.breakdown-row > small { font-size:10px; }
.panel-head h2 { font-size:20px; }
.count-badge { font-size:14px; }
.campaign-status { font-size:12px; }
.campaign-hero h2 { font-size:26px; }
.hero-meta, .owner-filter, .btn.small { font-size:13px; }
.comparison span, .comparison small { font-size:12px; }
.comparison strong { font-size:16px; }
.lifecycle-stage > span, .lifecycle-stage small { font-size:13px; }
.lifecycle-stage strong { font-size:28px; }
.lifecycle-stage p { font-size:11px; line-height:1.35; }
.manager-table-head, .status-refresh > span, th { font-size:12px; }
.manager-row b { font-size:15px; }
.manager-row small, .manager-name > i { font-size:11px; }
.order-main > b { font-size:13px; }
.cell-stack b, .owner-chip, .row-detail, .orders-footer,
.pagination button, .order-status { font-size:12px; }
.cell-stack small { font-size:11px; }
.orders-empty span { font-size:13px; }
.drawer-head h2 { font-size:24px; }
.drawer-state strong, .drawer-section h3 { font-size:15px; }
.drawer-state small, .drawer-section dt, .order-timeline li { font-size:12px; }
.drawer-section dd { font-size:13px; }
@media (max-width:1200px) {
  .analytics-grid { grid-template-columns:1fr; }
  .analytics-side { grid-template-columns:minmax(300px,.8fr) minmax(430px,1.2fr); grid-template-rows:286px; }
  .breakdown-panel { height:286px; min-height:286px; max-height:286px; }
  .breakdown-list { height:178px; max-height:178px; }
  .manager-table-head, .manager-row { grid-template-columns:minmax(160px,1.25fr) repeat(4,minmax(62px,.55fr)) minmax(105px,.8fr); }
  .manager-table-head span:nth-child(4), .manager-row > span:nth-child(4) { display:none; }
}
@media (max-width:980px) {
  .audit-workspace { grid-template-columns:1fr; }
  .campaign-panel { position:static; }
  .campaign-list { display:flex; max-height:none; overflow-x:auto; padding-bottom:3px; scroll-snap-type:x mandatory; }
  .campaign-tree { min-width:250px; flex:0 0 250px; scroll-snap-align:start; }
  .campaign-hero { align-items:stretch; flex-direction:column; }
  .comparison { min-width:0; }
  .manager-table-head, .manager-row { grid-template-columns:minmax(150px,1.25fr) repeat(3,minmax(58px,.55fr)) minmax(100px,.8fr); }
  .manager-table-head span:nth-child(2), .manager-row > span:nth-child(2) { display:none; }
}
@media (max-width:760px) {
  .orders-head-title, .order-search, .status-refresh { width:100%; max-width:none; }
  .order-search { min-width:0; flex-basis:auto; }
  .status-refresh { margin-left:0; }
}
@media (max-width:720px) {
  .order-drawer,.order-drawer.side-left { top:auto; right:0; left:0; bottom:0; width:100%; max-height:88dvh; border-radius:20px 20px 0 0; }
  .order-detail-enter-from,.order-detail-leave-to,.order-drawer.side-left.order-detail-enter-from,.order-drawer.side-left.order-detail-leave-to { transform:translateY(28px); opacity:0; }
  .manager-head, .orders-head, .lifecycle-head { align-items:stretch; flex-direction:column; }
  .order-time-panel { min-height:650px; }
  .analytics-head { min-height:110px; flex-direction:column; }
  .peak-chip { width:100%; }
  .time-filter { height:164px; align-content:flex-start; flex-wrap:wrap; }
  .time-modes { width:100%; }
  .time-modes button { flex:1; }
  .time-filter > p { width:100%; margin-left:0; }
  .analytics-side { grid-template-columns:1fr; grid-template-rows:150px 360px; }
  .metric-mosaic { grid-template-rows:1fr 1fr; }
  .breakdown-panel { height:360px; min-height:360px; max-height:360px; }
  .breakdown-list { height:252px; max-height:252px; }
  .metric-icon { width:31px; height:31px; }
  .lifecycle-grid { grid-template-columns:1fr 1fr; }
  .lifecycle-stage:nth-child(2)::after { display:none; }
  .manager-table-head { display:none; }
  .manager-row { grid-template-columns:minmax(140px,1.4fr) repeat(2,minmax(54px,.5fr)) 90px; gap:7px; }
  .manager-row > span:nth-child(2), .manager-row > span:nth-child(4), .manager-row > span:nth-child(6) { display:none; }
    .status-refresh { align-items:stretch; justify-content:flex-start; flex-direction:column; }
    .status-refresh .btn { width:100%; }
    .order-search input { font-size:16px; }
  .orders-table-wrap { overflow:visible; border:0; }
  table { min-width:0; display:block; table-layout:auto; }
  .orders-table colgroup { display:none; }
  thead { display:none; }
  tbody { display:grid; gap:9px; }
  tbody tr { display:grid; grid-template-columns:1fr 1fr; overflow:hidden; border:1px solid var(--border); border-radius:14px; background:rgba(255,255,255,.5); }
  td { min-height:58px; height:auto; display:grid; align-content:center; gap:3px; padding:9px 11px; border-top:1px solid var(--line-soft); background:transparent; }
  td::before { content:attr(data-label); color:var(--subtle); font-size:11px; font-weight:700; }
  td:first-child { grid-column:1/-1; border-top:0; }
  td:last-child { align-content:center; justify-items:end; }
  .cell-stack small { max-width:150px; }
  .orders-footer { align-items:stretch; flex-direction:column; }
  .pagination { justify-content:space-between; }
  .drawer-section dl { grid-template-columns:1fr; }
  .order-timeline li { grid-template-columns:92px 1fr; }
  .order-timeline li::before { left:98px; }
  .order-timeline li::after { left:95px; }
}
@media (max-width:440px) {
  .order-time-panel { min-height:694px; padding-inline:13px; }
  .range-fields { width:100%; display:grid; grid-template-columns:1fr 18px 1fr; }
  .time-select-shell { min-width:0; width:100%; }
  .range-fields > i { width:18px; }
  .chart-meta { height:44px; flex-wrap:wrap; }
  .chart-meta small { width:100%; margin-left:0; }
  .chart-summary { height:44px; align-items:flex-start; flex-direction:column; }
  .metric-mosaic { grid-template-columns:1fr 1fr; grid-template-rows:82px 82px; }
  .analytics-side { grid-template-rows:172px 360px; }
  .analytics-kpi.success { grid-column:1/-1; grid-row:auto; flex-direction:row; align-items:center; justify-content:flex-start; }
  .analytics-kpi { grid-row:2; }
  .breakdown-head { height:100px; min-height:100px; align-items:flex-start; flex-direction:column; }
  .breakdown-tabs { width:100%; }
  .breakdown-tabs button { flex:1; }
  .breakdown-list { height:199px; max-height:199px; }
  .breakdown-row { grid-template-columns:22px minmax(0,1fr) 39px 17px; }
  .breakdown-row.readonly { grid-template-columns:22px minmax(0,1fr) 39px; }
  .breakdown-row > small { display:none; }
  .breakdown-list.picker { grid-template-columns:1fr; }
  .lifecycle-grid { grid-template-columns:1fr; }
  .lifecycle-stage::after { display:none; }
  .manager-row { grid-template-columns:minmax(130px,1.4fr) 55px 82px; }
  .manager-row > span:nth-child(3) { display:none; }
}
@media (prefers-reduced-motion:reduce) {
  .spinning { animation:none; }
  .order-detail-enter-active,.order-detail-leave-active { transition:none; }
}
.order-search input::placeholder { font-size: 12px; }
</style>

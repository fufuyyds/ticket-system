<template>
  <section class="revenue-page">
    <PageHeader title="收益看板" :sync-state="pageSyncState" :ready="revenueLoaded" :refreshing="loading" @refresh="refreshRevenue(true)">
      <span
        v-if="revenueLoaded"
        class="account-status"
        :class="{ connected: sessionConnected }"
        role="status"
        :title="accountConnectionTitle"
        :aria-label="`闲鱼账号状态：${accountConnectionText}`"
      >
        <i class="account-status-dot"></i>{{ accountConnectionText }}
      </span>
    </PageHeader>

    <p v-if="message" class="revenue-message" :class="{ error: messageType === 'error' }" role="status">
      {{ message }}
    </p>

    <div v-if="revenueLoaded && campaigns.length" class="revenue-workspace">
      <aside class="activity-ledger card" aria-label="活动收益账本">
        <div class="activity-ledger-head">
          <div><p class="eyebrow">Campaigns</p><h2>活动分类</h2></div>
          <span>{{ campaigns.length }}</span>
        </div>
        <div class="activity-ledger-list">
          <div v-for="(campaign, index) in campaigns" :key="campaign.key" class="ledger-tree">
            <div class="ledger-tree-row" :class="{ childActive: campaign.key === currentCampaign?.key && selectedSaleWindow !== 'all', expandable: campaign.revenue_batches.length > 0 }">
              <button
                class="ledger-campaign"
                type="button"
                :class="{ active: campaign.key === currentCampaign?.key && selectedSaleWindow === 'all' }"
                :aria-pressed="campaign.key === currentCampaign?.key && selectedSaleWindow === 'all'"
                @click="selectCampaign(campaign)"
              >
                <span class="campaign-directory-icon" :class="['violet', 'blue', 'teal', 'cyan'][index % 4]"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span>
                <span class="ledger-copy">
                  <strong :title="campaign.title">{{ campaign.title }}</strong>
                  <small>{{ campaignDateLabel(campaign) }}</small>
                </span>
                <span class="ledger-value">
                  <strong>{{ compactMoney(campaignRevenue(campaign).revenue_cents) }}</strong>
                  <small :title="`${campaignRevenue(campaign).successful_orders} 笔${successLabel}`">{{ campaignRevenue(campaign).successful_orders }} {{ cppRevenue ? '笔' : '单' }}</small>
                </span>
              </button>
              <button
                v-if="campaign.revenue_batches.length > 0"
                class="ledger-expand"
                type="button"
                :aria-expanded="isCampaignExpanded(campaign.key)"
                :aria-label="`${isCampaignExpanded(campaign.key) ? '收起' : '展开'} ${campaign.title} 的开抢时间`"
                @click="toggleCampaignExpanded(campaign.key)"
              >
                <svg :class="{ expanded: isCampaignExpanded(campaign.key) }" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
              </button>
            </div>
            <div v-show="isCampaignExpanded(campaign.key)" class="ledger-batches">
              <button
                v-for="batch in campaignBatches(campaign)"
                :key="batch.key"
                type="button"
                :class="{ active: campaign.key === currentCampaign?.key && selectedSaleWindow === String(batch.deadline) }"
                :aria-pressed="campaign.key === currentCampaign?.key && selectedSaleWindow === String(batch.deadline)"
                @click="selectCampaignBatch(campaign, batch)"
              >
                <span class="batch-dot" aria-hidden="true"></span>
                <span class="ledger-batch-copy"><strong>{{ formatTime(batch.deadline) }}</strong><small>开抢批次</small></span>
                <span class="ledger-batch-value"><strong>{{ compactMoney(campaignRevenue(batch).revenue_cents) }}</strong><small>{{ campaignRevenue(batch).successful_orders }} 笔</small></span>
              </button>
            </div>
          </div>
        </div>
      </aside>

      <main v-if="currentCampaign" class="revenue-main">
        <article class="current-campaign card">
          <div class="campaign-copy">
            <div class="campaign-meta">
              <span class="accounting-state" :class="campaignAccountingState(currentCampaignView)"><i></i>{{ campaignAccountingLabel(currentCampaignView) }}</span>
              <span>{{ campaignDateLabel(currentCampaignView) }}</span>
              <span v-if="currentCampaign.projectId">项目 #{{ currentCampaign.projectId }}</span>
            </div>
            <h2>{{ currentCampaign.title }}</h2>
          </div>
          <div class="campaign-total">
            <small>{{ selectedSaleWindow === 'all' ? '活动总收益' : '本批次收益' }}</small>
            <strong>{{ formatMoney(currentSummary.revenue_cents) }}</strong>
            <span>{{ currentSummary.successful_orders }} 笔{{ successLabel }}</span>
          </div>
          <div class="campaign-foot">
            <span><i class="check">✓</i>{{ currentSummary.verified_orders }} 笔金额已核对</span>
            <span
              v-if="currentSummary.stale_orders"
              class="pending-copy"
              :title="staleRevenueOrderDetails"
              :aria-label="staleRevenueOrderDetails"
            >
              {{ currentSummary.stale_orders }} 笔缓存金额待刷新<span v-if="staleRevenueOwnerBreakdown">（{{ staleRevenueOwnerBreakdown }}）</span>
            </span>
            <span
              v-if="currentSummary.unpriced_orders"
              class="missing-copy"
              :title="unpricedRevenueOrderDetails"
              :aria-label="unpricedRevenueOrderDetails"
            >
              {{ currentSummary.unpriced_orders }} 笔尚未取得金额<span v-if="unpricedRevenueOwnerBreakdown">（{{ unpricedRevenueOwnerBreakdown }}）</span>
            </span>
            <span>{{ managers.length }} 位参与代理</span>
            <span class="average-copy">{{ cppRevenue ? '平均每笔成功记录' : '平均每笔票务订单' }} {{ averageOrderRevenue }}</span>
          </div>
        </article>

        <section class="analytics-layout" aria-label="收益统计分析">
          <article class="card primary-chart-card">
            <div class="chart-head">
              <div>
                <p class="eyebrow">{{ auth.canViewTeam.value ? 'Revenue by agent' : 'Revenue by order' }}</p>
                <h2>{{ auth.canViewTeam.value ? `${currentScopeName}代理收益对比` : '我的订单收益分布' }}</h2>
                <p>{{ auth.canViewTeam.value ? `点击柱形查看代理在${currentScopeName}的逐笔订单` : '每根柱形代表一笔已关联的闲鱼订单' }}</p>
              </div>
              <div class="headline-metric">
                <small>{{ selectedSaleWindow === 'all' ? '活动总收益' : '本批次收益' }}</small>
                <strong>{{ compactMoney(currentSummary.revenue_cents) }}</strong>
              </div>
            </div>
            <div class="vertical-chart" :style="{ '--columns': Math.max(primaryChartItems.length, 1) }">
              <div class="chart-grid" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
              <button
                v-for="item in primaryChartItems"
                :key="item.id"
                type="button"
                class="column-item"
                :class="{ active: item.id === selectedOwnerId && auth.canViewTeam.value }"
                :aria-label="`${item.label}，收益 ${formatMoney(item.value)}`"
                :title="`${item.label} · ${formatMoney(item.value)}`"
                @click="selectChartItem(item)"
              >
                <span class="column-value" :style="{ '--value-length': compactMoney(item.value).length }">{{ compactMoney(item.value) }}</span>
                <span class="column-track"><i :style="{ height: barHeight(item.value, primaryChartMax), background: item.color }"></i></span>
                <strong>{{ item.label }}</strong>
                <small>{{ item.note }}</small>
              </button>
              <div v-if="!primaryChartItems.length" class="chart-empty">当前{{ selectedSaleWindow === 'all' ? '活动' : '批次' }}暂无可绘制的收益</div>
            </div>
            <footer class="chart-legend">
              <span><i :style="{ background: selectedManager?.color || managerPalette[0] }"></i>{{ auth.canViewTeam.value ? '柱形颜色对应代理' : '订单金额' }}</span>
            </footer>
          </article>

          <aside class="card manager-focus-panel">
            <div class="manager-focus-head">
              <span class="avatar" :style="avatarStyle(selectedManager)">{{ ownerInitial(selectedManager) }}</span>
              <div>
                <p class="eyebrow">Selected agent</p>
                <h2>{{ selectedManager?.name || '暂无代理' }}</h2>
                <p>{{ currentCampaign.title }} · 当前{{ selectedSaleWindow === 'all' ? '活动' : '开抢批次' }}数据</p>
              </div>
              <span v-if="selectedManager" class="manager-rank">收益排名 #{{ selectedManager.rank }}</span>
            </div>
            <div class="focus-metrics">
              <article>
                <small>{{ currentScopeName }}收益</small>
                <strong>{{ formatMoney(selectedManager?.revenue_cents) }}</strong>
                <p>贡献 {{ contributionText(selectedManager) }}</p>
              </article>
              <article>
                <small>{{ successLabel }}</small>
                <strong>{{ selectedManager?.successful_orders || 0 }}<em> 笔</em></strong>
                <p>{{ selectedManager?.rows.length || 0 }} 笔闲鱼订单</p>
              </article>
            </div>
            <div class="focus-chart-head">
              <div>
                <p class="eyebrow">Revenue by campaign</p>
                <h3>{{ selectedManager?.name || '代理' }} · 各活动收益</h3>
              </div>
              <span class="manager-pill"><i :style="{ background: selectedManager?.color || managerPalette[0] }"></i>{{ selectedManager?.name || '未选择' }}</span>
            </div>
            <div class="vertical-chart compact" :style="{ '--columns': Math.max(managerActivityItems.length, 1) }">
              <div class="chart-grid" aria-hidden="true"><i></i><i></i><i></i></div>
              <button
                v-for="item in managerActivityItems"
                :key="item.id"
                type="button"
                class="column-item"
                :class="{ active: item.id === currentCampaign.key }"
                :aria-label="`${item.fullTitle}，收益 ${formatMoney(item.value)}`"
                :title="`${item.fullTitle} · ${formatMoney(item.value)}`"
                @click="selectCampaign(item.campaign)"
              >
                <span class="column-value" :style="{ '--value-length': compactMoney(item.value).length }">{{ compactMoney(item.value) }}</span>
                <span class="column-track"><i :style="{ height: barHeight(item.value, managerActivityMax), background: item.color }"></i></span>
                <strong>{{ item.label }}</strong>
                <small>{{ item.note }}</small>
              </button>
            </div>
          </aside>
        </section>

        <article class="card reconciliation-card">
          <div class="section-head">
            <div>
              <p class="eyebrow">Agent ledger</p>
              <h2>{{ auth.canViewTeam.value ? '按代理查看订单收益' : '我的订单收益' }}</h2>
              <p>{{ currentCampaign.title }} · 点选代理后查看{{ currentScopeName }}的具体订单</p>
            </div>
            <span v-if="auth.canViewTeam.value" class="admin-count">当前 {{ managers.length }} 位代理</span>
          </div>

          <div class="manager-mosaic">
            <button
              v-for="manager in visibleManagers"
              :key="manager.id"
              type="button"
              class="manager-card"
              :class="{ active: manager.id === selectedOwnerId }"
              @click="selectedOwnerId = manager.id"
            >
              <span class="avatar" :style="avatarStyle(manager)">{{ ownerInitial(manager) }}</span>
              <span class="manager-copy">
                <small>收益排名 #{{ manager.rank }}</small>
                <strong>{{ manager.name }}</strong>
                <em>{{ manager.successful_orders }} 笔{{ successLabel }}</em>
                <em v-if="manager.abnormal_orders" class="manager-abnormal">{{ manager.abnormal_orders }} 笔异常</em>
              </span>
              <span class="manager-revenue">
                <strong>{{ formatMoney(manager.revenue_cents) }}</strong>
                <small>贡献 {{ contributionText(manager) }}</small>
              </span>
              <i class="manager-progress"><em :style="{ width: managerProgress(manager), background: manager.color }"></em></i>
            </button>
          </div>

          <section class="orders-section">
            <div class="orders-head">
              <div class="orders-owner">
                <span class="avatar small" :style="avatarStyle(selectedManager)">{{ ownerInitial(selectedManager) }}</span>
                <div>
                  <h3>{{ selectedManager?.name || '代理' }}的订单明细</h3>
                  <p>{{ selectedRows.length }} 笔闲鱼订单 · 合计 {{ formatMoney(selectedManager?.revenue_cents) }}<span v-if="pendingCheckCount"> · {{ pendingCheckCount }} 笔待核实</span></p>
                </div>
              </div>
              <div class="order-tools">
                <label class="order-search">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>
                  <input v-model.trim="query" type="search" autocomplete="off" aria-label="搜索订单号或商品">
                  <span v-if="!query" class="order-search-hint" aria-hidden="true">搜索订单号或商品</span>
                </label>
                <div class="order-price-filter">
                  <UiSelect v-model="priceState" :options="priceStateOptions" aria-label="筛选金额状态" :searchable="false" />
                </div>
                <label class="anomaly-filter"><input v-model="onlyAbnormal" type="checkbox">仅看异常订单 <b>{{ abnormalCount }}</b></label>
              </div>
            </div>

            <div v-if="filteredSelectedRows.length" class="order-list" role="table" aria-label="代理订单收益明细">
              <div class="order-list-head" role="row">
                <span>序号</span><span>商品 / 活动</span><span>闲鱼订单号</span><span>成功票务订单</span><span>核对时间</span><span>订单收益</span><span>订单状态</span>
              </div>
              <article v-for="(row, index) in filteredSelectedRows" :key="row.key" class="order-strip" role="row">
                <span class="order-seq" data-label="序号">{{ String(index + 1).padStart(2, '0') }}</span>
                <span class="strip-product" data-label="商品 / 活动">
                  <strong :title="row.price?.item_title || currentCampaign.title">{{ row.price?.item_title || currentCampaign.title }}</strong>
                  <small>{{ selectedManager?.name || '代理' }}负责 · {{ row.ticket_count }} 张票</small>
                </span>
                <div class="strip-id" data-label="闲鱼订单号">
                  <code v-if="row.xianyu_order_id" :title="row.xianyu_order_id">{{ row.xianyu_order_id }}</code><em v-else>未填写</em>
                  <button
                    v-if="row.xianyu_order_id"
                    type="button"
                    :class="{ copied: copiedOrderId === String(row.xianyu_order_id) }"
                    :aria-label="`复制闲鱼订单号 ${row.xianyu_order_id}`"
                    @click="copyOrder(row.xianyu_order_id)"
                  >{{ copiedOrderId === String(row.xianyu_order_id) ? '已复制' : '复制' }}</button>
                  <button v-if="row.xianyu_order_id && canReportRow()" type="button" class="order-id-edit-button" :aria-label="`修改闲鱼订单号 ${row.xianyu_order_id}`" title="修改订单号" :disabled="orderIdSaving" @click="startOrderIdEdit(row, $event.currentTarget)">
                    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m16 4 4 4M4 20l4-1L20 7a2.8 2.8 0 0 0-4-4L4 15Z"/></svg>
                  </button>
                  <button v-if="canReviewOrder() && orderCheck(row).fingerprint && (orderCheck(row).reviewed || orderCheck(row).status === 'pending')" type="button" class="order-id-edit-button anomaly-review-icon" :title="orderCheck(row).reviewed ? '撤销异常确认' : '标记无异常'" :aria-label="orderCheck(row).reviewed ? '撤销异常确认' : '标记无异常'" :disabled="reviewSaving" @click="saveOrderReview(row, !orderCheck(row).reviewed)">
                    <svg v-if="orderCheck(row).reviewed" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5 4 10l5 5M4 10h10a6 6 0 0 1 6 6v2"/></svg>
                    <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
                  </button>
                  <form v-if="orderIdTarget?.key === row.key" class="order-id-editor" @submit.prevent="saveOrderId" @keydown.esc.prevent.stop="closeOrderIdEdit">
                    <label :for="`order-id-${index}`">新的闲鱼订单号</label>
                    <input :id="`order-id-${index}`" :ref="setOrderIdInput" v-model="orderIdDraft" type="text" inputmode="numeric" autocomplete="off" maxlength="24" :disabled="orderIdSaving" :aria-invalid="Boolean(orderIdError)" :aria-describedby="`order-id-hint-${index}${orderIdError ? ` order-id-error-${index}` : ''}`" />
                    <small :id="`order-id-hint-${index}`">保存后更新当前活动、当前代理{{ selectedSaleWindow === 'all' ? '' : '、当前开抢批次' }}的关联记录，并重新核对金额。</small>
                    <p v-if="orderIdError" :id="`order-id-error-${index}`" role="alert">{{ orderIdError }}</p>
                    <span class="order-id-editor-actions"><button type="button" :disabled="orderIdSaving" @click="closeOrderIdEdit">取消</button><button type="submit" :disabled="orderIdSaving">{{ orderIdSaving ? '保存中…' : '保存' }}</button></span>
                  </form>
                </div>
                <span class="strip-ticket" data-label="成功票务订单">
                  <code v-for="orderId in row.bilibili_order_ids" :key="orderId">{{ orderId }}</code>
                  <small v-if="row.cpp_successes_without_order_id" class="hint">{{ row.cpp_successes_without_order_id }} 笔成功，缺票务单号</small>
                </span>
                <span class="strip-time" data-label="核对时间">{{ formatTime(row.price?.queried_at || row.latest_at) }}</span>
                <span class="strip-income" data-label="订单收益">
                  <span class="income-value" :class="{ 'long-amount': hasAmount(row) && formatMoney(row.price.amount_cents).length > 10 }">
                    <strong>{{ hasAmount(row) ? formatMoney(row.price.amount_cents) : '—' }}</strong>
                    <em v-if="row.price?.amount_source === 'manual'">实际</em>
                  </span>
                  <button
                    v-if="row.xianyu_order_id && (canReportRow(row) || row.price?.actual_report)"
                    type="button"
                    class="income-report-button"
                    :aria-label="`${row.price?.actual_report ? '查看或修改' : '上报'}订单 ${row.xianyu_order_id} 的实际金额`"
                    @pointerenter="preloadExistingEvidence(row)"
                    @focus="preloadExistingEvidence(row)"
                    @click="openActualRevenueReport(row, $event.currentTarget)"
                  >
                    {{ canReportRow(row) ? (row.price?.actual_report ? '凭证 / 修改' : '上报') : '查看凭证' }}
                  </button>
                </span>
                <div class="order-state-cell" data-label="订单状态">
                  <span class="order-status" :class="orderStatusFor(row)" :title="row.price?.error || ''" :aria-label="row.price?.error ? `${orderStatusLabel(row)}：${row.price.error}` : orderStatusLabel(row)"><i></i>{{ orderStatusLabel(row) }}</span>
                  <div v-if="orderCheck(row).status === 'abnormal'" class="order-anomaly">
                    <span class="anomaly-badge" :title="orderCheck(row).reasons.join(' · ')" :aria-label="`异常订单：${orderCheck(row).reasons.join(' · ')}`">异常订单</span>
                    <button v-if="canReviewOrder() && orderCheck(row).fingerprint" class="anomaly-action" type="button" :disabled="reviewSaving" @click="saveOrderReview(row, true)">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
                      标记无异常
                    </button>
                  </div>
                </div>
              </article>
            </div>
            <div v-else class="revenue-empty">
              <b>{{ selectedRows.length ? '没有符合筛选条件的订单' : `该代理在${currentScopeName}暂无成功订单` }}</b>
              <p>{{ selectedRows.length ? '请调整搜索词或订单筛选条件。' : '成功订单产生后会自动出现在这里。' }}</p>
            </div>
          </section>

          <footer class="reconciliation-foot">
            <span>收益来自当前权限范围内的真实成功订单，查询失败不会计入收益</span>
            <strong>当前代理合计 {{ formatMoney(selectedManager?.revenue_cents) }}</strong>
          </footer>
        </article>
      </main>
    </div>

    <ReportState
      v-else
      title="收益看板"
      :ready="revenueLoaded"
      :sync-state="pageSyncState"
      empty-title="暂无可统计的订单"
      empty-hint="有成功订单后，系统会按活动汇总收益。"
      @retry="refreshRevenue(true)"
    />

    <Transition name="actual-revenue">
      <form
        v-if="actualRevenueTarget"
        class="actual-revenue-drawer"
        role="complementary"
        :class="`side-${actualRevenueDrawerSide}`"
        ref="actualRevenueDrawer"
        aria-labelledby="actual-revenue-title"
        novalidate
        @submit.prevent="submitActualRevenueReport"
      >
        <header class="actual-revenue-head">
          <div>
            <p class="eyebrow">Manual revenue report</p>
            <h2 id="actual-revenue-title">{{ actualReportReadOnly ? '查看实际金额凭证' : '上报实际金额' }}</h2>
            <p>闲鱼订单 {{ actualRevenueTarget.xianyu_order_id }}</p>
          </div>
          <div class="actual-revenue-head-actions">
            <span v-if="actualRevenueTarget.price?.actual_report" class="reported-badge">已人工上报</span>
            <button ref="actualRevenueCloseButton" class="drawer-close" type="button" aria-label="关闭实际金额上报" :disabled="actualReportSaving" @click="closeActualRevenueReport"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
          </div>
        </header>

        <div class="actual-revenue-body">
          <div class="amount-compare">
          <article>
            <small>闲鱼订单金额</small>
            <strong>{{ platformAmountLabel(actualRevenueTarget) }}</strong>
          </article>
          <i aria-hidden="true">→</i>
          <article class="actual">
            <small>当前统计金额</small>
            <strong>{{ hasAmount(actualRevenueTarget) ? formatMoney(actualRevenueTarget.price.amount_cents) : '待上报' }}</strong>
          </article>
          </div>

        <label class="actual-field">
          <span>实际收益金额 <b>*</b></span>
          <span class="money-input">
            <i>¥</i>
            <input
              v-model.trim="actualAmountDraft"
              type="number"
              inputmode="decimal"
              min="0"
              max="10000000"
              step="0.01"
              placeholder="0.00"
              required
              :disabled="actualReportReadOnly"
              @blur="validateActualAmount"
            >
          </span>
          <small>收益汇总和柱状图将优先使用此金额，闲鱼原金额仍会保留。</small>
          <em v-if="actualAmountError" class="field-error" role="alert">{{ actualAmountError }}</em>
        </label>

        <div class="actual-field">
          <span>图片凭证 <small>选填</small></span>
          <div v-if="evidencePreview" class="evidence-preview-shell">
            <button
              type="button"
              class="evidence-preview-button"
              aria-label="放大查看图片凭证"
              @click="openEvidenceLightbox($event.currentTarget)"
            >
              <img :src="evidencePreview" :alt="evidenceName || '实际金额凭证预览'">
              <span>点击放大查看</span>
            </button>
            <label v-if="!actualReportReadOnly" class="evidence-replace-button">
              <input
                ref="evidenceInput"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                @change="selectEvidenceImage"
              >
              更换图片
            </label>
          </div>
          <label v-else class="evidence-uploader" :class="{ loading: evidenceLoading, readonly: actualReportReadOnly }">
            <input
              ref="evidenceInput"
              type="file"
              accept="image/jpeg,image/png,image/webp"
              :disabled="actualReportReadOnly"
              @change="selectEvidenceImage"
            >
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M5 14v5h14v-5"/></svg>
            <strong>{{ evidenceLoading ? '正在读取凭证' : (actualReportReadOnly ? '未上传图片凭证' : '选择图片凭证') }}</strong>
            <small>JPG、PNG 或 WebP，最大 5MB</small>
          </label>
          <div v-if="evidencePreview" class="evidence-meta">
            <span>{{ evidenceName || '已上传图片凭证' }}</span>
            <button v-if="!actualReportReadOnly" type="button" @click="clearEvidenceImage">清除图片</button>
          </div>
          <em v-if="evidenceError" class="field-error" role="alert">{{ evidenceError }}</em>
        </div>

        <label class="actual-field">
          <span>差异说明 <small>选填</small></span>
          <textarea v-model.trim="actualNoteDraft" maxlength="200" rows="3" placeholder="例如：部分退款、平台服务费或双方协商调整" :disabled="actualReportReadOnly"></textarea>
          <small class="note-count">{{ actualNoteDraft.length }}/200</small>
        </label>

        <aside v-if="actualRevenueTarget.price?.actual_report" class="report-history-note">
          <strong>当前记录</strong>
          <span>{{ actualRevenueTarget.price.actual_report.reporter_name }} · {{ formatTime(actualRevenueTarget.price.actual_report.reported_at) }}</span>
        </aside>

          <p v-if="actualReportError" class="actual-report-error" role="alert">{{ actualReportError }}</p>
        </div>
        <footer class="actual-revenue-actions">
          <button
            v-if="actualRevenueTarget.price?.actual_report && !actualReportReadOnly"
            class="btn danger remove-report-button"
            type="button"
            :disabled="actualReportSaving"
            @click="removeActualRevenueReport"
          >{{ actualReportSaving ? '正在处理...' : '移除上报' }}</button>
          <button class="btn" type="button" :disabled="actualReportSaving" @click="closeActualRevenueReport">{{ actualReportReadOnly ? '关闭' : '取消' }}</button>
          <button v-if="!actualReportReadOnly" class="btn primary" type="submit" :disabled="actualReportSaving || evidenceLoading">
            {{ actualReportSaving ? '正在提交...' : (actualRevenueTarget.price?.actual_report ? '保存新记录' : '确认上报') }}
          </button>
        </footer>
      </form>
    </Transition>

    <Transition name="evidence-drawer">
      <aside v-if="evidenceLightboxOpen && evidencePreview" class="evidence-drawer" role="complementary" :class="`side-${evidenceDrawerSide}`" ref="evidenceDrawer" aria-labelledby="evidence-drawer-title">
        <header class="evidence-drawer-head">
          <div><p class="eyebrow">Evidence preview</p><h2 id="evidence-drawer-title">图片凭证</h2><span>{{ evidenceName || '实际金额凭证' }}</span></div>
          <button ref="evidenceLightbox" type="button" class="drawer-close" aria-label="关闭图片预览" @click="closeEvidenceLightbox"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="evidence-drawer-body"><img :src="evidencePreview" :alt="evidenceName || '实际金额凭证大图'"></div>
      </aside>
    </Transition>
  </section>
</template>

<script setup>
import PageHeader from './PageHeader.vue'
import ReportState from './ReportState.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, onActivated, onDeactivated, ref, watch } from 'vue'
import { api } from '../api'
import { useAdminAuth } from '../auth'
import { confirmAction } from '../uiDialog.js'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'
import { createEvidencePreviewCache } from '../evidencePreviewCache.js'
import { useSchedulerStore } from '../stores/scheduler'
import { mergeRevenuePrices, revenueOrderIdsToQuery } from '../revenueRefresh.js'
import { xianyuSessionLabel, xianyuSessionState } from '../xianyuSession.js'
import UiSelect from './UiSelect.vue'
import {
  attachRevenueCampaignPrices,
  buildRevenueCampaigns,
  revenueOrderStatus,
  revenuePriceState,
  revenueSummary,
} from '../revenueOrders.js'

const props = defineProps({
  dataOverride: { type: Object, default: null },
  dataReady: { type: Boolean, default: true },
  refreshOverride: { type: Function, default: null },
  cppRevenue: { type: Boolean, default: false },
})

const auth = useAdminAuth()
const store = useSchedulerStore()
const revenueSyncPart = props.cppRevenue ? 'cppRevenue' : 'revenue'
const pageSyncState = computed(() => store.pageSyncState(props.cppRevenue ? ['cpp', revenueSyncPart] : [revenueSyncPart]))
const successLabel = props.cppRevenue ? '成功记录' : '成功票务订单'
const cppPrices = ref([])
const cppSession = ref({ connected: false, account_name: '', verified_at: 0 })
const cppPricesLoaded = ref(false)
const loading = ref(false)
const refreshing = ref(false)
const message = ref('')
const messageType = ref('info')
const selectedCampaignKey = ref('')
const selectedSaleWindow = ref('all')
const expandedCampaignKey = ref('')
const selectedOwnerId = ref('')
const query = ref('')
const priceState = ref('all')
const onlyAbnormal = ref(false)
const orderChecks = ref(new Map())
const reviewSaving = ref(false)
let checkRequestSequence = 0
const priceStateOptions = [
  { value: 'all', label: '全部核对状态' },
  { value: 'priced', label: '已核对' },
  { value: 'stale', label: '缓存待刷新' },
  { value: 'error', label: '查询失败' },
  { value: 'pending', label: '待核对' },
  { value: 'missing', label: '缺少订单号' },
]
const copiedOrderId = ref('')
const orderIdTarget = ref(null)
const orderIdDraft = ref('')
const orderIdError = ref('')
const orderIdSaving = ref(false)
let orderIdInput = null
let orderIdReturnFocus = null
const actualRevenueTarget = ref(null)
const actualRevenueDrawer = ref(null)
const actualRevenueCloseButton = ref(null)
const actualRevenueDrawerSide = ref('right')
let actualRevenueReturnFocus = null
const actualAmountDraft = ref('')
const actualNoteDraft = ref('')
const actualAmountError = ref('')
const actualReportError = ref('')
const actualReportSaving = ref(false)
const evidenceInput = ref(null)
const evidencePreview = ref('')
const evidenceDataUrl = ref('')
const evidenceName = ref('')
const evidenceError = ref('')
const evidenceLoading = ref(false)
const evidenceReportId = ref(0)
const evidenceLightboxOpen = ref(false)
const evidenceDrawer = ref(null)
const evidenceLightbox = ref(null)
const evidenceDrawerSide = ref('right')
let evidenceDrawerReturnFocus = null
const evidenceCache = createEvidencePreviewCache()
const actualReportReadOnly = computed(() => Boolean(actualRevenueTarget.value && !canReportRow()))

const managerPalette = ['#3561db', '#12a39a', '#7a61dd', '#db922c', '#db5d73', '#5589c7', '#8b6c4a', '#4f9b64']

const sourceAuditResults = computed(() => props.dataOverride?.auditResults ?? store.revenueRows)
const sourceAuditApplications = computed(() => props.dataOverride?.auditApplications ?? [])
const baseCampaigns = computed(() => buildRevenueCampaigns(sourceAuditResults.value, sourceAuditApplications.value))
// 活动聚合同时包含订单行；复用这份结果，避免首屏对同一审计快照重复合并和分组。
const baseRows = computed(() => baseCampaigns.value.flatMap(campaign => campaign.revenue_rows || []))
const prices = computed(() => props.cppRevenue ? cppPrices.value : store.revenuePrices)
const session = computed(() => props.cppRevenue ? cppSession.value : store.revenueSession)
const sessionConnected = computed(() => xianyuSessionState(session.value) === 'valid')
const revenueLoaded = computed(() => props.cppRevenue ? props.dataReady && cppPricesLoaded.value : store.revenueLoaded)
const campaigns = computed(() => attachRevenueCampaignPrices(baseCampaigns.value, prices.value))
const currentCampaign = computed(() => campaigns.value.find(item => item.key === selectedCampaignKey.value) || campaigns.value[0] || null)
const currentBatch = computed(() => {
  if (selectedSaleWindow.value === 'all') return null
  return currentCampaign.value?.revenue_batches?.find(batch => String(batch.deadline) === selectedSaleWindow.value) || null
})
const currentCampaignView = computed(() => {
  if (!currentCampaign.value) return null
  if (!currentBatch.value) return currentCampaign.value
  return {
    ...currentCampaign.value,
    deadline: currentBatch.value.deadline,
    saleWindows: [currentBatch.value.deadline],
    saleWindowCount: 1,
    revenue_rows: currentBatch.value.revenue_rows,
    revenue_owner_rows: currentBatch.value.revenue_owner_rows,
  }
})
const currentRows = computed(() => currentCampaignView.value?.revenue_rows || [])
const currentScopeName = computed(() => selectedSaleWindow.value === 'all' ? '本活动' : '本批次')
const currentSummary = computed(() => revenueSummary(currentRows.value))
const staleRevenueRows = computed(() => currentRows.value.filter(row => revenuePriceState(row) === 'stale'))
const unpricedRevenueRows = computed(() => currentRows.value.filter(row => !['priced', 'stale'].includes(revenuePriceState(row))))

function ownerDisplayName(owner) {
  const ownerId = String(owner?.id ?? '')
  const currentUser = auth.state.user
  if (ownerId && ownerId === String(currentUser?.id ?? '')) {
    const currentUsername = String(currentUser?.username ?? '').trim()
    if (currentUsername) return currentUsername
  }
  const directoryUser = store.adminUsers.find(user => String(user.id) === ownerId)
  return String(directoryUser?.username || owner?.name || (ownerId ? `代理 #${ownerId}` : '代理')).trim()
}

function revenueOwnerBreakdown(rows) {
  const counts = new Map()
  for (const row of rows) {
    const owner = row.owners?.[0]
    const name = owner ? ownerDisplayName(owner) : '未归属代理'
    counts.set(name, (counts.get(name) || 0) + 1)
  }
  return [...counts.entries()].map(([name, count]) => `${name} ${count} 笔`).join('、')
}

function revenueOrderDetails(label, rows) {
  const orders = rows.map(row => {
    const owner = row.owners?.[0]
    return `${owner ? ownerDisplayName(owner) : '未归属代理'}：闲鱼订单 ${row.xianyu_order_id || '缺少订单号'}`
  })
  return [label, ...orders].join('\n')
}

const staleRevenueOwnerBreakdown = computed(() => revenueOwnerBreakdown(staleRevenueRows.value))
const unpricedRevenueOwnerBreakdown = computed(() => revenueOwnerBreakdown(unpricedRevenueRows.value))
const staleRevenueOrderDetails = computed(() => revenueOrderDetails('缓存金额待刷新明细', staleRevenueRows.value))
const unpricedRevenueOrderDetails = computed(() => revenueOrderDetails('尚未取得金额明细', unpricedRevenueRows.value))

const managers = computed(() => {
  const groups = new Map()
  for (const row of currentCampaignView.value?.revenue_owner_rows || []) {
    for (const owner of row.owners || []) {
      const id = String(owner.id)
      if (!groups.has(id)) groups.set(id, { id, name: ownerDisplayName(owner), rows: [] })
      groups.get(id).rows.push(row)
    }
  }
  return [...groups.values()].map((manager, index) => {
    const summary = revenueSummary(manager.rows)
    return {
      ...manager,
      ...summary,
      abnormal_orders: manager.rows.filter(row => orderChecks.value.get(checkKey(currentCampaign.value?.key, manager.id, row.key))?.status === 'abnormal').length,
      color: managerPalette[index % managerPalette.length],
    }
  }).sort((left, right) => right.revenue_cents - left.revenue_cents || right.successful_orders - left.successful_orders || left.name.localeCompare(right.name, 'zh-CN'))
    .map((manager, index) => ({ ...manager, color: managerPalette[index % managerPalette.length], rank: index + 1 }))
})

const visibleManagers = computed(() => auth.canViewTeam.value ? managers.value : managers.value.slice(0, 1))
const selectedManager = computed(() => managers.value.find(item => item.id === selectedOwnerId.value) || visibleManagers.value[0] || null)
const selectedRows = computed(() => selectedManager.value?.rows || [])
function checkKey(campaignKey, ownerId, rowKey) {
  return JSON.stringify([campaignKey, String(ownerId), rowKey])
}

function orderCheck(row) {
  const key = checkKey(currentCampaign.value?.key, selectedManager.value?.id, row.key)
  return orderChecks.value.get(key) || { status: 'pending', reasons: [] }
}

const abnormalCount = computed(() => selectedRows.value.filter(row => orderCheck(row).status === 'abnormal').length)
const pendingCheckCount = computed(() => selectedRows.value.filter(row => orderCheck(row).status === 'pending').length)
const filteredSelectedRows = computed(() => {
  const keyword = query.value.toLowerCase()
  return selectedRows.value.filter(row => {
    if (onlyAbnormal.value && orderCheck(row).status !== 'abnormal') return false
    if (priceState.value !== 'all' && revenuePriceState(row) !== priceState.value) return false
    if (!keyword) return true
    return [
      row.xianyu_order_id,
      ...row.bilibili_order_ids,
      row.price?.item_title,
      currentCampaign.value?.title,
    ].join(' ').toLowerCase().includes(keyword)
  })
})

const primaryChartItems = computed(() => {
  if (auth.canViewTeam.value) {
    return managers.value.map(manager => ({
      id: manager.id,
      label: manager.name,
      value: manager.revenue_cents,
      color: manager.color,
      note: contributionText(manager),
      manager: true,
    }))
  }
  return selectedRows.value.map((row, index) => ({
    id: row.key,
    label: `订单 ${index + 1}`,
    value: hasAmount(row) ? Number(row.price.amount_cents) : 0,
    color: selectedManager.value?.color || managerPalette[0],
    note: formatShortDate(row.latest_at),
    manager: false,
  }))
})
const primaryChartMax = computed(() => Math.max(...primaryChartItems.value.map(item => item.value), 0))

const managerActivityItems = computed(() => {
  if (!selectedManager.value) return []
  return campaigns.value.map(campaign => {
    const rows = campaign.revenue_owner_rows.filter(row => row.owners.some(owner => String(owner.id) === selectedManager.value.id))
    return {
      id: campaign.key,
      campaign,
      label: shortCampaignTitle(campaign.title),
      fullTitle: campaign.title,
      value: revenueSummary(rows).revenue_cents,
      color: selectedManager.value.color,
      note: formatShortDate(campaign.deadline || campaign.latestTs),
    }
  })
})
const managerActivityMax = computed(() => Math.max(...managerActivityItems.value.map(item => item.value), 0))
const averageOrderRevenue = computed(() => currentSummary.value.successful_orders
  ? formatMoney(Math.round(currentSummary.value.revenue_cents / currentSummary.value.successful_orders))
  : '—')
const accountConnectionText = computed(() => {
  if (sessionConnected.value) return `${session.value.account_name || '账号'} 已连接`
  return xianyuSessionLabel(session.value)
})
const accountConnectionTitle = computed(() => {
  if (sessionConnected.value) return `闲鱼账号 ${session.value.account_name || '账号'} 已连接`
  return session.value.verification_error || `闲鱼账号${xianyuSessionLabel(session.value)}`
})

watch(campaigns, value => {
  if (!value.some(item => item.key === selectedCampaignKey.value)) {
    selectedCampaignKey.value = value[0]?.key || ''
    selectedSaleWindow.value = 'all'
    expandedCampaignKey.value = ''
    return
  }
  if (
    selectedSaleWindow.value !== 'all'
    && !currentCampaign.value?.revenue_batches?.some(batch => String(batch.deadline) === selectedSaleWindow.value)
  ) selectedSaleWindow.value = 'all'
}, { immediate: true })

watch(visibleManagers, value => {
  if (!value.some(item => item.id === selectedOwnerId.value)) selectedOwnerId.value = value[0]?.id || ''
}, { immediate: true })

function campaignRevenue(campaign) {
  return revenueSummary(campaign?.revenue_rows || [])
}

function isCampaignExpanded(key) {
  return expandedCampaignKey.value === key
}

function toggleCampaignExpanded(key) {
  expandedCampaignKey.value = isCampaignExpanded(key) ? '' : key
}

function campaignBatches(campaign) {
  return [...(campaign?.revenue_batches || [])].sort((left, right) => right.deadline - left.deadline)
}

function selectCampaign(campaign) {
  selectedCampaignKey.value = campaign.key
  selectedSaleWindow.value = 'all'
  expandedCampaignKey.value = campaign.revenue_batches.length > 0 ? campaign.key : ''
  query.value = ''
  priceState.value = 'all'
}

function selectCampaignBatch(campaign, batch) {
  selectedCampaignKey.value = campaign.key
  selectedSaleWindow.value = String(batch.deadline)
  expandedCampaignKey.value = campaign.key
  query.value = ''
  priceState.value = 'all'
}

function selectChartItem(item) {
  if (auth.canViewTeam.value && item.manager) selectedOwnerId.value = item.id
}

function contributionText(manager) {
  if (!manager || !currentSummary.value.revenue_cents) return '0%'
  return `${Math.round(manager.revenue_cents / currentSummary.value.revenue_cents * 100)}%`
}

function managerProgress(manager) {
  const max = Math.max(...managers.value.map(item => item.revenue_cents), 0)
  return max ? `${manager.revenue_cents / max * 100}%` : '0%'
}

function barHeight(value, max) {
  if (!max || !value) return '4px'
  return `${Math.max(8, Number(value) / Number(max) * 100)}%`
}

function ownerInitial(manager) {
  return String(manager?.name || '管').slice(0, 1)
}

function avatarStyle(manager) {
  const color = manager?.color || managerPalette[0]
  return { color, background: `${color}18` }
}

function compactMoney(cents) {
  const amount = Number(cents || 0) / 100
  if (amount >= 10000) return `¥${(amount / 10000).toFixed(amount >= 100000 ? 1 : 2)}万`
  return `¥${amount.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`
}

function formatMoney(cents) {
  return new Intl.NumberFormat('zh-CN', {
    style: 'currency', currency: 'CNY', minimumFractionDigits: 2,
  }).format(Number(cents || 0) / 100)
}

function dateParts(timestamp, options) {
  if (!timestamp) return '时间待核对'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', hour12: false, ...options,
  }).format(new Date(Number(timestamp) * 1000))
}

function formatTime(timestamp) {
  return dateParts(timestamp, { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}

function formatShortDate(timestamp) {
  return dateParts(timestamp, { month: '2-digit', day: '2-digit' })
}

function campaignDateLabel(campaign) {
  if (campaign.saleWindowCount > 1) return `${formatShortDate(campaign.saleWindows[0])} · ${campaign.saleWindowCount} 次开抢`
  return formatTime(campaign.deadline || campaign.latestTs)
}

function shortCampaignTitle(title) {
  const value = String(title || '活动')
  return value.length > 6 ? `${value.slice(0, 6)}…` : value
}

function campaignAccountingState(campaign) {
  if (!sessionConnected.value) return 'waiting'
  return campaignRevenue(campaign).pending_orders ? 'checking' : 'complete'
}

function campaignAccountingLabel(campaign) {
  return { waiting: '待连接', checking: '核算中', complete: '核算完成' }[campaignAccountingState(campaign)]
}

function hasAmount(row) {
  return Number.isFinite(Number(row?.price?.amount_cents))
}

function orderStatusFor(row) {
  return revenueOrderStatus(row).key
}

function orderStatusLabel(row) {
  return revenueOrderStatus(row).label
}

function platformAmountLabel(row) {
  const platformCents = row?.price?.xianyu_amount_cents
  if (platformCents !== null && platformCents !== undefined && Number.isFinite(Number(platformCents))) {
    return formatMoney(platformCents)
  }
  if (row?.price?.amount_source !== 'manual' && hasAmount(row)) return formatMoney(row.price.amount_cents)
  return row?.price?.error ? '查询失败' : '尚未核对'
}

function resetEvidenceDraft() {
  evidenceLightboxOpen.value = false
  evidenceDrawerReturnFocus = null
  evidencePreview.value = ''
  evidenceDataUrl.value = ''
  evidenceName.value = ''
  evidenceError.value = ''
  evidenceLoading.value = false
  evidenceReportId.value = 0
  if (evidenceInput.value) evidenceInput.value.value = ''
}

function openEvidenceLightbox(trigger) {
  if (!evidencePreview.value) return
  evidenceDrawerReturnFocus = trigger || null
  evidenceDrawerSide.value = drawerSideFromTrigger(evidenceDrawerReturnFocus)
  evidenceLightboxOpen.value = true
  nextTick(() => evidenceLightbox.value?.focus())
}

function closeEvidenceLightbox() {
  const returnFocus = evidenceDrawerReturnFocus
  evidenceLightboxOpen.value = false
  evidenceDrawerReturnFocus = null
  nextTick(() => returnFocus?.focus())
}

async function loadExistingEvidence(report) {
  if (!report?.id || report.evidence_available === false) return
  const reportId = Number(report.id)
  evidenceLoading.value = true
  evidenceReportId.value = reportId
  evidenceName.value = report.evidence_name || '实际金额凭证'
  try {
    const previewUrl = await evidenceCache.load(
      reportId,
      () => api.xianyuActualRevenueEvidenceBlob(reportId),
    )
    if (evidenceReportId.value !== reportId) return
    evidencePreview.value = previewUrl
  } catch (error) {
    if (evidenceReportId.value !== reportId) return
    evidenceError.value = `凭证预览读取失败：${error.message || String(error)}`
  } finally {
    if (evidenceReportId.value === reportId) evidenceLoading.value = false
  }
}

function preloadExistingEvidence(row) {
  if (row?.price?.actual_report?.evidence_available === false) return
  const reportId = Number(row?.price?.actual_report?.id || 0)
  if (!reportId || evidenceCache.peek(reportId)) return
  void evidenceCache.load(
    reportId,
    () => api.xianyuActualRevenueEvidenceBlob(reportId),
  ).catch(() => {
    // 预取失败不打扰当前操作；真正打开时仍会再次读取并展示错误。
  })
}

function canReportRow() {
  if (props.cppRevenue) return false
  return auth.isSuperAdmin.value
    || String(selectedManager.value?.id || '') === String(auth.state.user?.id || '')
}

function canReviewOrder() {
  return auth.isSuperAdmin.value || String(selectedManager.value?.id || '') === String(auth.state.user?.id || '')
}

async function refreshOrderChecks() {
  const sequence = ++checkRequestSequence
  try {
    const result = await api.xianyuRevenueChecks(props.cppRevenue ? 'cpp' : 'bilibili')
    if (sequence !== checkRequestSequence) return
    orderChecks.value = new Map((result.checks || []).map(check => [
      checkKey(check.campaign_key, check.owner_admin_id, check.row_key), check,
    ]))
  } catch (error) {
    if (sequence !== checkRequestSequence) return
    message.value = `异常订单核对失败：${error.message || error}`
    messageType.value = 'error'
  }
}

async function saveOrderReview(row, normal) {
  if (reviewSaving.value || !canReviewOrder()) return
  const check = orderCheck(row)
  if (!check.fingerprint) return
  reviewSaving.value = true
  try {
    const result = await api.xianyuRevenueReview({
      business: props.cppRevenue ? 'cpp' : 'bilibili',
      campaign_key: check.campaign_key, owner_admin_id: check.owner_admin_id,
      row_key: check.row_key, fingerprint: check.fingerprint, normal,
    })
    if (result.check) {
      checkRequestSequence++
      orderChecks.value.set(checkKey(check.campaign_key, check.owner_admin_id, check.row_key), result.check)
    }
    await refreshOrderChecks()
  } catch (error) {
    message.value = error.message || '复核记录保存失败'
    messageType.value = 'error'
  } finally {
    reviewSaving.value = false
  }
}

function openActualRevenueReport(row, trigger) {
  const report = row?.price?.actual_report
  actualRevenueReturnFocus = trigger || null
  actualRevenueDrawerSide.value = drawerSideFromTrigger(actualRevenueReturnFocus)
  actualRevenueTarget.value = row
  actualAmountDraft.value = hasAmount(row)
    ? (Number(row.price.amount_cents) / 100).toFixed(2)
    : ''
  actualNoteDraft.value = report?.note || ''
  actualAmountError.value = ''
  actualReportError.value = ''
  resetEvidenceDraft()
  if (report) loadExistingEvidence(report)
  nextTick(() => actualRevenueCloseButton.value?.focus())
}

function closeActualRevenueReport() {
  if (actualReportSaving.value) return
  const returnFocus = actualRevenueReturnFocus
  actualRevenueTarget.value = null
  actualRevenueReturnFocus = null
  actualAmountDraft.value = ''
  actualNoteDraft.value = ''
  actualAmountError.value = ''
  actualReportError.value = ''
  resetEvidenceDraft()
  nextTick(() => returnFocus?.focus())
}

function onRevenueKeydown(event) {
  if (event.key !== 'Escape') return
  if (evidenceLightboxOpen.value) closeEvidenceLightbox()
  else if (actualRevenueTarget.value) closeActualRevenueReport()
}

function onRevenuePointerdown(event) {
  if (evidenceLightboxOpen.value && pointerIsOutsideDrawer(event, evidenceDrawer.value, evidenceDrawerReturnFocus)) {
    closeEvidenceLightbox()
    return
  }
  if (actualRevenueTarget.value && pointerIsOutsideDrawer(event, actualRevenueDrawer.value, actualRevenueReturnFocus)) {
    closeActualRevenueReport()
  }
}

function validateActualAmount() {
  const raw = String(actualAmountDraft.value ?? '').trim()
  const amount = Number(raw)
  if (!raw) actualAmountError.value = '请输入实际收益金额。'
  else if (!Number.isFinite(amount) || amount < 0) actualAmountError.value = '请输入不小于 0 的有效金额。'
  else if (amount > 10_000_000) actualAmountError.value = '实际金额不能超过 ¥10,000,000。'
  else if (!/^\d+(?:\.\d{1,2})?$/.test(raw)) actualAmountError.value = '金额最多保留两位小数。'
  else actualAmountError.value = ''
  return !actualAmountError.value
}

function readEvidenceFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(new Error('图片读取失败'))
    reader.readAsDataURL(file)
  })
}

async function selectEvidenceImage(event) {
  const file = event.target.files?.[0]
  if (!file) return
  evidenceError.value = ''
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
    evidenceError.value = '仅支持 JPG、PNG 或 WebP 图片。'
    event.target.value = ''
    return
  }
  if (file.size > 5 * 1024 * 1024) {
    evidenceError.value = '图片凭证不能超过 5MB。'
    event.target.value = ''
    return
  }
  evidenceLoading.value = true
  try {
    evidenceDataUrl.value = await readEvidenceFile(file)
    evidencePreview.value = evidenceDataUrl.value
    evidenceName.value = file.name || '实际金额凭证'
    evidenceReportId.value = 0
  } catch (error) {
    evidenceError.value = error.message || String(error)
  } finally {
    evidenceLoading.value = false
  }
}

function clearEvidenceImage() {
  resetEvidenceDraft()
}

async function submitActualRevenueReport() {
  if (actualReportReadOnly.value || evidenceLoading.value) return
  if (!actualRevenueTarget.value || !validateActualAmount()) return
  evidenceError.value = ''
  actualReportError.value = ''
  actualReportSaving.value = true
  try {
    const orderId = actualRevenueTarget.value.xianyu_order_id
    const result = await api.xianyuActualRevenueReport(orderId, {
      amount_yuan: actualAmountDraft.value,
      evidence_data_url: evidenceDataUrl.value || undefined,
      evidence_report_id: evidenceDataUrl.value ? undefined : evidenceReportId.value,
      evidence_name: evidenceName.value,
      note: actualNoteDraft.value,
    })
    replaceRevenuePrice(orderId, result.order)
    message.value = `订单 ${orderId} 的实际金额已上报并纳入收益统计。`
    messageType.value = 'info'
    actualReportSaving.value = false
    closeActualRevenueReport()
  } catch (error) {
    actualReportError.value = error.message || String(error)
    actualReportSaving.value = false
  }
}

function replaceRevenuePrice(orderId, order) {
  let found = false
  store.revenuePrices = store.revenuePrices.map(item => {
    if (String(item.order_id) !== String(orderId)) return item
    found = true
    return order
  })
  if (!found) store.revenuePrices = [...store.revenuePrices, order]
  store.revenueLoaded = true
  store.revenueUpdatedAt = Date.now()
  store.persistBusinessSnapshot()
}

async function removeActualRevenueReport() {
  const orderId = actualRevenueTarget.value?.xianyu_order_id
  if (!orderId || actualReportReadOnly.value || !actualRevenueTarget.value?.price?.actual_report) return
  if (!await confirmAction(`确认移除订单 ${orderId} 的人工上报吗？移除后将恢复使用闲鱼订单金额。`, { title: '移除人工上报', confirmText: '确认移除' })) return
  actualReportError.value = ''
  actualReportSaving.value = true
  try {
    const result = await api.xianyuActualRevenueRemove(orderId)
    replaceRevenuePrice(orderId, result.order)
    message.value = `订单 ${orderId} 的人工上报已移除，收益已恢复使用闲鱼金额。`
    messageType.value = 'info'
    actualReportSaving.value = false
    closeActualRevenueReport()
  } catch (error) {
    actualReportError.value = error.message || String(error)
    actualReportSaving.value = false
  }
}

function setOrderIdInput(element) { orderIdInput = element }

function startOrderIdEdit(row, trigger) {
  if (!canReportRow() || orderIdSaving.value) return
  orderIdReturnFocus = trigger
  orderIdTarget.value = {
    key: row.key,
    old_order_id: row.xianyu_order_id,
    project_id: currentCampaign.value.projectId,
    owner_admin_id: Number(selectedManager.value.id),
    deadline: selectedSaleWindow.value === 'all' ? null : Number(selectedSaleWindow.value),
  }
  orderIdDraft.value = row.xianyu_order_id
  orderIdError.value = ''
  nextTick(() => { orderIdInput?.focus(); orderIdInput?.select() })
}

function closeOrderIdEdit() {
  if (orderIdSaving.value) return
  orderIdTarget.value = null
  orderIdError.value = ''
  nextTick(() => orderIdReturnFocus?.isConnected && orderIdReturnFocus.focus())
}

async function saveOrderId() {
  if (!orderIdTarget.value || orderIdSaving.value) return
  const newId = orderIdDraft.value.trim()
  if (!/^[0-9]{12,24}$/.test(newId)) {
    orderIdError.value = '请输入 12–24 位数字的闲鱼订单号'
    orderIdInput?.focus()
    return
  }
  const target = orderIdTarget.value
  orderIdSaving.value = true
  orderIdError.value = ''
  try {
    await api.xianyuCorrectOrderId({ old_order_id: target.old_order_id, project_id: target.project_id, owner_admin_id: target.owner_admin_id, deadline: target.deadline, new_order_id: newId })
    orderIdTarget.value = null
    await refreshRevenue(false, { forceAudit: true, orderIds: [newId] })
    if (messageType.value === 'error' && message.value) {
      message.value = `订单号已保存；${message.value}`
    } else {
      const price = store.revenuePrices.find(item => String(item.order_id) === newId)
      message.value = price?.error
        ? `订单号已更新；金额暂未取得：${price.error}`
        : '订单号已更新，金额与订单状态已重新核对。'
      messageType.value = 'info'
    }
    nextTick(() => document.querySelector(`[aria-label="修改闲鱼订单号 ${newId}"]`)?.focus())
  } catch (error) {
    orderIdError.value = error.message || '保存失败，请重试'
  } finally {
    orderIdSaving.value = false
  }
}

watch([selectedCampaignKey, selectedSaleWindow, selectedOwnerId], () => {
  if (!orderIdSaving.value) closeOrderIdEdit()
})

async function copyOrder(value) {
  try {
    const text = String(value || '')
    if (!text) throw new Error('empty order id')
    copiedOrderId.value = ''
    let copied = false
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text)
        copied = true
      } catch {
        // 浏览器权限策略可能拒绝 Clipboard API，继续使用选择文本兼容方案。
      }
    }
    if (!copied) {
      const field = document.createElement('textarea')
      field.value = text
      field.setAttribute('readonly', '')
      field.style.position = 'fixed'
      field.style.left = '-9999px'
      field.style.opacity = '0'
      document.body.appendChild(field)
      field.focus?.()
      field.select()
      field.setSelectionRange?.(0, field.value.length)
      copied = document.execCommand('copy')
      field.remove()
    }
    if (!copied) throw new Error('copy rejected')
    copiedOrderId.value = text
    message.value = '闲鱼订单号已复制。'
    messageType.value = 'info'
  } catch {
    copiedOrderId.value = ''
    message.value = '复制失败，请手动选择订单号。'
    messageType.value = 'error'
  }
}

async function queryOrderPrices(allOrderIds, force, cachedOnly = false) {
  const batches = []
  for (let start = 0; start < allOrderIds.length; start += 100) {
    const orderIds = allOrderIds.slice(start, start + 100)
    batches.push(props.cppRevenue
      ? await api.xianyuOrderPrices(orderIds, force, cachedOnly, 'cpp')
      : cachedOnly
      ? await api.xianyuOrderPrices(orderIds, force, true)
      : await api.xianyuOrderPrices(orderIds, force))
  }
  return batches
}

async function refreshRevenue(force = false, { silent = false, cachedOnly = false, forceAudit = force, orderIds = null } = {}) {
  if (refreshing.value) return
  refreshing.value = true
  if (!silent) loading.value = true
  if (!silent) message.value = ''
  try {
    if (!props.cppRevenue && !silent) {
      await store.ensureNavigationParts(['revenue'], { force: true })
    }
    await store.trackPageSync([revenueSyncPart], async () => {
      if (props.cppRevenue) {
        if (forceAudit || !props.dataReady) await props.refreshOverride()
      }
      const queryRows = props.cppRevenue ? baseRows.value : currentRows.value
      const allOrderIds = orderIds || [...new Set(queryRows.map(row => row.xianyu_order_id).filter(Boolean))]
      const priceResults = allOrderIds.length ? await queryOrderPrices(allOrderIds, force, cachedOnly) : []
      const resolvedSession = [...priceResults].reverse().find(result => result.session)?.session || await api.xianyuSession()
      const resolvedPrices = mergeRevenuePrices(prices.value, priceResults.flatMap(result => Array.isArray(result.orders) ? result.orders : []), { partial: !props.cppRevenue || Boolean(orderIds) })
      if (props.cppRevenue) {
        cppSession.value = resolvedSession
        cppPrices.value = resolvedPrices
        cppPricesLoaded.value = true
        return
      }
      store.revenueSession = resolvedSession
      store.revenuePrices = resolvedPrices
      store.revenueLoaded = true
      store.revenueUpdatedAt = Date.now()
      store.persistBusinessSnapshot()
    })
  } catch (error) {
    // 没有可展示的报表时，由统一状态卡片显示失败原因和重试入口。
    if (revenueLoaded.value && campaigns.value.length) {
      message.value = `后台刷新失败，正在继续显示上次核对的数据：${error.message || String(error)}`
      messageType.value = 'error'
    }
  } finally {
    refreshing.value = false
    if (!silent) loading.value = false
    void refreshOrderChecks()
  }
}

let revenueActive = true
let revenueQueryTimer = null
function scheduleRevenueVerification() {
  if (revenueQueryTimer) clearTimeout(revenueQueryTimer)
  revenueQueryTimer = null
  if (!revenueActive || !revenueLoaded.value || refreshing.value) return
  const now = Date.now() / 1000
  const queryRows = props.cppRevenue
    ? baseRows.value
    : baseRows.value.filter(row => Number(row.latest_at) >= now - 7 * 24 * 60 * 60)
  const orderIds = revenueOrderIdsToQuery(queryRows, prices.value, now)
  if (!orderIds.length) return
  revenueQueryTimer = setTimeout(() => {
    revenueQueryTimer = null
    void refreshRevenue(false, { silent: true, forceAudit: false, orderIds })
  }, 150)
}

watch([baseRows, prices, revenueLoaded, () => session.value.updated_at], scheduleRevenueVerification)
watch(baseRows, () => { void refreshOrderChecks() })

onMounted(async () => {
  void refreshOrderChecks()
  if (props.cppRevenue) {
    await refreshRevenue(false, { cachedOnly: true })
    scheduleRevenueVerification()
    return
  }
  if (!revenueLoaded.value) {
    try {
      await store.ensureNavigationParts(['revenue'])
    } catch {
      // 合并首屏失败时继续使用原有分步降级路径。
    }
    if (!store.revenueLoaded) await refreshRevenue(false, { cachedOnly: true })
  }
  scheduleRevenueVerification()
})

onActivated(() => {
  revenueActive = true
  void refreshOrderChecks()
  scheduleRevenueVerification()
  document.addEventListener('keydown', onRevenueKeydown)
  document.addEventListener('pointerdown', onRevenuePointerdown, true)
})
onDeactivated(() => {
  revenueActive = false
  clearTimeout(revenueQueryTimer)
  document.removeEventListener('keydown', onRevenueKeydown)
  document.removeEventListener('pointerdown', onRevenuePointerdown, true)
})

onBeforeUnmount(() => {
  checkRequestSequence++
  revenueActive = false
  clearTimeout(revenueQueryTimer)
  document.removeEventListener('keydown', onRevenueKeydown)
  document.removeEventListener('pointerdown', onRevenuePointerdown, true)
  evidenceCache.clear()
})
</script>

<style scoped>
.revenue-page { min-width:0; font-size:14px; }
.accounting-state i, .order-status i { width:6px; height:6px; flex:0 0 auto; border-radius:50%; background:currentColor; }
@keyframes revenue-spin { to { transform:rotate(360deg); } }
.account-status { min-width:0; min-height:40px; padding:8px 12px; display:inline-flex; align-items:center; justify-content:center; gap:7px; border:1px solid rgba(185,109,8,.16); border-radius:10px; color:#a56609; background:rgba(255,247,231,.78); font-size:12px; font-weight:700; white-space:nowrap; }
.account-status.connected { border-color:rgba(15,159,154,.16); color:var(--teal); background:rgba(234,249,248,.78); }
.account-status-dot { width:6px; height:6px; flex:0 0 auto; border-radius:50%; background:currentColor; }
.revenue-message { margin-bottom:12px; padding:8px 11px; border-radius:10px; color:var(--blue); background:var(--soft-blue); font-size:12px; }
.revenue-message.error { color:var(--danger); background:rgba(169,70,117,.08); }
.revenue-workspace { display:grid; grid-template-columns:280px minmax(0,1fr); align-items:start; gap:14px; }
.revenue-main { min-width:0; display:grid; gap:14px; }
.revenue-main > .card, .activity-ledger { margin:0; }
.activity-ledger { position:sticky; top:74px; padding:0; overflow:hidden; }
.activity-ledger-head { min-height:78px; padding:14px 16px; display:flex; align-items:center; justify-content:space-between; gap:10px; border-bottom:1px solid var(--border); }
.activity-ledger-head h2 { margin:0; color:var(--ink); font-size:19px; }
.activity-ledger-head > span { display:grid; place-items:center; min-width:28px; height:28px; border-radius:9px; color:var(--blue); background:var(--soft-blue); font-size:12px; font-weight:800; }
.admin-count { min-width:24px; min-height:24px; padding:3px 8px; display:grid; place-items:center; border-radius:999px; color:var(--blue); background:var(--soft-blue); font-size:12px; font-weight:800; }
.activity-ledger-list { display:grid; gap:4px; padding:10px; }
.ledger-tree { min-width:0; }
.ledger-tree-row { display:grid; grid-template-columns:minmax(0,1fr); align-items:stretch; gap:2px; border-radius:12px; }
.ledger-tree-row.expandable { grid-template-columns:minmax(0,1fr) 34px; }
.ledger-tree-row.childActive .ledger-campaign { color:var(--blue); background:rgba(238,245,255,.62); }
.ledger-campaign { width:100%; min-height:58px; padding:8px 9px; display:grid; grid-template-columns:36px minmax(0,1fr) auto; align-items:center; gap:9px; border:1px solid transparent; border-radius:12px; color:var(--ink); background:transparent; text-align:left; transition:background-color .18s ease,border-color .18s ease,box-shadow .18s ease; }
.ledger-campaign:hover { border-color:var(--border); background:rgba(255,255,255,.7); }
.ledger-campaign.active { border-color:rgba(36,87,214,.18); background:linear-gradient(135deg,rgba(238,245,255,.96),rgba(242,240,255,.84)); box-shadow:0 7px 18px rgba(36,87,214,.07); }
.campaign-directory-icon { display:grid; place-items:center; width:36px; height:36px; border-radius:11px; color:var(--blue); background:var(--soft-blue); }
.campaign-directory-icon svg { width:17px; height:17px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.campaign-directory-icon.violet { color:var(--violet); background:var(--soft-violet); }
.campaign-directory-icon.teal { color:var(--teal); background:var(--soft-teal); }
.campaign-directory-icon.cyan { color:#1687a4; background:rgba(43,187,216,.12); }
.ledger-expand { width:34px; min-height:44px; padding:0; display:grid; place-items:center; border:0; border-radius:9px; color:var(--subtle); background:transparent; }
.ledger-expand:hover { color:var(--blue); background:var(--soft-blue); }
.ledger-expand svg { width:14px; height:14px; fill:none; stroke:currentColor; stroke-width:2; stroke-linecap:round; stroke-linejoin:round; transition:transform .18s ease; }
.ledger-expand svg.expanded { transform:rotate(90deg); }
.ledger-copy { min-width:0; display:grid; gap:2px; }
.ledger-copy strong,.ledger-copy small { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ledger-copy strong { color:var(--ink); font-size:13px; }
.ledger-copy small { color:var(--subtle); font-size:11px; }
.ledger-value { min-width:0; display:grid; justify-items:end; gap:1px; font-variant-numeric:tabular-nums; }
.ledger-value strong { color:var(--blue); font-size:11px; white-space:nowrap; }
.ledger-value small { color:var(--muted); font-size:10px; white-space:nowrap; }
.ledger-batches { display:grid; gap:2px; margin:2px 8px 5px 27px; padding-left:13px; border-left:1px solid rgba(36,87,214,.18); }
.ledger-batches button { width:100%; min-height:44px; padding:5px 8px; display:grid; grid-template-columns:8px minmax(0,1fr) auto; align-items:center; gap:8px; border:0; border-radius:9px; color:var(--muted); background:transparent; text-align:left; }
.ledger-batches button:hover { color:var(--ink); background:rgba(238,245,255,.58); }
.ledger-batches button.active { color:var(--blue); background:var(--soft-blue); }
.batch-dot { width:6px; height:6px; border-radius:50%; background:var(--blue); box-shadow:0 0 0 3px rgba(36,87,214,.09); }
.ledger-batch-copy { min-width:0; display:grid; gap:1px; }
.ledger-batch-copy strong,.ledger-batch-copy small { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.ledger-batch-copy strong { font-size:11px; }
.ledger-batch-copy small,.ledger-batch-value small { color:var(--subtle); font-size:9px; }
.ledger-batch-value { display:grid; justify-items:end; gap:1px; font-variant-numeric:tabular-nums; }
.ledger-batch-value strong { color:var(--subtle); font-size:10px; white-space:nowrap; }
.ledger-tree button:focus-visible { outline:3px solid rgba(49,91,216,.24); outline-offset:1px; }
.current-campaign { position:relative; min-height:238px; padding:28px 30px 58px; display:flex; align-items:center; justify-content:space-between; gap:26px; overflow:hidden; border-color:rgba(211,222,238,.88); background:linear-gradient(125deg,rgba(255,255,255,.98),rgba(237,244,255,.94)); }
.current-campaign::after { content:""; position:absolute; top:-150px; right:12%; width:360px; height:360px; border:1px solid rgba(49,91,216,.08); border-radius:50%; box-shadow:0 0 0 40px rgba(49,91,216,.025),0 0 0 80px rgba(49,91,216,.016); pointer-events:none; }
.campaign-copy, .campaign-total { position:relative; z-index:1; }
.campaign-meta { display:flex; align-items:center; flex-wrap:wrap; gap:8px 11px; color:#5f6e85; font-size:12px; font-weight:620; }
.campaign-meta > span:not(:first-child) { padding-left:11px; border-left:1px solid var(--border); }
.accounting-state { min-height:28px; padding:4px 10px; display:inline-flex; align-items:center; gap:6px; border-radius:999px; color:var(--teal); background:#e9f8f5; font-weight:800; }
.accounting-state.checking { color:#b96d08; background:#fff5e5; }
.accounting-state.waiting { color:var(--subtle); background:#f0f3f7; }
.campaign-copy h2 { max-width:670px; margin:15px 0 7px; font-size:clamp(25px,2.5vw,36px); line-height:1.2; letter-spacing:-.04em; }
.campaign-total { min-width:220px; padding:12px 0 12px 24px; border-left:1px solid rgba(49,91,216,.18); text-align:right; }
.campaign-total small, .campaign-total span { display:block; color:#607087; font-size:12px; line-height:1.5; }
.campaign-total small { font-weight:700; }
.campaign-total strong { margin:6px 0 7px; display:block; color:#234cbc; font-size:31px; font-variant-numeric:tabular-nums; letter-spacing:-.03em; }
.campaign-foot { position:absolute; left:0; right:0; bottom:0; min-height:48px; padding:8px 30px; display:flex; align-items:center; flex-wrap:wrap; gap:7px 24px; border-top:1px solid rgba(211,222,238,.9); color:#5f6d83; background:rgba(255,255,255,.58); font-size:12px; font-weight:620; }
.campaign-foot span { display:flex; align-items:center; gap:6px; }
.campaign-foot .check { width:18px; height:18px; display:grid; place-items:center; border-radius:50%; color:var(--teal); background:#e8f8f4; font-style:normal; font-weight:850; }
.campaign-foot .pending-copy { color:#a56609; }
.campaign-foot .pending-copy > span { display:inline; }
.campaign-foot .missing-copy { color:var(--danger); }
.analytics-layout { display:grid; grid-template-columns:minmax(520px,1.25fr) minmax(350px,.85fr); gap:14px; }
.primary-chart-card, .manager-focus-panel { min-width:0; min-height:520px; margin:0; padding:20px 20px 14px; }
.chart-head { min-height:72px; display:flex; justify-content:space-between; gap:18px; }
.chart-head h2, .section-head h2 { margin:4px 0 3px; font-size:18px; }
.chart-head p:last-child, .section-head p:last-child { color:#69778e; font-size:12px; line-height:1.5; }
.headline-metric { min-width:120px; text-align:right; }
.headline-metric small { display:block; color:#68768d; font-size:12px; font-weight:700; }
.headline-metric strong { display:block; margin-top:5px; font-size:20px; }
.vertical-chart { --amount-font-limit:10px; position:relative; height:374px; padding:20px 8px 44px; display:grid; grid-template-columns:repeat(var(--columns),minmax(0,1fr)); gap:clamp(4px,.6vw,10px); }
.vertical-chart.compact { --amount-font-limit:9px; height:270px; padding:18px 2px 40px; gap:3px; }
.chart-grid { position:absolute; inset:32px 7px 64px; display:grid; align-content:space-between; pointer-events:none; }
.chart-grid i { height:1px; background:#e8edf4; }
.vertical-chart.compact .chart-grid { inset:30px 2px 56px; }
.column-item { position:relative; z-index:1; min-width:0; height:100%; padding:0; display:grid; grid-template-rows:22px minmax(0,1fr) 22px 15px; justify-items:center; border:0; background:transparent; container-type:inline-size; }
.column-value { align-self:end; max-width:100%; padding:2px 1px; overflow:hidden; border:1px solid transparent; border-radius:6px; color:#56647a; background:rgba(255,255,255,.84); font-size:var(--amount-font-limit); font-size:clamp(7px,calc((100cqi - 4px) / var(--value-length, 8) / .56),var(--amount-font-limit)); font-weight:760; font-variant-numeric:tabular-nums; text-overflow:ellipsis; white-space:nowrap; }
.column-item:hover .column-value, .column-item.active .column-value { border-color:rgba(49,91,216,.16); color:#234cbc; background:var(--soft-blue); }
.column-track { width:100%; max-width:60px; height:100%; display:flex; align-items:flex-end; justify-content:center; border-radius:8px 8px 3px 3px; }
.column-track i { width:58%; min-width:17px; min-height:4px; display:block; border-radius:8px 8px 3px 3px; opacity:.82; box-shadow:0 8px 18px rgba(36,87,214,.12); transition:height .25s ease,opacity .18s ease; }
.column-item.active .column-track { background:rgba(49,91,216,.035); }
.column-item:hover .column-track i, .column-item.active .column-track i { opacity:1; }
.column-item > strong { align-self:end; max-width:100%; overflow:hidden; color:#48556c; font-size:12px; text-overflow:ellipsis; white-space:nowrap; }
.column-item > small { color:#748198; font-size:11px; white-space:nowrap; }
.vertical-chart.compact .column-track { max-width:46px; }
.vertical-chart.compact .column-value { padding-inline:0; }
.vertical-chart.compact .column-item > strong { font-size:12px; }
.vertical-chart.compact .column-item > small { font-size:10px; }
.chart-empty { position:absolute; inset:0; display:grid; place-items:center; color:var(--muted); font-size:12px; }
.chart-legend { min-height:31px; padding-top:9px; display:flex; align-items:center; justify-content:space-between; border-top:1px dashed var(--border); color:#66748a; font-size:12px; }
.chart-legend span { display:flex; align-items:center; gap:6px; }
.chart-legend span i, .manager-pill i { width:6px; height:6px; border-radius:50%; }
.chart-legend small { color:var(--subtle); }
.manager-focus-head { min-height:66px; display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center; gap:10px; }
.avatar { width:41px; height:41px; display:grid; place-items:center; border-radius:12px; font-size:13px; font-weight:800; }
.manager-focus-head h2 { margin:3px 0 1px; font-size:18px; }
.manager-focus-head p:last-child { color:#68768d; font-size:12px; }
.manager-rank { padding:4px 8px; border-radius:999px; color:var(--blue); background:var(--soft-blue); font-size:12px; font-weight:800; }
.focus-metrics { margin:9px 0 14px; display:grid; grid-template-columns:1.2fr .8fr; gap:8px; }
.focus-metrics article { min-width:0; min-height:91px; padding:12px; display:grid; align-content:center; border:1px solid var(--border); border-radius:12px; background:#f8fafd; }
.focus-metrics article:first-child { border-color:rgba(49,91,216,.18); background:linear-gradient(145deg,var(--soft-blue),#fff); }
.focus-metrics small { color:#68768d; font-size:12px; font-weight:700; }
.focus-metrics strong { margin:4px 0; overflow:hidden; color:#234cbc; font-size:20px; font-variant-numeric:tabular-nums; text-overflow:ellipsis; white-space:nowrap; }
.focus-metrics strong em { font-size:12px; font-style:normal; }
.focus-metrics p { color:#748198; font-size:12px; }
.focus-chart-head { min-height:48px; display:flex; align-items:flex-start; justify-content:space-between; gap:9px; }
.focus-chart-head h3 { margin-top:4px; font-size:14px; }
.manager-pill { padding:5px 8px; display:flex; align-items:center; gap:6px; border:1px solid var(--border); border-radius:8px; color:#66748a; font-size:12px; white-space:nowrap; }
.reconciliation-card { margin:0; padding:0; overflow:hidden; }
.section-head { padding:20px 22px 15px; display:flex; align-items:flex-end; justify-content:space-between; gap:16px; border-bottom:1px solid var(--line-soft); }
.manager-mosaic { padding:12px; display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; background:#f8fafd; }
.manager-card { position:relative; min-width:0; min-height:104px; padding:12px 12px 16px; display:grid; grid-template-columns:auto minmax(0,1fr); align-items:center; gap:9px; overflow:hidden; border:1px solid var(--border); border-radius:13px; background:#fff; text-align:left; }
.manager-card:hover { border-color:rgba(49,91,216,.28); }
.manager-card.active { border-color:rgba(49,91,216,.32); background:linear-gradient(145deg,var(--soft-blue),#fff); box-shadow:inset 3px 0 0 var(--blue); }
.manager-copy .manager-abnormal { color:var(--danger); font-weight:600; }
.manager-copy { min-width:0; display:grid; gap:1px; }
.manager-copy small, .manager-copy em, .manager-revenue small { color:#748198; font-size:12px; line-height:1.35; font-style:normal; }
.manager-copy strong { font-size:13px; }
.manager-revenue { grid-column:1/-1; display:flex; align-items:baseline; justify-content:space-between; gap:6px; }
.manager-revenue strong { color:#234cbc; font-size:15px; }
.manager-progress { position:absolute; left:0; right:0; bottom:0; height:3px; background:#edf1f6; }
.manager-progress em { height:100%; display:block; }
.orders-section { --order-action-width:76px; --order-source-width:32px; padding:16px; container:revenue-detail / inline-size; }
.orders-head { margin-bottom:14px; display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; }
.orders-owner { min-width:0; display:flex; align-items:center; gap:12px; }
.avatar.small { width:42px; height:42px; border-radius:11px; }
.orders-head h3 { margin-bottom:3px; color:#1f2b42; font-size:18px; line-height:1.35; }
.orders-head p { color:var(--muted); font-size:12px; line-height:1.45; }
.order-tools { flex:0 1 auto; display:flex; flex-wrap:nowrap; align-items:center; justify-content:flex-end; gap:10px; width:min(100%,620px); min-width:0; }
.anomaly-filter { flex:none; display:inline-flex; align-items:center; gap:6px; min-height:42px; color:var(--ink); font-size:12px; white-space:nowrap; }
.anomaly-filter input { accent-color:var(--blue); }
.anomaly-filter b { padding:2px 6px; border-radius:6px; color:var(--danger); background:rgba(169,70,117,.08); }
.order-search { position:relative; width:300px; min-width:300px; }
.order-search svg { position:absolute; z-index:2; left:12px; top:12px; width:18px; height:18px; fill:none; stroke:var(--subtle); stroke-width:1.8; pointer-events:none; }
.order-search input { width:100%; min-width:0; height:42px; padding:0 8px 0 40px; border:1px solid var(--border); border-radius:11px; outline:0; font-size:12px; font-weight: 400; }
.order-search-hint { position:absolute; z-index:1; top:50%; left:40px; right:8px; overflow:visible; color:var(--subtle); font-size:13px; line-height:1; white-space:nowrap; pointer-events:none; transform:translateY(-50%); }
.order-price-filter { flex:0 0 148px; min-width:0; }
.order-price-filter :deep(.ui-select) { width:100%; min-height:42px; border-color:var(--border); border-radius:11px; background:#fff; font-size:12px; }
.order-list { overflow:hidden; border:1px solid var(--border); border-radius:14px; background:#fff; }
.order-list-head, .order-strip { display:grid; grid-template-columns:28px minmax(0,1.28fr) minmax(0,1.05fr) minmax(0,.88fr) 84px 200px 104px; align-items:center; gap:12px; }
.order-list-head { min-height:38px; padding:0 12px; color:#68768d; background:#f3f6fa; font-size:12px; font-weight:var(--font-medium); }
.order-list-head > span:nth-child(6) { text-align:left; }
.order-strip { min-height:64px; padding:10px 12px; border-top:1px solid var(--line-soft); color:#536078; font-size:13px; line-height:1.45; }
.order-strip:hover { background:#f9fbfe; }
.order-strip > span, .order-strip > strong { min-width:0; }
.order-seq { color:#8e9aae; font-family: var(--font-ui); font-size:12px; font-weight:750; font-variant-numeric:tabular-nums; }
.strip-product { display:grid; gap:3px; }
.strip-product strong { color:#253249; font-size:13px; line-height:1.45; font-weight:var(--font-semibold); overflow-wrap:anywhere; }
.strip-product small { color:#6f7c91; font-size:12px; }
.strip-id { display:flex; flex-wrap:wrap; min-width:0; align-items:center; gap:4px; }
.strip-id code { flex:0 1 auto; }
.order-strip code { display:block; min-width:0; color:#3f4d66; font-family: var(--font-ui); font-size:13px; line-height:1.5; font-weight:var(--font-medium); font-variant-numeric:tabular-nums; font-feature-settings:"tnum" 1; overflow-wrap:anywhere; }
.strip-ticket code { color:var(--blue); }
.strip-id em { color:var(--danger); font-style:normal; }
.strip-id button { flex:none; min-width:32px; min-height:26px; padding:3px 4px; border:0; border-radius:6px; color:#52637d; background:#eef2f7; font-size:12px; font-weight:var(--font-medium); line-height:1.35; }
.strip-id button.copied { color:#087d73; background:#e5f7f3; }
.strip-id .order-id-edit-button { min-width:24px; width:24px; padding:4px; color:var(--blue); background:transparent; }
.order-id-edit-button svg { display:block; width:16px; height:16px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.strip-id .order-id-edit-button:hover { background:var(--soft-blue); }
.order-id-editor { flex:1 0 100%; display:grid; gap:6px; padding:9px; border:1px solid var(--line-soft); border-radius:8px; background:#f7f9fe; }
.order-id-editor label { color:var(--ink); font-size:12px; font-weight:var(--font-medium); }
.order-id-editor input { width:100%; min-width:0; min-height:34px; padding:5px 7px; border:1px solid #c7d6f3; border-radius:6px; font:inherit; font-variant-numeric:tabular-nums; background:white; }
.order-id-editor input:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
.order-id-editor input[aria-invalid="true"] { border-color:var(--danger); }
.order-id-editor small { color:var(--muted); font-size:12px; line-height:1.5; }
.order-id-editor p { margin:0; color:var(--danger); font-size:12px; }
.order-id-editor-actions { display:flex; justify-content:flex-end; gap:6px; }
.strip-id .order-id-editor button { min-height:32px; padding:5px 9px; }
.strip-id .order-id-editor button[type="submit"] { color:white; background:var(--blue); }
@media (max-width:720px) {
  .strip-id .order-id-edit-button { width:44px; min-width:44px; min-height:44px; }
  .strip-id .order-id-editor button, .order-id-editor input { min-height:44px; }
}
.strip-time { color:#68768e; font-size:12px; font-variant-numeric:tabular-nums; white-space:nowrap; }
.strip-income { display:grid; grid-template-columns:minmax(0,1fr) var(--order-action-width); align-items:center; gap:8px; color:#234cbc; font-variant-numeric:tabular-nums; }
/* 金额与列标题左对齐，来源标签保持固定位置，缺少标签时仍保留位置。 */
.income-value { min-width:0; display:grid; grid-template-columns:minmax(0,1fr) var(--order-source-width); align-items:center; gap:4px; }
.income-value strong { font-size:15px; font-weight:var(--font-semibold); text-align:left; overflow-wrap:anywhere; }
.income-value.long-amount strong { grid-column:1/-1; }
.income-value.long-amount em { grid-column:2; }
.income-value em { flex:none; padding:3px 4px; border-radius:6px; color:#7b4c00; background:#fff1ce; font-size:12px; line-height:1.3; font-style:normal; font-weight:var(--font-semibold); white-space:nowrap; transform:translateX(-4px); }
.income-report-button { width:var(--order-action-width); min-height:34px; padding:6px; border:1px solid #d5e0f2; border-radius:8px; color:#315bd8; background:#f6f9ff; font-size:12px; font-weight:var(--font-medium); line-height:1.35; white-space:nowrap; }
.income-report-button:hover { border-color:#bdcffd; background:#edf3ff; }
.order-status { display:flex; align-items:center; gap:6px; font-size:13px; font-weight:var(--font-medium); overflow-wrap:anywhere; }
.order-status.shipped, .order-status.completed { color:var(--teal); }
.order-status.pending-ship, .order-status.pending-payment, .order-status.refunding, .order-status.query-pending, .order-status.unknown { color:#a56609; }
.order-status.refunded, .order-status.closed, .order-status.query-error, .order-status.missing { color:var(--danger); }
.order-state-cell { min-width:0; display:grid; align-content:center; gap:5px; }
.order-anomaly { display:grid; justify-items:start; gap:5px; font-size:12px; line-height:1.35; }
.anomaly-badge { padding:2px 6px; border-radius:6px; color:var(--danger); background:rgba(169,70,117,.08); font-weight:600; white-space:nowrap; }
.anomaly-action { display:inline-flex; align-items:center; justify-content:center; gap:3px; min-height:26px; padding:3px 5px; border:1px solid #b7cafa; border-radius:6px; background:var(--soft-blue); color:var(--blue); font:inherit; font-size:12px; font-weight:var(--font-medium); white-space:nowrap; cursor:pointer; transition:background .18s ease,border-color .18s ease; }
.anomaly-action svg { flex:none; width:12px; height:12px; fill:none; stroke:currentColor; stroke-width:2; stroke-linecap:round; stroke-linejoin:round; }
.anomaly-action:hover:not(:disabled) { border-color:#8faef4; background:#e2ebff; }
.anomaly-action:focus-visible { outline:2px solid var(--blue); outline-offset:2px; }
.anomaly-action:disabled { opacity:.55; cursor:default; }
.strip-id .anomaly-review-icon { color:var(--muted); }
.revenue-empty { padding:38px 18px; text-align:center; }
.revenue-empty b { font-size:13px; }
.revenue-empty p { margin-top:3px; color:#69768b; font-size:12px; }
.reconciliation-foot { min-height:52px; padding:11px 20px; display:flex; align-items:center; justify-content:space-between; gap:14px; border-top:1px solid var(--border); color:#69768b; background:#f8fafd; font-size:12px; }
.reconciliation-foot strong { color:var(--ink); font-size:13px; }
.actual-revenue-drawer { position:fixed; top:76px; right:12px; bottom:12px; z-index:70; width:min(560px,calc(100vw - 24px)); min-height:0; display:grid; grid-template-rows:auto minmax(0,1fr) auto; overflow:hidden; border:1px solid rgba(191,205,231,.86); border-radius:20px; background:rgba(255,255,255,.98); box-shadow:0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.actual-revenue-drawer.side-left { right:auto; left:12px; }
.actual-revenue-head { display:flex; align-items:flex-start; justify-content:space-between; gap:18px; padding:19px 20px 16px; border-bottom:1px solid var(--line-soft); background:linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.actual-revenue-head h2 { margin:4px 0 3px; font-size:21px; }
.actual-revenue-head > div > p:last-child { color:#69768b; font-size:12px; }
.actual-revenue-head-actions { display:flex; align-items:center; gap:8px; }
.drawer-close { display:grid; flex:0 0 auto; place-items:center; width:44px; height:44px; padding:0; border:1px solid var(--border); border-radius:12px; color:var(--muted); background:#fff; cursor:pointer; transition:color .18s ease,border-color .18s ease,background .18s ease; }
.drawer-close:hover:not(:disabled) { border-color:rgba(36,87,214,.3); color:var(--blue); background:var(--soft-blue); }
.drawer-close:focus-visible { outline:3px solid rgba(36,87,214,.22); outline-offset:2px; }
.drawer-close:disabled { opacity:.45; cursor:wait; }
.drawer-close svg { width:19px; height:19px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
.actual-revenue-body { min-height:0; overflow-y:auto; overscroll-behavior:contain; padding:18px 20px 22px; scrollbar-gutter:stable; }
.reported-badge { padding:5px 8px; border-radius:999px; color:#8b5200; background:#fff2d4; font-size:12px; font-weight:800; white-space:nowrap; }
.amount-compare { margin:0 0 17px; display:grid; grid-template-columns:1fr auto 1fr; align-items:center; gap:10px; }
.amount-compare article { min-width:0; padding:12px; border:1px solid var(--border); border-radius:12px; background:#f8fafd; }
.amount-compare article.actual { border-color:#cad8ff; background:#f1f5ff; }
.amount-compare small { display:block; color:#69768b; font-size:12px; }
.amount-compare strong { margin-top:3px; display:block; overflow:hidden; color:#35425a; font-size:16px; text-overflow:ellipsis; white-space:nowrap; }
.amount-compare article.actual strong { color:#234cbc; }
.amount-compare > i { color:#9aa6b8; font-size:15px; font-style:normal; }
.actual-field { position:relative; margin-top:15px; display:grid; gap:7px; }
.actual-field > span:first-child { color:var(--ink); font-size:12px; font-weight:760; }
.actual-field > span b { color:var(--danger); }
.actual-field > span small { color:#748198; font-size:12px; font-weight:600; }
.actual-field > small { color:#69768b; font-size:12px; line-height:1.45; }
.money-input { position:relative; display:block; }
.money-input i { position:absolute; left:13px; top:13px; color:#64728a; font-size:13px; font-style:normal; font-weight:700; }
.money-input input { width:100%; min-height:46px; padding:10px 12px 10px 31px; outline:0; font-size:16px; font-weight:700; }
.money-input input:focus, .actual-field textarea:focus { border-color:#8eabf8; box-shadow:0 0 0 3px rgba(49,91,216,.11); }
.actual-field textarea { width:100%; min-height:78px; padding:10px 12px; resize:vertical; outline:0; font-size:12px; line-height:1.5; }
.field-error { color:var(--danger); font-size:12px; font-style:normal; }
.evidence-uploader { position:relative; min-height:154px; padding:18px; display:grid; place-items:center; align-content:center; gap:5px; overflow:hidden; border:1px dashed #aebddb; border-radius:13px; color:#60708a; background:#f8faff; text-align:center; cursor:pointer; }
.evidence-uploader:hover { border-color:#7395ed; background:#f2f6ff; }
.evidence-uploader:focus-within { border-color:#7395ed; box-shadow:0 0 0 3px rgba(49,91,216,.11); }
.evidence-uploader input { position:absolute; width:1px; height:1px; opacity:0; }
.evidence-uploader svg { width:28px; height:28px; fill:none; stroke:#4e72d7; stroke-width:1.7; stroke-linecap:round; stroke-linejoin:round; }
.evidence-uploader strong { font-size:12px; }
.evidence-uploader small { color:#69768b; font-size:12px; }
.evidence-uploader.readonly { cursor:default; }
.evidence-preview-shell { position:relative; overflow:hidden; border:1px solid #b9c9e8; border-radius:13px; background:#eef2f7; }
.evidence-preview-button { position:relative; width:100%; min-height:230px; padding:0; display:block; overflow:hidden; border:0; background:transparent; cursor:zoom-in; }
.evidence-preview-button img { width:100%; height:230px; display:block; object-fit:contain; }
.evidence-preview-button > span { position:absolute; inset:auto 10px 10px; min-height:34px; padding:8px 12px; display:grid; place-items:center; border-radius:8px; color:#fff; background:rgba(23,32,51,.78); font-size:12px; font-weight:750; }
.evidence-preview-button:focus-visible { outline:3px solid rgba(49,91,216,.32); outline-offset:-3px; }
.evidence-replace-button { position:absolute; right:10px; top:10px; min-height:34px; padding:8px 12px; display:grid; place-items:center; border:1px solid rgba(255,255,255,.78); border-radius:8px; color:#fff; background:rgba(23,32,51,.78); font-size:12px; font-weight:750; cursor:pointer; }
.evidence-replace-button input { position:absolute; width:1px; height:1px; opacity:0; }
.evidence-meta { display:flex; align-items:center; justify-content:space-between; gap:10px; color:#69768b; font-size:12px; }
.evidence-meta span { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.evidence-meta button { min-width:72px; min-height:44px; padding:8px 10px; border:0; border-radius:8px; color:var(--danger); background:transparent; font-size:12px; font-weight:650; }
.evidence-meta button:hover { background:rgba(169,70,117,.07); }
.note-count { justify-self:end; }
.report-history-note { margin-top:15px; padding:9px 11px; display:flex; align-items:center; justify-content:space-between; gap:10px; border-radius:10px; color:#69768b; background:#f4f6fa; font-size:12px; }
.report-history-note strong { color:#4e5a70; }
.actual-report-error { margin-top:12px; padding:9px 10px; border-radius:9px; color:var(--danger); background:rgba(169,70,117,.08); font-size:12px; }
.actual-revenue-actions { padding:14px 20px; display:flex; justify-content:flex-end; gap:8px; border-top:1px solid var(--line-soft); background:rgba(255,255,255,.98); }
.actual-revenue-actions .btn { min-height:44px; }
.remove-report-button { margin-right:auto; border-color:#edc9d8; color:#a93669; background:#fff7fa; }
.actual-revenue-enter-active,.actual-revenue-leave-active { transition:transform .22s ease,opacity .18s ease; }
.actual-revenue-enter-from,.actual-revenue-leave-to { transform:translateX(28px); opacity:0; }
.actual-revenue-drawer.side-left.actual-revenue-enter-from,.actual-revenue-drawer.side-left.actual-revenue-leave-to { transform:translateX(-28px); }
.evidence-drawer { position:fixed; top:88px; right:12px; bottom:24px; z-index:76; width:min(560px,calc(100vw - 24px)); min-height:0; display:grid; grid-template-rows:auto minmax(0,1fr); overflow:hidden; border:1px solid rgba(191,205,231,.86); border-radius:20px; background:rgba(255,255,255,.98); box-shadow:0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.evidence-drawer.side-left { right:auto; left:12px; }
.evidence-drawer-head { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; padding:19px 20px 16px; border-bottom:1px solid var(--line-soft); background:linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.evidence-drawer-head h2 { margin:2px 0 0; color:var(--ink); font-size:20px; }
.evidence-drawer-head > div > span { display:block; max-width:620px; margin-top:4px; overflow-wrap:anywhere; color:var(--muted); font-size:12px; }
.evidence-drawer-body { position:relative; min-height:0; overflow:hidden; background:#f5f7fb; }
.evidence-drawer-body img { position:absolute; top:16px; left:50%; display:block; width:min(400px,calc(100% - 36px)); height:calc(100% - 40px); border-radius:12px; object-fit:contain; transform:translateX(-50%); filter:drop-shadow(0 10px 20px rgba(17,26,43,.16)); }
.evidence-drawer-enter-active,.evidence-drawer-leave-active { transition:transform .22s ease,opacity .18s ease; }
.evidence-drawer-enter-from,.evidence-drawer-leave-to { transform:translateX(28px); opacity:0; }
.evidence-drawer.side-left.evidence-drawer-enter-from,.evidence-drawer.side-left.evidence-drawer-leave-to { transform:translateX(-28px); }

@media (max-width:1200px) {
  .revenue-workspace { grid-template-columns:280px minmax(0,1fr); }
  .analytics-layout { grid-template-columns:1fr; }
  .manager-focus-panel { min-height:500px; }
}
@media (max-width:1050px) {
  .revenue-workspace { grid-template-columns:1fr; }
  .activity-ledger { position:static; }
  .activity-ledger-list { grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; }
  .manager-mosaic { grid-template-columns:repeat(2,minmax(0,1fr)); }
}
/* 狭窄明细区域收紧固定列与数字字号，仍保留全部横向列。 */
@container revenue-detail (max-width:960px) {
  .order-list-head, .order-strip { grid-template-columns:24px minmax(0,1fr) minmax(0,1.2fr) minmax(0,1.2fr) 72px 168px 104px; gap:8px; padding-inline:10px; --order-action-width:72px; }
  .order-strip code, .order-status { font-size:12px; }
  .strip-income { gap:6px; }
  .income-value strong { font-size:14px; }
  .income-report-button { padding-inline:4px; }
}
@container revenue-detail (max-width:650px) {
  .order-tools { width:100%; }
  .order-search { flex:1 1 300px; min-width:0; }
  .order-search-hint { overflow:hidden; text-overflow:ellipsis; }
}
/* 桌面保留横向表格；仅手机沿用窄屏明细排版。 */
@media (max-width:720px) {
  .order-list { display:grid; gap:10px; overflow:visible; border:0; background:transparent; }
  .order-list-head { display:none; }
  .order-strip { min-height:0; padding:14px; display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; gap:10px 16px; border:1px solid var(--border); border-radius:13px; background:#fff; }
  .order-strip > span, .order-strip > strong { display:grid; gap:3px; }
  .order-strip > span::before, .order-strip > strong::before { content:attr(data-label); color:#6f7c91; font-family:inherit; font-size:12px; font-weight:750; }
  .order-seq { grid-column:1; grid-row:1; }
  .order-strip > .order-state-cell { grid-column:2; grid-row:1; justify-items:end; white-space:normal; text-align:right; }
  .order-state-cell::before { content:attr(data-label); color:#6f7c91; font-size:12px; font-weight:750; }
  .order-state-cell .order-anomaly { justify-items:end; }
  .order-state-cell .anomaly-action { min-height:44px; }
  .strip-product { grid-column:1/-1; }
  .strip-income::before { text-align:right; }
  .strip-income { grid-template-columns:minmax(0,1fr); }
  .strip-time { white-space:normal; }
  .income-report-button { width:100%; min-height:44px; }
  .strip-id button { min-height:44px; }
}
@media (max-width:720px) {
  .account-status { width:100%; }
  .activity-ledger-list { grid-template-columns:1fr; }
  .current-campaign { min-height:300px; padding:20px 18px 96px; align-items:flex-start; flex-direction:column; gap:10px; }
  .campaign-copy h2 { font-size:25px; }
  .campaign-total { min-width:0; padding:0; border-left:0; text-align:left; }
  .campaign-total strong { font-size:27px; }
  .campaign-foot { min-height:82px; padding:10px 18px; align-items:flex-start; justify-content:center; flex-direction:column; gap:5px; }
  .campaign-foot .average-copy { display:none; }
  .primary-chart-card, .manager-focus-panel { padding-inline:13px; }
  .chart-head { min-height:92px; }
  .vertical-chart { height:320px; gap:4px; }
  .manager-focus-head { grid-template-columns:auto minmax(0,1fr); }
  .manager-rank { grid-column:2; justify-self:start; }
  .manager-mosaic { grid-template-columns:repeat(2,minmax(0,1fr)); }
  .orders-head { align-items:stretch; flex-direction:column; }
  .order-tools { width:100%; }
  .order-search { width:100%; min-width:0; }
  .order-search input { font-size:16px; font-weight: 400; }
  .order-strip { padding:13px; gap:10px 12px; }
  .reconciliation-foot { align-items:flex-start; flex-direction:column; }
  .actual-revenue-drawer,.actual-revenue-drawer.side-left { top:auto; right:0; left:0; bottom:0; width:100%; max-height:90dvh; border-radius:20px 20px 0 0; }
  .actual-revenue-head,.actual-revenue-body,.actual-revenue-actions { padding-inline:16px; }
  .actual-revenue-head { align-items:flex-start; flex-direction:row; gap:8px; }
  .actual-revenue-head-actions { align-items:flex-end; flex-direction:column-reverse; }
  .amount-compare { grid-template-columns:1fr; }
  .amount-compare > i { display:none; }
  .evidence-preview-button, .evidence-preview-button img { min-height:200px; height:200px; }
  .actual-revenue-actions { display:grid; grid-template-columns:1fr 1fr; }
  .remove-report-button { grid-column:1/-1; margin-right:0; }
  .actual-revenue-enter-from,.actual-revenue-leave-to,.actual-revenue-drawer.side-left.actual-revenue-enter-from,.actual-revenue-drawer.side-left.actual-revenue-leave-to { transform:translateY(28px); opacity:0; }
  .evidence-drawer,.evidence-drawer.side-left { top:auto; right:0; left:0; bottom:0; width:100%; height:90dvh; max-height:90dvh; border-radius:20px 20px 0 0; }
  .evidence-drawer-head,.evidence-drawer-body { padding-inline:16px; }
  .evidence-drawer-enter-from,.evidence-drawer-leave-to,.evidence-drawer.side-left.evidence-drawer-enter-from,.evidence-drawer.side-left.evidence-drawer-leave-to { transform:translateY(28px); opacity:0; }
}

@media (max-width:480px) {
  .order-tools { display:grid; grid-template-columns:minmax(0,1fr) auto; }
  .order-search { grid-column:1/-1; }
}

@media (prefers-reduced-motion:reduce) {
  .ledger-expand svg { transition:none; }
}
@media (pointer:coarse) {
  .strip-id button, .income-report-button { min-height:44px; }
  .strip-id button { min-width:44px; }
}
@media (max-width:430px) {
  .manager-mosaic { grid-template-columns:1fr; }
  .focus-metrics { grid-template-columns:1fr; }
  .manager-focus-panel { min-height:590px; }
}
@media (prefers-reduced-motion:reduce) {
  *,*::before,*::after { transition-duration:.01ms!important; }
}
.order-search input::placeholder { font-size: 12px; }
</style>

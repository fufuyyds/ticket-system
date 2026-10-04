<template>
  <section class="cpp-business-page" :class="`cpp-${pageKind}-page`">
    <header class="page-title section-page-title cpp-page-title" :class="[`cpp-${pageKind}-title`, `${pageKind}-title`]">
      <div>
        <p class="eyebrow">{{ pageMeta.eyebrow }}</p>
        <div class="cpp-title-line">
          <h1>{{ pageMeta.title }}</h1>
          <BusinessSwitch />
          <span class="cpp-freshness" :class="{ error }"><i></i>{{ error || (loading ? pageMeta.loading : pageMeta.synced) }}</span>
        </div>
        <p v-if="pageMeta.copy" class="cpp-title-copy">{{ pageMeta.copy }}</p>
      </div>
      <div class="title-actions">
        <button class="btn cpp-refresh-btn" type="button" :disabled="loading" @click="load">
          <svg :class="{ spinning: loading }" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/></svg>
          {{ loading ? '刷新中…' : (pageKind === 'revenue' ? '刷新收益' : '刷新') }}
        </button>
        <button v-if="pageKind === 'console'" class="btn" type="button" :class="{ 'panel-active': pushOpen }" @click="pushOpen = !pushOpen">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg>推送
        </button>
        <button v-if="pageKind === 'console'" class="btn primary" type="button" @click="openPortal">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>创建申请
        </button>
        <button v-if="pageKind === 'accounts'" class="btn primary" type="button" :class="{ 'panel-active': cppLoginOpen }" @click="openCppLogin($event.currentTarget)">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>登录 CPP 账号
        </button>
        <button v-if="pageKind === 'audit'" class="btn" type="button" :disabled="!selectedAuditCampaign" @click="exportAudit">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m0 0 4-4m-4 4-4-4M5 19h14"/></svg>导出当前活动
        </button>
      </div>
    </header>

    <template v-if="pageKind === 'console'">
      <section class="cpp-console-workspace">
        <section class="cpp-dashboard-top" aria-label="CPP 抢票申请控制区">
          <aside class="card task-view-card" aria-label="任务视图">
            <div class="task-view-head"><h2>任务视图</h2><span>{{ taskCounts.all }}</span></div>
            <div class="task-view-grid">
              <button v-for="view in taskViews" :key="view.value" type="button" :class="{ active: taskFilter === view.value }" @click="taskFilter = view.value">
                <span class="task-view-icon" v-html="view.icon"></span><strong>{{ view.label }}</strong><b>{{ taskCounts[view.value] }}</b>
              </button>
            </div>
          </aside>

          <div class="campaign-control-grid">
            <article class="card campaign-spotlight" aria-labelledby="cpp-active-campaign-title">
              <div class="campaign-copy">
                <span class="campaign-kicker"><i></i>{{ selectedCampaignKey === 'all' ? 'ALL CAMPAIGNS' : 'CURRENT CAMPAIGN' }}</span>
                <h2 id="cpp-active-campaign-title">{{ selectedCampaign?.name || '全部抢票活动' }}</h2>
                <p><span>{{ selectedCampaign?.deadlineLabel || `共 ${campaigns.length} 个活动 · ${allSaleWindowCount} 个开抢批次` }}</span><span>{{ selectedCampaign?.sessions || allSessionCount }} 个场次 · {{ selectedCampaign?.tickets || totalTickets }} 张票</span></p>
              </div>
              <div class="campaign-countdown">
                <small>活动总览</small><strong>{{ selectedCampaignKey === 'all' ? '已汇总' : campaignState(selectedCampaign) }}</strong>
                <span><i></i>CPP {{ data.program.active_sessions || 0 }} / {{ data.accounts.length }} 就绪</span>
              </div>
              <div class="campaign-overview-metrics" aria-label="活动数据概览"><span><b>{{ selectedCampaign?.applications ?? consoleTasks.length }}</b><small>申请</small></span><span><b>{{ selectedCampaign?.successes ?? taskCounts.success }}</b><small>成功</small></span><span><b>{{ selectedCampaign?.tickets ?? totalTickets }}</b><small>张票</small></span></div>
            </article>

            <article class="card request-control-card">
              <div class="request-control-primary">
                <div class="request-control-title">
                  <span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/><path d="M19 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h8"/></svg></span>
                  <div><div><h2>抢票申请</h2><b>{{ filteredTasks.length }}</b></div><small>{{ taskViewLabel }} · 按提交时间排序</small></div>
                </div>
                <label class="campaign-scope-control" for="cpp-campaign-scope-select"><span class="campaign-scope-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v5a2 2 0 0 0 0 4v5H5v-5a2 2 0 0 0 0-4z"/><path d="M12 7v2M12 15v2"/></svg></span><span class="campaign-scope-label">活动范围</span><UiSelect id="cpp-campaign-scope-select" v-model="selectedCampaignKey" :options="campaignSelectOptions" aria-label="选择 CPP 活动" search-placeholder="搜索活动" /></label>
                <div class="instance-control-layout redesigned-control-layout">
                  <div class="instance-control-main">
                    <div v-if="canViewTeam" class="instance-filter-bar instance-owner-filter">
                      <label class="instance-filter-title" for="cpp-owner-select">查看代理申请</label>
                      <label class="instance-request-search" for="cpp-request-search"><span class="sr-only">搜索 CPP 申请</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input id="cpp-request-search" v-model.trim="taskSearch" type="search" autocomplete="off" placeholder="搜索任务、活动、手机号" /></label>
                      <UiSelect id="cpp-owner-select" v-model="ownerFilter" :options="ownerSelectOptions" aria-label="选择代理查看 CPP 申请" search-placeholder="搜索代理" />
                      <span class="instance-filter-summary console-filter-summary" role="status" aria-live="polite">{{ filteredTasks.length }} 条申请</span>
                    </div>
                    <div v-else class="instance-filter-bar instance-search-only">
                      <label class="instance-filter-title" for="cpp-request-search">搜索申请</label>
                      <label class="instance-request-search" for="cpp-request-search"><span class="sr-only">搜索 CPP 申请</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input id="cpp-request-search" v-model.trim="taskSearch" type="search" autocomplete="off" placeholder="搜索任务、活动、手机号" /></label>
                      <span class="instance-filter-summary console-filter-summary" role="status" aria-live="polite">{{ filteredTasks.length }} 条申请</span>
                    </div>
                  </div>
                  <div class="instance-tools"><button type="button" class="console-bulk-btn approve" :disabled="Boolean(bulkAction)" :aria-busy="bulkAction === 'approve'" @click="approveAll"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>{{ bulkApproveLabel }}</button><button type="button" class="console-bulk-btn release" :disabled="Boolean(bulkAction)" :aria-busy="bulkAction === 'release'" @click="stopAll"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9M7.1 5.6a8 8 0 1 0 9.8 0"/></svg>{{ bulkAction === 'release' ? '正在一键释放…' : '一键释放' }}</button></div>
                </div>
              </div>
            </article>
          </div>
        </section>

        <article class="card cpp-instances-panel">
          <div v-if="!filteredTasks.length" class="cpp-empty"><strong>暂无符合条件的 CPP 抢票申请</strong><span>用户在 CPP 用户端登录并提交后，申请会显示在这里。</span></div>
          <div v-else class="cpp-task-grid">
            <article v-for="task in pagedTasks" :key="task.task_id" class="cpp-task-card instance-card" :class="{ active: selectedTaskId === task.task_id, ended: isEnded(task) }">
              <div class="cpp-task-head instance-card-head"><div class="instance-card-identity"><b :title="task.task_id">{{ task.task_id }}</b><small>{{ taskSubtext(task) }}</small></div><mark class="state" :class="statusClass(task.status)">{{ statusText(task.status) }}</mark></div>
              <dl class="cpp-task-meta instance-meta">
                <div><dt>所属代理</dt><dd>{{ task.owner_admin_name || '已删除管理员' }}</dd></div>
                <div><dt>抢票工具</dt><dd><span class="program-badge">cppticket 1.0.9</span></dd></div>
                <div class="instance-meta-single"><dt>抢票账号</dt><dd :title="cppTaskAccountName(task, data.accounts)">{{ cppTaskAccountName(task, data.accounts) }}</dd></div>
                <div class="instance-meta-multiline instance-meta-target"><dt>目标票务</dt><dd :title="cppTaskTarget(task)">{{ cppTaskTarget(task) }}</dd></div>
                <div class="instance-meta-single"><dt>开票时间</dt><dd :title="cppTaskSaleTime(task.sale_time)">{{ cppTaskSaleTime(task.sale_time) }}</dd></div>
                <div class="instance-meta-multiline instance-meta-buyers"><dt>购买人</dt><dd :title="cppTaskBuyerText(task, data.accounts)">{{ cppTaskBuyerText(task, data.accounts) }}</dd></div>
                <div class="instance-meta-single"><dt>闲鱼订单</dt><dd :title="task.xianyu_order_id || '—'">{{ task.xianyu_order_id || '—' }}</dd></div>
              </dl>
              <div class="cpp-card-actions card-actions">
                <button v-if="canApprove(task)" class="btn btn-dark" type="button" :disabled="actionBusy[task.task_id]" @click="act(task, 'approve')">{{ actionBusy[task.task_id] ? '处理中…' : '通过' }}</button>
                <button v-if="canRedispatch(task)" class="btn btn-dark" type="button" :disabled="actionBusy[task.task_id]" @click="act(task, 'start')">重新派发</button>
                <button v-if="canReject(task)" class="btn" type="button" :disabled="actionBusy[task.task_id]" @click="act(task, 'reject')">拒绝</button>
                <button v-if="canPowerCloudInstance(task)" class="btn" :class="{ 'btn-dark': isCloudInstanceStopped(task) }" type="button" :disabled="actionBusy[task.task_id] || isCloudPowerTransitioning(task)" @click="act(task, isCloudInstanceStopped(task) ? 'start_instance' : 'stop_instance')">{{ cloudPowerButtonLabel(task) }}</button>
                <button v-if="!canApprove(task) && task.worker_id" class="btn" type="button" @click="selectTask(task)">{{ selectedTaskId === task.task_id ? '显示中' : '日志' }}</button>
                <button v-if="canReleaseCloud(task)" class="btn btn-danger" type="button" :disabled="actionBusy[task.task_id]" @click="act(task, 'release')">{{ actionBusy[task.task_id] === 'release' ? '正在终止…' : '释放云服务器' }}</button>
                <button v-if="canDeleteCppTaskRecord(task)" class="btn btn-danger" type="button" :disabled="actionBusy[task.task_id]" :aria-busy="actionBusy[task.task_id] === 'delete'" @click="deleteCppTaskRecord(task)">{{ actionBusy[task.task_id] === 'delete' ? '正在删除…' : task.status === 'provision_failed' ? '删除' : '删除记录' }}</button>
              </div>
            </article>
          </div>
          <footer v-if="filteredTasks.length > taskPageSize" class="cpp-pagination"><span>共 <b>{{ filteredTasks.length }}</b> 条 · 当前 {{ taskPageStart }}–{{ taskPageEnd }}</span><nav><button type="button" aria-label="上一页" :disabled="taskPage <= 1" @click="taskPage--"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><span>第 <b>{{ taskPage }}</b> / {{ taskPageCount }} 页</span><button type="button" aria-label="下一页" :disabled="taskPage >= taskPageCount" @click="taskPage++"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer>
        </article>

        <aside class="card cpp-live-log-panel">
          <div class="panel-head compact"><div><h2>实时日志</h2></div><span class="tag tag-running">{{ selectedTaskId ? '实时订阅' : '未选择' }}</span></div>
          <pre class="cpp-live-log" role="log" aria-live="polite">{{ logText }}</pre>
          <div class="log-toolbar"><label><input v-model="logAutoScroll" type="checkbox" /> 自动滚动</label><button class="btn small" type="button" :disabled="!selectedTaskId" @click="localLogs = []">清空</button></div>
        </aside>
      </section>
    </template>

    <template v-else-if="pageKind === 'accounts'">
      <section class="cpp-directory-layout">
        <aside class="card cpp-directory activity-directory" aria-label="CPP 活动分类">
          <div class="directory-head directory-side-head"><div><p class="eyebrow">Campaigns</p><h2>活动分类</h2></div><span>{{ cppAccountActivities.length }}</span></div>
          <nav class="directory-list cpp-activity-list activity-list">
            <button class="activity-root" type="button" :class="{ active: accountCampaign === allCppAccountsActivity.key }" :aria-pressed="accountCampaign === allCppAccountsActivity.key" @click="selectStandaloneCppActivity(allCppAccountsActivity.key)"><span class="activity-icon all"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ allCppAccountsActivity.label }}</strong><small>{{ allCppAccountsActivity.note }}</small></span><b>{{ allCppAccountsActivity.count }}</b></button>
            <div v-for="activity in cppAccountActivities" :key="activity.key" class="activity-tree">
              <div class="activity-tree-row" :class="{ childActive: accountCampaign.startsWith(`${activity.key}:`) }">
                <button class="activity-main" type="button" :class="{ active: accountCampaign === activity.key }" :aria-pressed="accountCampaign === activity.key" @click="selectCppActivity(activity)"><span class="activity-icon" :class="activity.tone"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ activity.label }}</strong><small>{{ activity.note }}</small></span><b>{{ activity.count }}</b></button>
                <button class="activity-expand" type="button" :aria-expanded="isCppActivityExpanded(activity.key)" :aria-label="`${isCppActivityExpanded(activity.key) ? '收起' : '展开'} ${activity.label} 的开抢时间`" @click="toggleCppActivityExpanded(activity.key)"><svg :class="{ expanded: isCppActivityExpanded(activity.key) }" viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"/></svg></button>
              </div>
              <div v-show="isCppActivityExpanded(activity.key)" class="activity-batches"><button v-for="batch in activity.batches" :key="batch.key" type="button" :class="{ active: accountCampaign === batch.key }" :aria-pressed="accountCampaign === batch.key" @click="selectCppActivityBatch(activity, batch)"><span class="batch-dot"></span><span><strong>{{ batch.label }}</strong><small>开抢批次</small></span><b>{{ batch.count }}</b></button></div>
            </div>
            <button class="activity-root" type="button" :class="{ active: accountCampaign === unassignedCppActivity.key }" :aria-pressed="accountCampaign === unassignedCppActivity.key" @click="selectStandaloneCppActivity(unassignedCppActivity.key)"><span class="activity-icon muted"><svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span class="activity-copy"><strong>{{ unassignedCppActivity.label }}</strong><small>{{ unassignedCppActivity.note }}</small></span><b>{{ unassignedCppActivity.count }}</b></button>
          </nav>
        </aside>
        <article class="card cpp-account-main account-main">
          <div class="account-main-head"><div class="activity-summary activity-summary-copy"><span class="summary-icon activity-summary-icon" :class="selectedCppAccountActivity?.tone"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/></svg></span><span><p class="eyebrow">{{ selectedCppAccountActivity?.code || 'Account directory' }}</p><h2>{{ accountCampaignName }}</h2></span></div><div class="account-kpis" aria-label="当前活动账号统计"><span><strong>{{ activityAccounts.length }}</strong><small>账号</small></span><span><strong>{{ onlineAccountCount }}</strong><small>有效</small></span><span><strong>{{ accountBuyerCount }}</strong><small>购买人</small></span></div></div>
          <div class="account-toolbar"><label v-if="canViewTeam" class="owner-compact-filter"><span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M3.5 19a5.5 5.5 0 0 1 11 0M16 8h5M18.5 5.5v5"/></svg>代理</span><UiSelect v-model="accountOwnerFilter" :options="accountOwnerSelectOptions" aria-label="选择代理查看其名下 CPP 账号" search-placeholder="搜索代理" /></label><label class="account-search cpp-search"><span class="sr-only">搜索 CPP 账号</span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input v-model.trim="accountSearch" type="search" autocomplete="off" placeholder="搜索账号、手机号、购买人" /></label><div class="status-filter" role="group" aria-label="登录状态筛选"><button v-for="item in accountStatusOptions" :key="item.value" type="button" :class="{ active: accountStatus === item.value }" @click="accountStatus = item.value">{{ item.label }}</button></div><label class="page-size"><span>每页</span><UiSelect v-model="accountPageSize" :options="accountPageSizeOptions" aria-label="选择每页账号数量" :searchable="false" /></label></div>
          <div v-if="!pagedAccounts.length" class="cpp-empty"><strong>暂无符合条件的 CPP 账号</strong><span>账号从 CPP 用户端登录后会显示在这里。</span></div>
          <div v-else class="cpp-account-table"><div class="account-row table-head"><span>账号</span><span>状态</span><span>手机号</span><span>购买人</span><span>账号归属</span><span>操作</span></div><div v-for="account in pagedAccounts" :key="account.account_id" class="account-row"><span class="account-name"><b>{{ account.display_name }}</b><small>{{ account.account_id }}</small></span><mark class="state account-state" :class="account.status === 'online' ? 'running' : 'stopped'" :title="account.status === 'online' ? 'CPP 登录有效' : 'CPP 登录失效'"><i></i>{{ account.status === 'online' ? '有效' : '失效' }}</mark><span><b>{{ maskPhone(account.phone) }}</b></span><span class="buyer-cell"><span v-if="account.buyers?.length" class="cpp-buyer-list"><b v-for="buyer in account.buyers" :key="buyer.id || buyer.name" :title="buyer.name">{{ buyer.name }}</b></span><b v-else>未获取</b></span><span class="owner-cell"><b>{{ account.owner_admin_name || '已删除管理员' }}</b><small>{{ accountActivityText(account) }}</small></span><span class="row-actions"><button class="btn icon-action refresh-action" :class="{ loading: accountActionBusy[account.account_id] === 'refresh' }" type="button" title="刷新账号" :aria-label="`刷新 ${account.display_name}`" @click="refreshCppAccount(account)" :disabled="!canManageCppAccount(account) || Boolean(accountActionBusy[account.account_id])"><svg viewBox="0 0 24 24"><path d="M20 11a8 8 0 1 0-2.34 5.66"/><path d="M20 5v6h-6"/></svg></button><button class="btn icon-action delete-action" type="button" title="删除账号" :aria-label="`删除账号 ${account.display_name}`" @click="deleteCppAccount(account)" :disabled="!canManageCppAccount(account) || Boolean(accountActionBusy[account.account_id])"><svg viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg></button></span></div></div>
          <footer v-if="filteredAccounts.length" class="cpp-pagination"><span>共 <b>{{ filteredAccounts.length }}</b> 个账号 · 当前 {{ accountPageStart }}–{{ accountPageEnd }}</span><nav><button type="button" aria-label="上一页" :disabled="accountPage <= 1" @click="accountPage--"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m15 18-6-6 6-6"/></svg></button><span>第 <b>{{ accountPage }}</b> / {{ accountPageCount }} 页</span><button type="button" aria-label="下一页" :disabled="accountPage >= accountPageCount" @click="accountPage++"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer>
        </article>
      </section>
    </template>

    <template v-else-if="pageKind === 'audit'">
      <div v-if="selectedAuditCampaign" class="cpp-audit-review">
        <section class="cpp-audit-analytics-grid" aria-label="当前 CPP 活动成功订单分析">
          <article class="card cpp-order-time-panel">
            <div class="cpp-audit-analytics-head">
              <div><p class="eyebrow">Order time window</p><h2>成功订单下单时间分布</h2><p>{{ auditCampaignDateLabel(selectedAuditCampaign) }} · {{ selectedAuditCampaign.saleWindows }} 次开抢 · 全部真实成功订单</p></div>
              <div class="cpp-audit-peak"><small>当前窗口峰值</small><b>{{ auditChartPeak.label }} · {{ auditChartPeak.value }} 单</b></div>
            </div>
            <div class="cpp-audit-time-filter">
              <div class="cpp-audit-time-modes" role="group" aria-label="下单时间显示范围">
                <button v-for="mode in auditTimeModes" :key="mode.value" type="button" :class="{ active: auditTimeMode === mode.value }" @click="auditTimeMode = mode.value">{{ mode.label }}</button>
              </div>
              <div v-if="auditTimeMode === 'minute'" class="cpp-audit-time-fields"><AuditTimeSelect v-model="auditMinute" :options="auditMinuteOptions" aria-label="选择下单分钟" /></div>
              <div v-else-if="auditTimeMode === 'range'" class="cpp-audit-time-fields range"><AuditTimeSelect v-model="auditRangeStart" :options="auditMinuteOptions" aria-label="选择下单起始时间" /><i></i><AuditTimeSelect v-model="auditRangeEnd" :options="auditRangeEndOptions" aria-label="选择下单结束时间" /></div>
              <p>{{ auditTimeModeText }}</p>
            </div>
            <div class="cpp-audit-chart-meta"><span><i></i>成功订单数</span><strong>当前窗口 {{ auditOrderTimeWindow.total }} 笔</strong><small>显示粒度：{{ auditOrderTimeWindow.granularity }}</small></div>
            <div class="cpp-audit-line-wrap">
              <svg class="cpp-audit-line-chart" viewBox="0 0 1000 300" role="img" aria-label="CPP 成功订单下单时间分布折线图">
                <defs><linearGradient id="cppAuditAreaGradient" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5d83ef" stop-opacity=".62"/><stop offset="1" stop-color="#edf4ff" stop-opacity=".04"/></linearGradient></defs>
                <template v-if="!auditOrderChart.empty">
                  <g v-for="grid in auditOrderChart.grids" :key="grid.y"><line class="grid-line" x1="54" x2="982" :y1="grid.y" :y2="grid.y"/><text class="axis-label" x="44" :y="grid.y + 3" text-anchor="end">{{ chartAxisValue(grid.value) }}</text></g>
                  <line class="axis-line" x1="54" x2="982" :y1="auditOrderChart.baseline" :y2="auditOrderChart.baseline"/>
                  <g v-for="gap in auditOrderChart.gaps" :key="`gap-${gap.x}`"><rect class="break-bg" :x="gap.x - 24" y="26" width="48" height="224" rx="8"/><line class="break-slash" :x1="gap.x - 9" :x2="gap.x - 1" y1="239" y2="256"/><line class="break-slash" :x1="gap.x + 2" :x2="gap.x + 10" y1="239" y2="256"/><text class="break-label" :x="gap.x" y="280">{{ gap.gap }}</text></g>
                  <g v-for="(series, index) in auditOrderChart.series" :key="`series-${index}`"><path class="chart-area" :d="series.area"/><path class="chart-series" :d="series.path"/></g>
                  <text v-for="label in auditOrderChart.labels" :key="label.value" class="x-label" :x="label.x" y="275" text-anchor="middle">{{ label.axisLabel }}</text>
                  <g v-for="point in auditOrderChart.points" :key="point.value"><circle class="chart-point" :cx="point.x" :cy="point.y" r="5.5"/></g>
                  <text v-for="point in auditOrderChart.points.filter(item => item.peak)" :key="`peak-${point.value}`" class="value-label" :x="point.x" :y="point.y - 13">{{ point.orders }}</text>
                </template>
                <template v-else><line class="axis-line" x1="54" x2="982" y1="250" y2="250"/><rect class="empty-chart-bg" x="245" y="72" width="510" height="110" rx="18"/><text class="empty-chart-title" x="500" y="116">所选时间没有成功订单</text><text class="empty-chart-copy" x="500" y="145">可选择其他分钟或时间段继续查看</text></template>
              </svg>
            </div>
            <div class="cpp-audit-chart-summary"><span><i></i>有下单时间 <b>{{ auditOrderTimeWindow.total }}</b> 单</span><span><i></i>峰值 <b>{{ auditOrderChart.peak?.orders || 0 }}</b> 单</span></div>
          </article>

          <aside class="cpp-audit-analytics-side">
            <section class="cpp-audit-metric-mosaic">
              <article class="cpp-audit-kpi success"><span class="metric-icon teal"><svg viewBox="0 0 24 24"><path d="m5 12 4 4L19 6"/></svg></span><div><small>成功订单</small><strong>{{ selectedAuditCampaign.successes }}</strong><p>{{ auditSuccessRate }}% / 实际启动</p></div></article>
              <article class="cpp-audit-kpi"><span class="metric-icon blue"><svg viewBox="0 0 24 24"><path d="M5 5h14v14H5zM9 9h6M9 13h4"/></svg></span><div><small>总抢票申请</small><strong>{{ selectedAuditCampaign.applications }}</strong><p>用户端 {{ selectedAuditCampaign.userApplications }} · 管理端 {{ selectedAuditCampaign.adminApplications }}</p></div></article>
              <article class="cpp-audit-kpi"><span class="metric-icon violet"><svg viewBox="0 0 24 24"><path d="m8 5 11 7-11 7Z"/></svg></span><div><small>实际启动</small><strong>{{ selectedAuditCampaign.started }}</strong><p>{{ selectedAuditCampaign.activeAccounts }} 个 CPP 账号</p></div></article>
            </section>
            <article class="card cpp-audit-breakdown">
              <div class="cpp-audit-breakdown-head"><div><p class="eyebrow">Order breakdown</p><h2>成功订单构成</h2></div><div class="cpp-audit-breakdown-tabs"><button type="button" :class="{ active: auditBreakdownDimension === 'sessions' }" @click="auditBreakdownDimension = 'sessions'">订单场次</button><button type="button" :class="{ active: auditBreakdownDimension === 'tickets' }" @click="auditBreakdownDimension = 'tickets'">订单票档</button></div></div>
              <p class="cpp-audit-breakdown-note">按{{ auditBreakdownDimension === 'sessions' ? '场次' : '票档' }}查看当前活动成功订单</p>
              <div v-if="auditBreakdownRows.length" class="cpp-audit-breakdown-list"><div v-for="(row,index) in auditBreakdownRows" :key="row.name" class="cpp-audit-breakdown-row"><span>{{ index + 1 }}</span><div><b>{{ row.name }}</b><i><em :style="{ width: `${row.percent}%` }"></em></i></div><strong>{{ row.count }} 单</strong><small>{{ row.percent.toFixed(1) }}%</small></div></div>
              <div v-else class="cpp-audit-breakdown-empty">暂无成功订单构成数据</div>
            </article>
          </aside>
        </section>

        <section class="cpp-audit-workspace-v2">
          <aside class="card cpp-audit-campaign-panel">
            <div class="panel-head compact"><div><p class="eyebrow">Campaigns</p><h2>抢票活动</h2></div><span class="count-badge">{{ auditCampaigns.length }}</span></div>
            <div class="cpp-audit-campaign-list-v2"><button v-for="campaign in auditCampaigns" :key="campaign.key" type="button" :class="{ active: selectedAuditCampaign.key === campaign.key }" @click="auditCampaign = campaign.key"><span><time>{{ auditCampaignDateLabel(campaign) }}</time><mark class="campaign-status" :class="campaign.stateClass">{{ campaign.stateLabel }}</mark></span><strong>{{ campaign.name }}</strong><small>{{ campaign.saleWindows }} 次开抢 · {{ campaign.sessions }} 个场次 · {{ campaign.ticketTypes }} 个票档</small><em><span><b>{{ campaign.applications }}</b> 申请</span><span><b>{{ campaign.successes }}</b> 成功</span><span><b>{{ campaign.tickets }}</b> 张票</span></em></button></div>
          </aside>

          <main class="cpp-audit-detail-v2">
            <section class="card cpp-audit-campaign-hero"><div><div class="hero-meta"><mark class="campaign-status" :class="selectedAuditCampaign.stateClass">{{ selectedAuditCampaign.stateLabel }}</mark><span>{{ auditCampaignDateLabel(selectedAuditCampaign) }}</span><span>项目 #{{ selectedAuditCampaign.eventId }}</span></div><h2>{{ selectedAuditCampaign.name }}</h2><p>{{ selectedAuditCampaign.saleWindows }} 次开抢 · {{ selectedAuditCampaign.sessions }} 个场次 · {{ selectedAuditCampaign.ticketTypes }} 个票档</p></div><div class="cpp-audit-comparison" :class="auditConclusion.tone"><span>本次结论</span><strong>{{ auditConclusion.title }}</strong><small>{{ auditConclusion.note }}</small></div></section>

            <section class="card cpp-audit-lifecycle"><div class="panel-head cpp-audit-section-head"><div><p class="eyebrow">Actual lifecycle</p><h2>真实执行进度</h2><p>仅统计当前 CPP 活动从申请到成功的真实任务状态。</p></div></div><div class="cpp-audit-lifecycle-grid"><article v-for="stage in auditLifecycle" :key="stage.label" class="cpp-audit-lifecycle-stage" :class="{ success: stage.success }"><span>{{ stage.label }}</span><strong>{{ stage.value }}</strong><small>{{ stage.rate }}%</small><p>{{ stage.note }}</p></article></div></section>

            <section class="card cpp-audit-manager-panel"><div class="panel-head cpp-audit-section-head"><div><p class="eyebrow">Manager performance</p><h2>代理抢票表现</h2><p>按申请归属汇总当前 CPP 活动的申请、启动和成功结果。</p></div></div><div class="cpp-audit-manager-table"><div class="cpp-audit-manager-head"><span>代理</span><span>总申请</span><span>已启动</span><span>已结束执行</span><span>成功订单</span><span>成功票数</span><span>成功率</span></div><div v-for="manager in auditManagerRows" :key="manager.id" class="cpp-audit-manager-row"><span class="manager-name"><i :style="{ background: manager.color }">{{ manager.initial }}</i><span><b>{{ manager.name }}</b><small>排名 #{{ manager.rank }}</small></span></span><span><b>{{ manager.applications }}</b><small>总申请</small></span><span><b>{{ manager.started }}</b><small>已启动</small></span><span><b>{{ manager.finished }}</b><small>人工终止 {{ manager.terminated }}</small></span><span><b>{{ manager.successes }}</b><small>成功订单</small></span><span><b>{{ manager.tickets }}</b><small>成功票数</small></span><span class="manager-rate"><b>{{ manager.rate }}%</b><i><em :style="{ width: `${manager.rate}%` }"></em></i></span></div></div></section>

            <section class="card cpp-audit-orders-panel"><div class="panel-head cpp-audit-orders-head"><div><p class="eyebrow">Success orders</p><h2>成功订单明细 <span class="count-badge">{{ filteredAuditOrders.length }}</span></h2><p>{{ auditCampaignDateLabel(selectedAuditCampaign) }} · 全部代理</p></div><label class="cpp-search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg><input v-model.trim="auditSearch" type="search" placeholder="搜索闲鱼订单号" /></label></div><div v-if="!pagedAuditOrders.length" class="cpp-empty"><strong>暂无成功订单</strong><span>cppticket 确认成功后会显示在这里。</span></div><div v-else class="cpp-audit-orders-table"><table><thead><tr><th>订单号 / 实际状态</th><th>归属代理</th><th>账号 / 购买人</th><th>场次与票档</th><th>张数</th><th>金额</th><th>下单时间</th></tr></thead><tbody><tr v-for="task in pagedAuditOrders" :key="task.task_id"><td><span class="order-main"><b>{{ task.order_id || task.task_id }}</b><small class="order-status completed"><i></i>已支付</small></span></td><td><span class="owner-chip">{{ task.owner_admin_name || '已删除管理员' }}</span></td><td><span class="cell-stack"><b>{{ maskPhone(task.phone) }}</b><small>{{ cppTaskBuyerText(task, data.accounts) }}</small></span></td><td><span class="cell-stack"><b>{{ task.session_name || '未命名场次' }}</b><small>{{ task.ticket_name || '未命名票档' }}</small></span></td><td>{{ task.quantity || 0 }} 张</td><td>{{ money(task.expected_revenue_cents) }}</td><td><span class="cell-stack"><b>{{ formatAuditOrderTime(task.success_at || task.updated_at || task.created_at) }}</b><small>CPP 已确认</small></span></td></tr></tbody></table></div><footer v-if="filteredAuditOrders.length" class="cpp-pagination"><span>共 <b>{{ filteredAuditOrders.length }}</b> 笔成功订单</span><nav><button type="button" aria-label="上一页" :disabled="auditOrderPage <= 1" @click="auditOrderPage--"><svg viewBox="0 0 24 24"><path d="m15 18 6-6-6-6"/></svg></button><span>第 <b>{{ auditOrderPage }}</b> / {{ auditOrderPageCount }} 页</span><button type="button" aria-label="下一页" :disabled="auditOrderPage >= auditOrderPageCount" @click="auditOrderPage++"><svg viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"/></svg></button></nav></footer></section>
          </main>
        </section>
      </div>
      <section v-else class="card cpp-audit-empty-page"><svg viewBox="0 0 24 24"><path d="M4 19V5M4 19h16M7 15l4-4 3 2 5-6"/></svg><h2>暂无 CPP 抢票活动</h2><p>CPP 用户提交申请后，这里会按活动生成与 B 站一致的复盘视图。</p></section>
    </template>

    <template v-else-if="pageKind === 'revenue'">
      <section v-if="currentCppRevenueCampaign" class="cpp-revenue-workspace-v2">
        <aside class="card cpp-revenue-ledger" aria-label="CPP 活动收益账本">
          <div class="cpp-revenue-ledger-head"><h2>活动收益账本</h2><span>{{ cppRevenueCampaigns.length }}</span></div>
          <div class="cpp-revenue-ledger-list">
            <div v-for="campaign in cppRevenueCampaigns" :key="campaign.key" class="cpp-revenue-ledger-tree">
              <div class="cpp-revenue-ledger-row" :class="{ childActive: campaign.key === currentCppRevenueCampaign.key && revenueSaleWindow !== 'all', expandable: campaign.batches.length > 1 }">
                <button class="cpp-revenue-ledger-campaign" type="button" :class="{ active: campaign.key === currentCppRevenueCampaign.key && revenueSaleWindow === 'all' }" @click="selectCppRevenueCampaign(campaign)"><span class="cpp-revenue-ledger-copy"><strong>{{ campaign.title }}</strong><small>{{ cppRevenueCampaignDate(campaign) }}</small></span><span class="cpp-revenue-ledger-value"><strong>{{ compactMoney(campaign.revenue_cents) }}</strong><small>{{ campaign.orders }} 笔成功订单</small></span></button>
                <button v-if="campaign.batches.length > 1" class="cpp-revenue-ledger-expand" type="button" :aria-expanded="revenueExpandedCampaign === campaign.key" :aria-label="`${revenueExpandedCampaign === campaign.key ? '收起' : '展开'} ${campaign.title} 的开抢时间`" @click="toggleCppRevenueCampaign(campaign.key)"><svg :class="{ expanded: revenueExpandedCampaign === campaign.key }" viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"/></svg></button>
              </div>
              <div v-show="revenueExpandedCampaign === campaign.key" class="cpp-revenue-ledger-batches"><button v-for="batch in campaign.batches" :key="batch.key" type="button" :class="{ active: campaign.key === currentCppRevenueCampaign.key && revenueSaleWindow === batch.key }" @click="selectCppRevenueBatch(campaign,batch)"><span class="batch-dot"></span><span><strong>{{ cppRevenueBatchLabel(batch) }}</strong><small>开抢批次</small></span><span><strong>{{ compactMoney(batch.revenue_cents) }}</strong><small>{{ batch.orders }} 笔</small></span></button></div>
            </div>
          </div>
        </aside>

        <main class="cpp-revenue-main-v2">
          <article class="card cpp-revenue-current-campaign"><div class="cpp-revenue-campaign-copy"><div class="hero-meta"><span class="accounting-state"><i></i>已计入 CPP 收益</span><span>{{ cppRevenueCampaignDate(currentCppRevenueView) }}</span><span v-if="currentCppRevenueCampaign.projectId">项目 #{{ currentCppRevenueCampaign.projectId }}</span></div><h2>{{ currentCppRevenueCampaign.title }}</h2></div><div class="campaign-total"><small>{{ revenueSaleWindow === 'all' ? '活动总收益' : '本批次收益' }}</small><strong>{{ money(currentCppRevenueSummary.revenue_cents) }}</strong><span>{{ currentCppRevenueSummary.orders }} 笔成功票务订单</span></div><div class="campaign-foot"><span><i class="check">✓</i>{{ currentCppRevenueSummary.orders }} 笔成功结果已计入</span><span>{{ currentCppRevenueSummary.tickets }} 张成功票</span><span>{{ cppRevenueManagers.length }} 位参与代理</span><span>平均每笔票务订单 {{ cppRevenueAverage }}</span></div></article>

          <section class="cpp-revenue-analytics-layout" aria-label="CPP 收益统计分析">
            <article class="card cpp-revenue-primary-chart"><div class="chart-head"><div><p class="eyebrow">Revenue by agent</p><h2>{{ revenueScopeName }}代理收益对比</h2><p>点击柱形查看代理在{{ revenueScopeName }}的逐笔订单</p></div><div class="headline-metric"><small>{{ revenueSaleWindow === 'all' ? '活动总收益' : '本批次收益' }}</small><strong>{{ compactMoney(currentCppRevenueSummary.revenue_cents) }}</strong></div></div><div class="cpp-revenue-vertical-chart" :style="{ '--columns': Math.max(cppRevenueManagers.length,1) }"><div class="cpp-revenue-chart-grid"><i></i><i></i><i></i><i></i></div><button v-for="manager in visibleCppRevenueManagers" :key="manager.id" type="button" class="cpp-revenue-column" :class="{ active: manager.id === selectedCppRevenueManager?.id }" :aria-label="`${manager.name}，收益 ${money(manager.revenue_cents)}`" @click="revenueOwner = manager.id"><span>{{ compactMoney(manager.revenue_cents) }}</span><span><i :style="{ height: cppRevenueBarHeight(manager.revenue_cents,cppRevenueManagerMax), background: manager.color }"></i></span><strong>{{ manager.name }}</strong><small>贡献 {{ cppRevenueContribution(manager) }}</small></button><div v-if="!visibleCppRevenueManagers.length" class="cpp-revenue-chart-empty">当前范围暂无可绘制的收益</div></div><footer class="cpp-revenue-chart-legend"><span><i :style="{ background: selectedCppRevenueManager?.color || cppRevenuePalette[0] }"></i>柱形颜色对应代理</span></footer></article>

            <aside class="card cpp-revenue-manager-focus"><div class="cpp-revenue-manager-focus-head"><span class="cpp-revenue-avatar" :style="cppRevenueAvatarStyle(selectedCppRevenueManager)">{{ cppRevenueOwnerInitial(selectedCppRevenueManager) }}</span><div><p class="eyebrow">Selected agent</p><h2>{{ selectedCppRevenueManager?.name || '暂无代理' }}</h2><p>{{ currentCppRevenueCampaign.title }} · 当前{{ revenueSaleWindow === 'all' ? '活动' : '开抢批次' }}数据</p></div><span v-if="selectedCppRevenueManager" class="cpp-revenue-rank">收益排名 #{{ selectedCppRevenueManager.rank }}</span></div><div class="focus-metrics"><article><small>{{ revenueScopeName }}收益</small><strong>{{ money(selectedCppRevenueManager?.revenue_cents) }}</strong><p>贡献 {{ cppRevenueContribution(selectedCppRevenueManager) }}</p></article><article><small>成功票务订单</small><strong>{{ selectedCppRevenueManager?.orders || 0 }}<em> 笔</em></strong><p>{{ selectedCppRevenueManager?.tickets || 0 }} 张票</p></article></div><div class="cpp-revenue-focus-chart-head"><div><p class="eyebrow">Revenue by campaign</p><h3>{{ selectedCppRevenueManager?.name || '代理' }} · 各活动收益</h3></div><span><i :style="{ background: selectedCppRevenueManager?.color || cppRevenuePalette[0] }"></i>{{ selectedCppRevenueManager?.name || '未选择' }}</span></div><div class="cpp-revenue-vertical-chart compact" :style="{ '--columns': Math.max(cppRevenueManagerCampaigns.length,1) }"><div class="cpp-revenue-chart-grid"><i></i><i></i><i></i></div><button v-for="item in cppRevenueManagerCampaigns" :key="item.id" type="button" class="cpp-revenue-column" :class="{ active: item.id === currentCppRevenueCampaign.key }" @click="selectCppRevenueCampaignByKey(item.id)"><span>{{ compactMoney(item.value) }}</span><span><i :style="{ height: cppRevenueBarHeight(item.value,cppRevenueManagerCampaignMax), background: item.color }"></i></span><strong>{{ item.label }}</strong><small>{{ item.orders }} 笔</small></button></div></aside>
          </section>

          <article class="card cpp-revenue-reconciliation"><div class="cpp-revenue-section-head"><div><p class="eyebrow">Agent ledger</p><h2>按代理查看订单收益</h2><p>{{ currentCppRevenueCampaign.title }} · 点选代理后查看{{ revenueScopeName }}的具体订单</p></div><span>当前 {{ cppRevenueManagers.length }} 位代理</span></div><div class="cpp-revenue-manager-mosaic"><button v-for="manager in visibleCppRevenueManagers" :key="manager.id" type="button" :class="{ active: manager.id === selectedCppRevenueManager?.id }" @click="revenueOwner = manager.id"><span class="cpp-revenue-avatar" :style="cppRevenueAvatarStyle(manager)">{{ cppRevenueOwnerInitial(manager) }}</span><span><small>收益排名 #{{ manager.rank }}</small><strong>{{ manager.name }}</strong><em>{{ manager.orders }} 笔成功票务订单</em></span><span><strong>{{ money(manager.revenue_cents) }}</strong><small>贡献 {{ cppRevenueContribution(manager) }}</small></span><i><em :style="{ width: cppRevenueManagerProgress(manager), background: manager.color }"></em></i></button></div>
            <section class="cpp-revenue-orders-section"><div class="cpp-revenue-orders-head"><div class="cpp-revenue-orders-owner"><span class="cpp-revenue-avatar small" :style="cppRevenueAvatarStyle(selectedCppRevenueManager)">{{ cppRevenueOwnerInitial(selectedCppRevenueManager) }}</span><div><h3>{{ selectedCppRevenueManager?.name || '代理' }}的订单明细</h3><p>{{ selectedCppRevenueManager?.tasks.length || 0 }} 笔订单 · 合计 {{ money(selectedCppRevenueManager?.revenue_cents) }}</p></div></div><div class="cpp-revenue-order-tools"><label class="cpp-revenue-order-search"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg><input v-model.trim="revenueSearch" type="search" autocomplete="off" aria-label="搜索订单号或商品"><span v-if="!revenueSearch" class="order-search-hint" aria-hidden="true">搜索订单号或商品</span></label><UiSelect v-model="revenuePriceState" :options="cppRevenuePriceStateOptions" aria-label="筛选金额状态" :searchable="false" /></div></div>
              <div v-if="filteredCppRevenueOrders.length" class="cpp-revenue-order-list" role="table" aria-label="CPP 代理订单收益明细"><div class="cpp-revenue-order-head" role="row"><span>序号</span><span>商品 / 活动</span><span>闲鱼订单号</span><span>成功票务订单</span><span>确认时间</span><span>订单收益</span><span>订单状态</span></div><article v-for="(task,index) in filteredCppRevenueOrders" :key="task.task_id" class="cpp-revenue-order-strip" role="row"><span>{{ String(index + 1).padStart(2,'0') }}</span><span><strong :title="task.event_name">{{ task.event_name }}</strong><small>{{ task.session_name }} · {{ task.ticket_name }} · {{ task.quantity }} 张票</small></span><span><code v-if="task.xianyu_order_id">{{ task.xianyu_order_id }}</code><em v-else>未填写</em></span><span><code>{{ task.order_id || task.task_id }}</code></span><span>{{ formatTime(task.updated_at || task.created_at) }}</span><span><strong>{{ Number(task.expected_revenue_cents || 0) ? money(task.expected_revenue_cents) : '—' }}</strong><em>{{ Number(task.expected_revenue_cents || 0) ? 'CPP' : '待计价' }}</em></span><span class="cpp-revenue-order-status" :class="cppRevenuePriceState(task)"><i></i>{{ cppRevenuePriceLabel(task) }}</span></article></div><div v-else class="cpp-revenue-orders-empty"><b>{{ selectedCppRevenueManager?.tasks.length ? '没有符合筛选条件的订单' : `该代理在${revenueScopeName}暂无成功订单` }}</b><p>{{ selectedCppRevenueManager?.tasks.length ? '请调整搜索词或金额状态。' : '成功订单产生后会自动出现在这里。' }}</p></div>
            </section><footer class="cpp-revenue-reconciliation-foot"><span>收益只汇总当前权限范围内的 CPP 成功任务，不读取 B 站任务</span><strong>当前代理合计 {{ money(selectedCppRevenueManager?.revenue_cents) }}</strong></footer>
          </article>
        </main>
      </section>
      <article v-else class="card cpp-revenue-empty-page"><b>{{ loading ? '正在读取活动与订单' : '暂时没有可统计的 CPP 成功订单' }}</b><p>CPP 任务确认成功后，会自动按活动汇总到这里。</p></article>
    </template>

    <template v-else>
      <section class="management-overview" aria-label="管理入口概览"><article class="card invitation-card"><div class="invitation-copy"><p class="eyebrow">Invitation code</p><h2>CPP 独立用户端</h2><p>提供手机号验证码和手机号密码两种登录方式。</p></div><div class="invitation-value"><small>用户端地址</small><code>/cpp/login.html</code><a class="btn" href="/cpp/login.html" target="_blank" rel="noopener">打开用户端</a></div></article><article class="card runtime-quick-card xianyu-quick-card"><span class="runtime-logo xianyu-logo">CPP</span><div class="runtime-quick-copy xianyu-quick-copy"><small>抢票执行程序</small><strong>cppticket {{ data.program.version || '1.0.9' }}</strong><span>{{ data.program.available ? `文件可用 · ${data.program.active_sessions || 0} 个平台会话` : '执行文件不可用' }}</span></div><mark class="state" :class="data.program.available ? 'running' : 'failed'">{{ data.program.available ? '正常' : '异常' }}</mark></article></section>
      <section class="cpp-management-workspace management-workspace">
        <aside class="card management-ledger">
          <div class="directory-head ledger-head"><div><h2>管理分区</h2></div><span>{{ managementSections.length }}</span></div>
          <nav class="ledger-list"><button v-for="section in managementSections" :key="section.key" type="button" :class="{ active: managementSection === section.key }" :aria-pressed="managementSection === section.key" @click="managementSection = section.key"><span class="management-icon ledger-icon" v-html="section.icon"></span><span class="ledger-copy"><strong>{{ section.label }}</strong><small>{{ section.note }}</small></span><svg class="management-arrow ledger-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></nav>
        </aside>
        <main class="management-main">
          <article v-if="managementSection === 'accounts'" class="card management-panel management-card"><div class="management-panel-head management-head"><div><p class="eyebrow">Administrator directory</p><h2>CPP 账号与归属</h2><p>账号层级、登录状态和所属代理的统一目录。</p></div><span>{{ data.accounts.length }} 个</span></div><div class="manager-list"><button v-for="account in data.accounts" :key="account.account_id" type="button" :class="{ active: selectedManagementAccount === account.account_id }" @click="selectedManagementAccount = account.account_id"><span class="avatar">{{ account.display_name.slice(-2) }}</span><span><b>{{ account.display_name }}</b><small>{{ maskPhone(account.phone) }}</small></span><mark class="state" :class="account.status === 'online' ? 'running' : 'stopped'">{{ account.status === 'online' ? '有效' : '失效' }}</mark><span><small>账号归属</small><b>{{ account.owner_admin_name || '已删除管理员' }}</b></span><svg class="management-arrow manager-row-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg></button></div><div v-if="!data.accounts.length" class="cpp-empty"><strong>暂无 CPP 账号</strong><span>用户登录后会自动归入对应代理。</span></div></article>
          <article v-else-if="managementSection === 'runtime'" class="card management-panel management-card runtime-detail"><div class="management-panel-head management-head"><div><p class="eyebrow">Runtime environment</p><h2>cppticket 执行环境</h2><p>登录直连 ALLCPP 接口，cppticket 仅在任务启动时运行。</p></div><span>1.0.9</span></div><dl><div><dt>程序状态</dt><dd>{{ data.program.available ? '可用' : '不可用' }}</dd></div><div><dt>执行文件</dt><dd>{{ data.program.binary || '未配置' }}</dd></div><div><dt>平台会话</dt><dd>{{ data.program.active_sessions || 0 }}</dd></div><div><dt>独立数据库</dt><dd>config/cpp_business.db</dd></div></dl></article>
          <article v-else class="card management-panel management-card isolation-panel"><div class="management-panel-head management-head"><div><p class="eyebrow">Business isolation</p><h2>CPP 独立业务边界</h2><p>账号、申请、审计和收益均保持独立。</p></div><span>已启用</span></div><div class="isolation-grid"><article><b>独立账号</b><p>手机号登录会话只保存在 CPP 模块。</p></article><article><b>独立申请</b><p>不写入 B 站任务、Worker 或缓存。</p></article><article><b>独立审计</b><p>登录、审核与运行记录单独归档。</p></article><article><b>独立收益</b><p>只汇总 CPP 已确认成功订单。</p></article></div></article>
        </main>
      </section>
    </template>

    <Transition name="cpp-drawer">
      <aside v-if="cppLoginOpen" ref="cppLoginDrawer" class="cpp-drawer cpp-login-drawer" :class="`side-${cppLoginDrawerSide}`" role="complementary" aria-labelledby="cpp-login-title">
        <header>
          <div><p class="eyebrow">Account login</p><h2 id="cpp-login-title">登录 CPP 账号</h2><span>账号将归入当前管理员，登录直接连接 ALLCPP 平台接口。</span></div>
          <button ref="cppLoginCloseButton" class="drawer-close" type="button" aria-label="关闭 CPP 账号登录" :disabled="loginBusy || smsSending" @click="closeCppLogin"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="cpp-drawer-body cpp-login-body">
          <div class="cpp-login-methods" role="group" aria-label="CPP 登录方式">
            <button type="button" :class="{ active: loginMethod === 'password' }" :aria-pressed="loginMethod === 'password'" @click="setLoginMethod('password')">手机号密码</button>
            <button type="button" :class="{ active: loginMethod === 'sms' }" :aria-pressed="loginMethod === 'sms'" @click="setLoginMethod('sms')">手机号验证码</button>
          </div>
          <form class="cpp-login-form" autocomplete="off" @submit.prevent="submitCppLogin">
            <label class="cpp-login-field">
              <span>手机号</span>
              <input ref="cppLoginPhoneInput" v-model.trim="loginForm.phone" name="cpp-account-phone" type="tel" inputmode="numeric" autocomplete="off" data-1p-ignore data-lpignore="true" data-bwignore maxlength="13" placeholder="请输入 11 位手机号" :disabled="loginBusy || smsSending" required>
              <small>使用该账号在 CPP 平台绑定的手机号。</small>
            </label>
            <label v-if="loginMethod === 'password'" class="cpp-login-field">
              <span>密码</span>
              <span class="cpp-password-input">
                <input ref="cppLoginPasswordInput" v-model="loginForm.password" name="cpp-account-password" :type="passwordVisible ? 'text' : 'password'" autocomplete="new-password" data-1p-ignore data-lpignore="true" data-bwignore placeholder="请输入 CPP 账号密码" :disabled="loginBusy" required>
                <button type="button" :aria-label="passwordVisible ? '隐藏密码' : '显示密码'" :disabled="loginBusy" @click="passwordVisible = !passwordVisible"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/></svg></button>
              </span>
            </label>
            <label v-else class="cpp-login-field">
              <span>短信验证码</span>
              <span class="cpp-code-input">
                <input ref="cppLoginCodeInput" v-model.trim="loginForm.code" name="cpp-account-sms-code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="8" placeholder="请输入验证码" :disabled="loginBusy" required>
                <button type="button" :disabled="smsSending || loginBusy || smsCountdown > 0 || !validLoginPhone" @click="sendCppSms">{{ smsSending ? '发送中…' : (smsCountdown > 0 ? `${smsCountdown}s 后重发` : '获取验证码') }}</button>
              </span>
              <small>{{ smsChallengeId ? '验证码已发送，请在 5 分钟内完成登录。' : '验证码将由 CPP 平台发送到该手机号。' }}</small>
            </label>
            <p v-if="loginMessage" class="cpp-login-message" :class="loginMessageType" :role="loginMessageType === 'error' ? 'alert' : 'status'" aria-live="polite">{{ loginMessage }}</p>
            <div class="cpp-login-actions">
              <button class="btn" type="button" :disabled="loginBusy || smsSending" @click="closeCppLogin">取消</button>
              <button class="btn primary" type="submit" :disabled="!canSubmitCppLogin || loginBusy || smsSending">{{ loginBusy ? '登录中…' : '确认登录' }}</button>
            </div>
          </form>
        </div>
      </aside>
    </Transition>

    <Transition name="cpp-drawer"><aside v-if="drawer.open" class="cpp-drawer" role="complementary" aria-labelledby="cpp-drawer-title"><header><div><p class="eyebrow">{{ drawer.eyebrow }}</p><h2 id="cpp-drawer-title">{{ drawer.title }}</h2><span>{{ drawer.copy }}</span></div><button class="drawer-close" type="button" aria-label="关闭详情" @click="drawer.open = false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></header><div class="cpp-drawer-body"><pre v-if="drawer.kind === 'logs'">{{ drawer.lines.join('\n') || '当前没有进程输出' }}</pre><div v-else class="drawer-task-list"><article v-for="task in drawer.tasks" :key="task.task_id"><div><b>{{ task.event_name }}</b><span>{{ task.session_name }} · {{ task.ticket_name }}</span></div><mark class="state" :class="statusClass(task.status)">{{ statusText(task.status) }}</mark></article><p v-if="!drawer.tasks.length">暂无申请</p></div></div></aside></Transition>

    <Transition name="cpp-drawer"><aside v-if="pushOpen" class="cpp-drawer" role="complementary" aria-labelledby="cpp-push-title"><header><div><p class="eyebrow">Push center</p><h2 id="cpp-push-title">CPP 推送设置</h2><span>此处仅保存 CPP 业务的推送偏好，不读取 B 站配置。</span></div><button class="drawer-close" type="button" aria-label="关闭推送设置" @click="pushOpen = false"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button></header><div class="cpp-drawer-body push-options"><label v-for="option in pushOptions" :key="option.key"><input v-model="option.enabled" type="checkbox" /><span><b>{{ option.label }}</b><small>{{ option.note }}</small></span></label><button class="btn primary" type="button" @click="savePushOptions">保存 CPP 推送偏好</button><p v-if="pushMessage" class="form-msg ok">{{ pushMessage }}</p></div></aside></Transition>
  </section>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api.js'
import { useSchedulerStore } from '../stores/scheduler.js'
import { buildAccountActivityDirectory } from '../accountActivityDirectory.js'
import { useAdminAuth } from '../auth.js'
import { cppTaskAccountName, cppTaskBuyerText, cppTaskSaleTime, cppTaskTarget } from '../cppTaskDisplay.js'
import { shouldDismissCppTaskAfterAction, visibleCppConsoleTasks } from '../cppTaskVisibility.js'
import { cleanCppLogLines } from '../cppTerminalLog.js'
import { BULK_APPROVAL_CONCURRENCY, runWithConcurrency } from '../concurrency.js'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'
import { mergeOwnerDirectory, ownerRoleText } from '../ownerDirectory.js'
import { buildOrderLineChart, buildOrderTimeOptions, buildOrderTimeWindow } from '../auditOrderAnalytics.js'
import { taskCardSubtext } from '../taskCardHeader.js'
import { confirmAction, showNotice } from '../uiDialog.js'
import AuditTimeSelect from './AuditTimeSelect.vue'
import BusinessSwitch from './BusinessSwitch.vue'
import UiSelect from './UiSelect.vue'

const route = useRoute()
const auth = useAdminAuth()
const store = useSchedulerStore()
const canViewTeam = auth.canViewTeam
const isSuperAdmin = auth.isSuperAdmin
// cppticket 以回车覆盖同一行倒计时；日志面板需要独立于业务快照按秒拉取。
const CPP_LOG_REFRESH_MS = 1000
const loading = ref(!store.cppLoaded), error = ref(''), bulkAction = ref(''), bulkCompleted = ref(0), bulkTotal = ref(0), pushOpen = ref(false), pushMessage = ref('')
const data = reactive({ ...store.cppSnapshot })
const cppOwnerDirectory = ref([])
const actionBusy = reactive({})
const accountActionBusy = reactive({})
const taskFilter = ref('all'), taskSearch = ref(''), selectedCampaignKey = ref('all'), ownerFilter = ref('all')
const selectedTaskId = ref(''), localLogs = ref([]), logAutoScroll = ref(true), taskPage = ref(1), taskPageSize = 24
const dismissedCppTaskIds = ref(new Set())
const accountCampaign = ref('all'), expandedAccountActivities = ref(new Set()), accountOwnerFilter = ref('all'), accountSearch = ref(''), accountStatus = ref('all'), accountPage = ref(1), accountPageSize = ref(20)
const auditCampaign = ref(''), auditSearch = ref(''), auditTimeMode = ref('all'), auditMinute = ref(''), auditRangeStart = ref(''), auditRangeEnd = ref(''), auditBreakdownDimension = ref('sessions'), auditOrderPage = ref(1)
const revenueCampaign = ref(''), revenueSaleWindow = ref('all'), revenueExpandedCampaign = ref(''), revenueOwner = ref(''), revenueSearch = ref(''), revenuePriceState = ref('all')
const managementSection = ref('accounts'), selectedManagementAccount = ref('')
const drawer = reactive({ open: false, kind: 'logs', title: '', eyebrow: '', copy: '', lines: [], tasks: [] })
const cppLoginOpen = ref(false), cppLoginDrawerSide = ref('right'), cppLoginDrawer = ref(null), cppLoginCloseButton = ref(null)
const cppLoginPhoneInput = ref(null), cppLoginPasswordInput = ref(null), cppLoginCodeInput = ref(null)
const loginMethod = ref('password'), loginBusy = ref(false), smsSending = ref(false), smsCountdown = ref(0)
const smsChallengeId = ref(''), smsChallengePhone = ref(''), passwordVisible = ref(false)
const loginMessage = ref(''), loginMessageType = ref('info')
const loginForm = reactive({ phone: '', password: '', code: '' })
const pushOptions = reactive([
  { key: 'success', label: '抢票成功', note: 'CPP 订单确认成功时提醒', enabled: true },
  { key: 'failed', label: '任务失败', note: 'cppticket 执行异常时提醒', enabled: true },
  { key: 'review', label: '待审核申请', note: '新 CPP 申请进入审核池时提醒', enabled: false },
])
let timer = 0
let cppLogPollTimer = 0
let cppLogRequestSequence = 0
let loadPromise = null
let smsCountdownTimer = 0
let loginSuccessTimer = 0
let cppLoginReturnFocus = null

const pageKind = computed(() => route.path.startsWith('/accounts') ? 'accounts' : route.path.startsWith('/audit') ? 'audit' : route.path.startsWith('/revenue') ? 'revenue' : route.path.startsWith('/management') ? 'management' : 'console')
const pageMeta = computed(() => ({
  console: { eyebrow: 'Console / Live dispatch', title: '抢票申请工作台', copy: '围绕申请审核、任务运行与实时日志组织的统一工作区。', loading: '刷新中…', synced: '数据已同步 · 实时' },
  accounts: { eyebrow: 'Accounts', title: '账号管理', copy: '', loading: '刷新中…', synced: '账号数据已同步' },
  audit: { eyebrow: 'Audit / Campaign review', title: '抢票活动复盘中心', copy: '', loading: '刷新中…', synced: '审计数据已同步' },
  revenue: { eyebrow: 'Revenue / Activity accounting', title: '活动收益中心', copy: '', loading: '刷新中…', synced: '收益数据已同步' },
  management: { eyebrow: 'Administration', title: '管理系统', copy: '', loading: '正在刷新', synced: '管理数据已同步' },
})[pageKind.value])
const normalizedLoginPhone = computed(() => {
  const digits = String(loginForm.phone || '').replace(/\D/g, '')
  return digits.startsWith('86') && digits.length === 13 ? digits.slice(2) : digits
})
const validLoginPhone = computed(() => /^1[3-9]\d{9}$/.test(normalizedLoginPhone.value))
const canSubmitCppLogin = computed(() => {
  if (!validLoginPhone.value) return false
  if (loginMethod.value === 'password') return Boolean(loginForm.password)
  return Boolean(
    smsChallengeId.value
    && smsChallengePhone.value === normalizedLoginPhone.value
    && /^\d{4,8}$/.test(String(loginForm.code || '')),
  )
})
const PENDING_INSTANCE_STATUSES = new Set(['pending', 'provision_failed'])
const RUNNING_INSTANCE_STATUSES = new Set([
  'approved',
  'provision_queued',
  'provisioning',
  'worker_booting',
  'dispatching',
  'running',
  'queued',
  'starting',
  'instance_starting',
])
const consoleTasks = computed(() => visibleCppConsoleTasks(data.tasks, dismissedCppTaskIds.value))
const taskCounts = computed(() => ({
  all: consoleTasks.value.length,
  pending: consoleTasks.value.filter(item => PENDING_INSTANCE_STATUSES.has(item.status)).length,
  running: consoleTasks.value.filter(item => RUNNING_INSTANCE_STATUSES.has(item.status)).length,
  success: consoleTasks.value.filter(item => item.status === 'success').length,
}))
const taskViews = [
  { value: 'all', label: '全部申请', icon: '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg>' },
  { value: 'pending', label: '等待审核', icon: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>' },
  { value: 'running', label: '正在运行', icon: '<svg viewBox="0 0 24 24"><path d="m8 5 11 7-11 7z"/></svg>' },
  { value: 'success', label: '抢票成功', icon: '<svg viewBox="0 0 24 24"><path d="m5 12 4 4L19 6"/></svg>' },
]
const taskViewLabel = computed(() => taskViews.find(item => item.value === taskFilter.value)?.label || '全部申请')
const campaigns = computed(() => {
  const grouped = new Map()
  for (const task of consoleTasks.value) {
    const key = task.event_name || '未命名活动'
    if (!grouped.has(key)) grouped.set(key, { key, name: key, applications: 0, successes: 0, tickets: 0, sessionsSet: new Set(), accountIds: new Set(), deadlines: [] })
    const item = grouped.get(key)
    item.applications += 1
    item.successes += task.status === 'success' ? 1 : 0
    item.tickets += Number(task.quantity || 0)
    item.sessionsSet.add(task.session_name)
    item.accountIds.add(task.account_id)
    if (task.sale_time) item.deadlines.push(task.sale_time)
  }
  return [...grouped.values()].map(item => ({
    ...item,
    sessions: item.sessionsSet.size,
    deadlineLabel: formatCampaignTime(item.deadlines.sort()[0]),
  }))
})
const campaignSelectOptions = computed(() => [
  { value: 'all', label: `全部活动 · ${campaigns.value.length} 个` },
  ...campaigns.value.map(item => ({ value: item.key, label: item.name })),
])
const selectedCampaign = computed(() => campaigns.value.find(item => item.key === selectedCampaignKey.value))
const cppConsoleOwnerDirectory = computed(() => mergeOwnerDirectory(
  cppOwnerDirectory.value,
  consoleTasks.value,
  auth.state.user,
))
const owners = computed(() => cppConsoleOwnerDirectory.value
  .map(owner => ({
    ...owner,
    name: owner.username,
    count: consoleTasks.value.filter(task => String(task.owner_admin_id) === String(owner.id)).length,
  }))
  .filter(owner => owner.count > 0))
const ownerSelectOptions = computed(() => [
  { value: 'all', label: `全部代理 · ${consoleTasks.value.length} 条` },
  ...owners.value.map(owner => ({
    value: String(owner.id),
    label: `${owner.name} · ${ownerRoleText(owner, auth.state.user)} · ${owner.count} 条`,
  })),
])
const filteredTasks = computed(() => consoleTasks.value.filter(task => {
  const filterMatches = taskFilter.value === 'all' || (taskFilter.value === 'pending' ? PENDING_INSTANCE_STATUSES.has(task.status) : taskFilter.value === 'running' ? RUNNING_INSTANCE_STATUSES.has(task.status) : task.status === 'success')
  const campaignMatches = selectedCampaignKey.value === 'all' || task.event_name === selectedCampaignKey.value
  const ownerMatches = ownerFilter.value === 'all' || String(task.owner_admin_id) === ownerFilter.value
  const keyword = taskSearch.value.toLowerCase()
  const searchMatches = !keyword || [task.task_id, task.event_name, task.session_name, task.ticket_name, task.phone, task.order_id].some(value => String(value || '').toLowerCase().includes(keyword))
  return filterMatches && campaignMatches && ownerMatches && searchMatches
}))
// 批量动作只受活动和代理约束，不被状态页签或搜索词悄悄缩小；与 B 站工作台保持一致。
const bulkScopedTasks = computed(() => consoleTasks.value.filter(task => {
  const campaignMatches = selectedCampaignKey.value === 'all' || task.event_name === selectedCampaignKey.value
  const ownerMatches = !canViewTeam.value || ownerFilter.value === 'all' || String(task.owner_admin_id) === ownerFilter.value
  return campaignMatches && ownerMatches
}))
const bulkScopeDescription = computed(() => {
  const campaign = selectedCampaign.value?.name || (selectedCampaignKey.value === 'all' ? '全部活动' : selectedCampaignKey.value)
  const owner = canViewTeam.value
    ? (ownerFilter.value === 'all' ? '全部代理' : owners.value.find(item => String(item.id) === ownerFilter.value)?.name || '所选代理')
    : auth.state.user?.username || '当前账号'
  return `活动“${campaign}” · 代理“${owner}”`
})
const pendingTasks = computed(() => bulkScopedTasks.value.filter(item => PENDING_INSTANCE_STATUSES.has(item.status)))
const runningTasks = computed(() => bulkScopedTasks.value.filter(item => canReleaseCloud(item)))
const bulkApproveLabel = computed(() => bulkAction.value === 'approve' ? `审批 ${bulkCompleted.value}/${bulkTotal.value}` : '一键审批')
const taskPageCount = computed(() => Math.max(1, Math.ceil(filteredTasks.value.length / taskPageSize)))
const pagedTasks = computed(() => filteredTasks.value.slice((taskPage.value - 1) * taskPageSize, taskPage.value * taskPageSize))
const taskPageStart = computed(() => filteredTasks.value.length ? (taskPage.value - 1) * taskPageSize + 1 : 0)
const taskPageEnd = computed(() => Math.min(taskPage.value * taskPageSize, filteredTasks.value.length))
const totalTickets = computed(() => consoleTasks.value.reduce((sum, task) => sum + Number(task.quantity || 0), 0))
const allSessionCount = computed(() => new Set(consoleTasks.value.map(item => item.session_name).filter(Boolean)).size)
const allSaleWindowCount = computed(() => new Set(consoleTasks.value.filter(item => item.sale_time).map(item => `${item.event_id || item.event_name}:${item.sale_time}`)).size)
const startedCount = computed(() => consoleTasks.value.filter(item => item.status !== 'pending').length)
const logText = computed(() => localLogs.value.length ? localLogs.value.join('\n') : selectedTaskId.value ? '该 CPP 进程暂无输出。' : '（未选择实例。点击左侧卡片的“日志”按钮后，这里会显示对应 cppticket 的实时屏幕输出。）')

const accountStatusOptions = [{ value: 'all', label: '全部状态' }, { value: 'online', label: '登录有效' }, { value: 'offline', label: '登录失效' }]
const accountPageSizeOptions = [20, 50, 100].map(value => ({ value, label: `${value} 条` }))
const cppAccountActivityDirectory = computed(() => buildAccountActivityDirectory({
  rows: data.audit_tasks.map(task => ({
    project_id: task.event_id || task.event_name,
    project_name: task.event_name,
    account_id: task.account_id,
    deadline: task.sale_time,
    created_at: task.created_at,
  })),
  catalog: data.catalog,
  accountIds: data.accounts.map(account => account.account_id),
}))
const cppAccountActivityMap = computed(() => cppAccountActivityDirectory.value.accountActivityKeys)
const cppAccountActivities = computed(() => {
  const tones = ['violet', 'blue', 'teal', 'cyan']
  return cppAccountActivityDirectory.value.activities.map((activity, index) => ({
    ...activity,
    tone: tones[index % tones.length],
  }))
})
const cppAccountActivityOptions = computed(() => [
  { key: 'all', code: 'Account directory', label: '全部账号', note: '所有活动与未归属账号', count: data.accounts.length, tone: 'all' },
  ...cppAccountActivities.value,
  { key: 'unassigned', code: 'Unassigned', label: '未归属活动', note: '没有活动申请记录', count: cppAccountActivityDirectory.value.unassignedCount, tone: 'muted' },
])
const allCppAccountsActivity = computed(() => cppAccountActivityOptions.value[0])
const unassignedCppActivity = computed(() => cppAccountActivityOptions.value.at(-1))
const selectedCppAccountActivity = computed(() => {
  const direct = cppAccountActivityOptions.value.find(item => item.key === accountCampaign.value)
  if (direct) return direct
  for (const activity of cppAccountActivities.value) {
    const batch = activity.batches.find(item => item.key === accountCampaign.value)
    if (batch) return { ...activity, ...batch, code: `${activity.code} · ${batch.label}` }
  }
  return allCppAccountsActivity.value
})
const activityAccounts = computed(() => {
  if (accountCampaign.value === 'all') return data.accounts
  if (accountCampaign.value === 'unassigned') {
    return data.accounts.filter(account => !cppAccountActivityMap.value.has(account.account_id))
  }
  const accountIds = selectedCppAccountActivity.value?.accountIds || new Set()
  return data.accounts.filter(account => accountIds.has(account.account_id))
})
const cppAccountOwnerDirectory = computed(() => mergeOwnerDirectory(
  cppOwnerDirectory.value,
  activityAccounts.value,
  auth.state.user,
))
const accountOwners = computed(() => cppAccountOwnerDirectory.value
  .map(owner => ({
    ...owner,
    name: owner.username,
    count: activityAccounts.value.filter(account => String(account.owner_admin_id) === String(owner.id)).length,
  }))
  .filter(owner => owner.count > 0))
const accountOwnerSelectOptions = computed(() => [
  { value: 'all', label: `全部代理 · ${activityAccounts.value.length}` },
  ...accountOwners.value.map(owner => ({
    value: String(owner.id),
    label: `${owner.name} · ${ownerRoleText(owner, auth.state.user)} · ${owner.count}`,
  })),
])
const accountCampaignName = computed(() => selectedCppAccountActivity.value?.label || '全部账号')
const filteredAccounts = computed(() => activityAccounts.value.filter(account => {
  const ownerMatches = accountOwnerFilter.value === 'all' || String(account.owner_admin_id) === accountOwnerFilter.value
  const statusMatches = accountStatus.value === 'all' || account.status === accountStatus.value
  const keyword = accountSearch.value.toLowerCase()
  const buyerValues = (account.buyers || []).flatMap(buyer => [buyer.name, buyer.tel, buyer.personal_id])
  const searchMatches = !keyword || [account.account_id, account.display_name, account.phone, ...buyerValues].some(value => String(value || '').toLowerCase().includes(keyword))
  return ownerMatches && statusMatches && searchMatches
}))
const onlineAccountCount = computed(() => activityAccounts.value.filter(item => item.status === 'online').length)
const accountBuyerCount = computed(() => activityAccounts.value.reduce((sum, account) => sum + (account.buyers?.length || 0), 0))
const accountPageCount = computed(() => Math.max(1, Math.ceil(filteredAccounts.value.length / accountPageSize.value)))
const pagedAccounts = computed(() => filteredAccounts.value.slice((accountPage.value - 1) * accountPageSize.value, accountPage.value * accountPageSize.value))
const accountPageStart = computed(() => filteredAccounts.value.length ? (accountPage.value - 1) * accountPageSize.value + 1 : 0)
const accountPageEnd = computed(() => Math.min(accountPage.value * accountPageSize.value, filteredAccounts.value.length))

const auditTimeModes = [{ value: 'all', label: '全部' }, { value: 'minute', label: '单分钟' }, { value: 'range', label: '时间段' }]
const auditCampaigns = computed(() => {
  const grouped = new Map()
  for (const task of data.audit_tasks) {
    const key = String(task.event_id || task.event_name || '未命名活动')
    if (!grouped.has(key)) grouped.set(key, {
      key,
      eventId: task.event_id || '—',
      name: task.event_name || '未命名活动',
      tasks: [],
      sessionsSet: new Set(),
      ticketTypesSet: new Set(),
      saleWindowsSet: new Set(),
      accountIdsSet: new Set(),
    })
    const campaign = grouped.get(key)
    campaign.tasks.push(task)
    if (task.session_name) campaign.sessionsSet.add(task.session_name)
    if (task.ticket_name) campaign.ticketTypesSet.add(task.ticket_name)
    if (task.sale_time) campaign.saleWindowsSet.add(task.sale_time)
    if (task.account_id) campaign.accountIdsSet.add(task.account_id)
  }
  return [...grouped.values()].map(campaign => {
    const successes = campaign.tasks.filter(task => task.status === 'success')
    const started = campaign.tasks.filter(task => ['starting', 'running', 'success', 'failed', 'stopped'].includes(task.status)).length
    const finished = campaign.tasks.filter(task => ['success', 'failed', 'rejected', 'stopped'].includes(task.status)).length
    const state = auditCampaignState(campaign.tasks)
    return {
      ...campaign,
      applications: campaign.tasks.length,
      userApplications: campaign.tasks.filter(task => task.source !== 'admin').length,
      adminApplications: campaign.tasks.filter(task => task.source === 'admin').length,
      successes: successes.length,
      started,
      finished,
      tickets: successes.reduce((sum, task) => sum + Number(task.quantity || 0), 0),
      sessions: campaign.sessionsSet.size,
      ticketTypes: campaign.ticketTypesSet.size,
      saleWindows: Math.max(campaign.saleWindowsSet.size, 1),
      activeAccounts: campaign.accountIdsSet.size,
      stateLabel: state.label,
      stateClass: state.className,
      firstSaleTime: [...campaign.saleWindowsSet].sort()[0] || '',
      sortTime: Math.max(...campaign.tasks.map(taskTimestamp), 0),
    }
  }).sort((a, b) => b.sortTime - a.sortTime)
})
const selectedAuditCampaign = computed(() => auditCampaigns.value.find(item => item.key === auditCampaign.value) || auditCampaigns.value[0] || null)
const selectedAuditTasks = computed(() => selectedAuditCampaign.value?.tasks || [])
const selectedAuditSuccessTasks = computed(() => selectedAuditTasks.value.filter(task => task.status === 'success'))
const auditAnalyticsOrders = computed(() => selectedAuditSuccessTasks.value.map(task => ({
  ...task,
  order_created_at: Math.floor(taskTimestamp(task) / 1000),
})))
const auditMinuteOptions = computed(() => buildOrderTimeOptions(auditAnalyticsOrders.value))
const auditRangeEndOptions = computed(() => auditMinuteOptions.value.map(option => ({
  ...option,
  disabled: Number(option.value) < Number(auditRangeStart.value),
})))
const auditOrderTimeWindow = computed(() => buildOrderTimeWindow(auditAnalyticsOrders.value, {
  mode: auditTimeMode.value,
  minute: Number(auditMinute.value),
  start: Number(auditRangeStart.value),
  end: Number(auditRangeEnd.value),
}))
const auditOrderChart = computed(() => buildOrderLineChart(auditOrderTimeWindow.value))
const filteredAuditSuccessTasks = computed(() => {
  const { start, end } = auditOrderTimeWindow.value
  if (!start || !end) return auditAnalyticsOrders.value
  return auditAnalyticsOrders.value.filter(task => (
    Number(task.order_created_at) >= start && Number(task.order_created_at) <= end
  ))
})
const auditTimeModeText = computed(() => ({ all: '已显示当前活动的全部下单时间', minute: '仅显示所选分钟的成功订单', range: '仅显示所选时间段的成功订单' })[auditTimeMode.value])
const auditChartPeak = computed(() => ({
  label: auditOrderChart.value.peak?.label || '—',
  value: auditOrderChart.value.peak?.orders || 0,
}))
const auditSuccessRate = computed(() => percentNumber(selectedAuditCampaign.value?.successes, selectedAuditCampaign.value?.started))
const auditBreakdownRows = computed(() => {
  const groups = new Map()
  const field = auditBreakdownDimension.value === 'sessions' ? 'session_name' : 'ticket_name'
  for (const task of filteredAuditSuccessTasks.value) {
    const name = task[field] || (field === 'session_name' ? '未命名场次' : '未命名票档')
    groups.set(name, (groups.get(name) || 0) + 1)
  }
  const total = Math.max(filteredAuditSuccessTasks.value.length, 1)
  return [...groups.entries()].map(([name, count]) => ({ name, count, percent: count / total * 100 })).sort((a, b) => b.count - a.count)
})
const auditConclusion = computed(() => {
  const rate = percentNumber(selectedAuditCampaign.value?.successes, selectedAuditCampaign.value?.started)
  if (!selectedAuditCampaign.value?.started) return { tone: '', title: '等待活动启动', note: '暂无真实启动记录' }
  if (rate >= 50) return { tone: 'positive', title: '整体表现稳定', note: `成功率达到 ${rate}%` }
  if (selectedAuditCampaign.value?.successes) return { tone: '', title: '仍有提升空间', note: `成功率为 ${rate}%` }
  return { tone: 'negative', title: '暂未产生成功订单', note: '建议检查账号、票档与运行日志' }
})
const auditLifecycle = computed(() => {
  const campaign = selectedAuditCampaign.value
  if (!campaign) return []
  return [
    { label: '抢票申请', value: campaign.applications, rate: 100, note: 'CPP 用户端提交的全部申请' },
    { label: '进程已启动', value: campaign.started, rate: percentNumber(campaign.started, campaign.applications), note: 'cppticket 返回实际启动状态' },
    { label: '已结束执行', value: campaign.finished, rate: percentNumber(campaign.finished, campaign.started), note: '成功、失败、拒绝和停止任务' },
    { label: '抢票成功', value: campaign.successes, rate: percentNumber(campaign.successes, campaign.finished), note: '已确认成功结果与订单', success: true },
  ]
})
const auditManagerRows = computed(() => {
  const grouped = new Map()
  const palette = ['#4076d8', '#13a19b', '#7054e8', '#aa657e', '#506b99']
  for (const task of selectedAuditTasks.value) {
    const id = String(task.owner_admin_id ?? 'unknown')
    if (!grouped.has(id)) grouped.set(id, { id, name: task.owner_admin_name || '已删除管理员', applications: 0, started: 0, finished: 0, terminated: 0, successes: 0, tickets: 0 })
    const manager = grouped.get(id)
    manager.applications += 1
    manager.started += ['starting', 'running', 'success', 'failed', 'stopped'].includes(task.status) ? 1 : 0
    manager.finished += ['success', 'failed', 'rejected', 'stopped'].includes(task.status) ? 1 : 0
    manager.terminated += ['failed', 'rejected', 'stopped'].includes(task.status) ? 1 : 0
    manager.successes += task.status === 'success' ? 1 : 0
    manager.tickets += task.status === 'success' ? Number(task.quantity || 0) : 0
  }
  return [...grouped.values()]
    .sort((a, b) => b.successes - a.successes || b.applications - a.applications)
    .map((manager, index) => ({ ...manager, rank: index + 1, rate: percentNumber(manager.successes, manager.started), initial: manager.name.slice(0, 1).toUpperCase(), color: palette[index % palette.length] }))
})
const filteredAuditOrders = computed(() => {
  const keyword = auditSearch.value.toLowerCase()
  return selectedAuditSuccessTasks.value.filter(task => !keyword || [task.order_id, task.task_id, task.owner_admin_name, task.phone, task.account_id, task.session_name, task.ticket_name].some(value => String(value || '').toLowerCase().includes(keyword)))
})
const auditOrderPageSize = 20
const auditOrderPageCount = computed(() => Math.max(1, Math.ceil(filteredAuditOrders.value.length / auditOrderPageSize)))
const pagedAuditOrders = computed(() => filteredAuditOrders.value.slice((auditOrderPage.value - 1) * auditOrderPageSize, auditOrderPage.value * auditOrderPageSize))
const cppRevenuePalette = ['#3561db', '#12a39a', '#7a61dd', '#db922c', '#db5d73', '#5589c7', '#8b6c4a', '#4f9b64']
const cppRevenuePriceStateOptions = [{ value: 'all', label: '全部金额状态' }, { value: 'priced', label: '已计入' }, { value: 'unpriced', label: '待计价' }, { value: 'missing', label: '缺少闲鱼订单号' }]
const cppRevenueCampaigns = computed(() => {
  const grouped = new Map()
  for (const task of data.audit_tasks) {
    if (task.status !== 'success') continue
    const key = String(task.event_id || task.event_name || '未命名活动')
    if (!grouped.has(key)) grouped.set(key, { key, projectId: task.event_id || '', title: task.event_name || '未命名活动', tasks: [], batchMap: new Map() })
    const campaign = grouped.get(key)
    campaign.tasks.push(task)
    const batchKey = String(task.sale_time || 'unscheduled')
    if (!campaign.batchMap.has(batchKey)) campaign.batchMap.set(batchKey, { key: batchKey, deadline: task.sale_time || '', tasks: [] })
    campaign.batchMap.get(batchKey).tasks.push(task)
  }
  return [...grouped.values()].map(campaign => {
    const summary = cppRevenueTaskSummary(campaign.tasks)
    const batches = [...campaign.batchMap.values()].map(batch => ({ ...batch, ...cppRevenueTaskSummary(batch.tasks) })).sort((a, b) => cppRevenueSaleTimestamp(b.deadline) - cppRevenueSaleTimestamp(a.deadline))
    return { ...campaign, ...summary, batches, latest: Math.max(...campaign.tasks.map(taskTimestamp), 0), firstSaleTime: batches.at(-1)?.deadline || '' }
  }).sort((a, b) => b.latest - a.latest)
})
const currentCppRevenueCampaign = computed(() => cppRevenueCampaigns.value.find(item => item.key === revenueCampaign.value) || cppRevenueCampaigns.value[0] || null)
const currentCppRevenueBatch = computed(() => revenueSaleWindow.value === 'all' ? null : currentCppRevenueCampaign.value?.batches.find(batch => batch.key === revenueSaleWindow.value) || null)
const currentCppRevenueView = computed(() => currentCppRevenueBatch.value || currentCppRevenueCampaign.value)
const currentCppRevenueTasks = computed(() => currentCppRevenueView.value?.tasks || [])
const currentCppRevenueSummary = computed(() => cppRevenueTaskSummary(currentCppRevenueTasks.value))
const revenueScopeName = computed(() => revenueSaleWindow.value === 'all' ? '本活动' : '本批次')
const cppRevenueManagers = computed(() => {
  const grouped = new Map()
  for (const task of currentCppRevenueTasks.value) {
    const id = String(task.owner_admin_id ?? 'unknown')
    if (!grouped.has(id)) grouped.set(id, { id, name: task.owner_admin_name || '已删除管理员', tasks: [] })
    grouped.get(id).tasks.push(task)
  }
  return [...grouped.values()].map(manager => ({ ...manager, ...cppRevenueTaskSummary(manager.tasks) })).sort((a, b) => b.revenue_cents - a.revenue_cents || b.orders - a.orders || a.name.localeCompare(b.name, 'zh-CN')).map((manager, index) => ({ ...manager, rank: index + 1, color: cppRevenuePalette[index % cppRevenuePalette.length] }))
})
const visibleCppRevenueManagers = computed(() => canViewTeam.value ? cppRevenueManagers.value : cppRevenueManagers.value.slice(0, 1))
const selectedCppRevenueManager = computed(() => visibleCppRevenueManagers.value.find(item => item.id === revenueOwner.value) || visibleCppRevenueManagers.value[0] || null)
const cppRevenueManagerMax = computed(() => Math.max(...visibleCppRevenueManagers.value.map(item => item.revenue_cents), 0))
const cppRevenueManagerCampaigns = computed(() => {
  const managerId = selectedCppRevenueManager.value?.id
  if (!managerId) return []
  return cppRevenueCampaigns.value.map(campaign => {
    const tasks = campaign.tasks.filter(task => String(task.owner_admin_id ?? 'unknown') === managerId)
    const summary = cppRevenueTaskSummary(tasks)
    return { id: campaign.key, label: shortCppRevenueTitle(campaign.title), value: summary.revenue_cents, orders: summary.orders, color: selectedCppRevenueManager.value.color }
  })
})
const cppRevenueManagerCampaignMax = computed(() => Math.max(...cppRevenueManagerCampaigns.value.map(item => item.value), 0))
const cppRevenueAverage = computed(() => currentCppRevenueSummary.value.orders ? money(Math.round(currentCppRevenueSummary.value.revenue_cents / currentCppRevenueSummary.value.orders)) : '—')
const filteredCppRevenueOrders = computed(() => {
  const keyword = revenueSearch.value.toLowerCase()
  return (selectedCppRevenueManager.value?.tasks || []).filter(task => {
    if (revenuePriceState.value !== 'all' && cppRevenuePriceState(task) !== revenuePriceState.value) return false
    if (!keyword) return true
    return [task.event_name, task.session_name, task.ticket_name, task.order_id, task.xianyu_order_id, task.task_id].some(value => String(value || '').toLowerCase().includes(keyword))
  })
})
const managementSections = [
  { key: 'accounts', label: 'CPP 账号', note: '账号归属与在线状态', icon: '<svg viewBox="0 0 24 24"><path d="M16 18a4 4 0 0 0-8 0M12 3a4 4 0 1 0 0 8"/></svg>' },
  { key: 'runtime', label: '运行环境', note: 'cppticket 进程与文件', icon: '<svg viewBox="0 0 24 24"><rect x="4" y="5" width="16" height="13" rx="2"/><path d="m8 10 2 2-2 2M12 14h4"/></svg>' },
  { key: 'isolation', label: '业务隔离', note: '数据库、任务和收益边界', icon: '<svg viewBox="0 0 24 24"><path d="M12 3 5 6v5c0 4.5 2.8 8.4 7 10 4.2-1.6 7-5.5 7-10V6z"/><path d="m9 12 2 2 4-4"/></svg>' },
]

async function load({ silent = false } = {}) {
  if (loadPromise) return loadPromise
  if (!silent) loading.value = true
  error.value = ''
  loadPromise = store.refreshCpp({ force: !silent })
    .then(result => {
      Object.assign(data, result)
      if (Array.isArray(result.owners)) cppOwnerDirectory.value = result.owners
    })
    .catch(err => { error.value = err.message })
    .finally(() => { loading.value = false; loadPromise = null })
  return loadPromise
}
function dismissCppTask(taskId) {
  const normalizedTaskId = String(taskId ?? '')
  if (!normalizedTaskId) return
  dismissedCppTaskIds.value = new Set([...dismissedCppTaskIds.value, normalizedTaskId])
  if (selectedTaskId.value === normalizedTaskId) {
    selectedTaskId.value = ''
    localLogs.value = []
  }
}
async function act(task, action) {
  const taskId = task.task_id
  const confirmations = {
    approve: [`审核通过「${taskId}」，并创建一台使用 cppticket 1.0.9 的阿里云抢票服务器？`, { title: '审核并创建服务器', tone: 'default' }],
    reject: [`确认拒绝申请「${taskId}」？拒绝后该申请将不再继续处理。`, { title: '拒绝申请', confirmText: '确认拒绝' }],
    start: [`重新派发「${taskId}」会释放当前云服务器，并保留申请信息重新开一台新服务器继续抢票。确认继续？`, { title: '重新派发申请', confirmText: '重新派发' }],
    stop_instance: [`停止实例「${taskId}」？\n\n将使用阿里云节省停机模式，当前抢票进程会停止；系统盘仍会计费，启动时公网 IP 可能变化。`, { title: '停止云实例', confirmText: '确认停止' }],
    release: [`释放「${taskId}」绑定的阿里云服务器？运行中的抢票会停止。`, { title: '释放云服务器', confirmText: '确认释放' }],
  }
  const confirmation = confirmations[action]
  if (confirmation && !await confirmAction(confirmation[0], confirmation[1])) return
  actionBusy[task.task_id] = action; error.value = ''
  try {
    const result = await api.cppTaskAction(task.task_id, { action })
    if (result?.task) {
      const index = data.tasks.findIndex(item => item.task_id === task.task_id)
      if (index >= 0) data.tasks.splice(index, 1, result.task)
    }
    if (shouldDismissCppTaskAfterAction(action)) dismissCppTask(taskId)
    await load()
    if (!shouldDismissCppTaskAfterAction(action) && selectedTaskId.value === task.task_id) await selectTask(result?.task || task)
  }
  catch (err) { error.value = err.message; await showNotice(err.message, { title: '操作失败', tone: 'danger' }) }
  finally { delete actionBusy[task.task_id] }
}
async function deleteCppTaskRecord(task) {
  if (!canDeleteCppTaskRecord(task)) return
  const failedProvision = task.status === 'provision_failed'
  const targetLabel = failedProvision ? '创建失败申请' : '抢票记录'
  if (!await confirmAction(`删除 CPP ${targetLabel}「${task.task_id}」？该操作只清理 CPP 管理端记录，不会删除登录账号。`, { title: `删除${targetLabel}`, confirmText: '确认删除' })) return
  actionBusy[task.task_id] = 'delete'; error.value = ''
  try {
    await api.cppTaskDelete(task.task_id)
    dismissCppTask(task.task_id)
    await load()
    await showNotice(failedProvision ? '创建失败申请已删除' : 'CPP 抢票记录已删除', { title: '删除完成', tone: 'success' })
  } catch (err) {
    error.value = err.message
    await showNotice(err.message, { title: '删除记录失败', tone: 'danger' })
  } finally { delete actionBusy[task.task_id] }
}
async function approveAll() {
  const tasks = [...pendingTasks.value]
  if (!tasks.length) { showNotice('当前范围内没有待审批申请。', { title: '一键审批' }); return }
  if (!await confirmAction(`${bulkScopeDescription.value}，一键通过 ${tasks.length} 条申请。系统将最多 ${BULK_APPROVAL_CONCURRENCY} 路并发创建 cppticket 1.0.9 抢票服务器；单台异常不会阻塞其他任务。是否继续？`, { title: '批量审批', tone: 'default', confirmText: '开始创建' })) return
  bulkAction.value = 'approve'; bulkCompleted.value = 0; bulkTotal.value = tasks.length; error.value = ''
  const failures = []
  try {
    await runWithConcurrency(tasks, BULK_APPROVAL_CONCURRENCY, async task => {
      try { await api.cppTaskAction(task.task_id, { action: 'approve' }) }
      catch (err) { failures.push(`${task.task_id}: ${err.message}`) }
      finally { bulkCompleted.value += 1 }
    })
    await load()
    if (failures.length) await showNotice(`已完成 ${tasks.length - failures.length} 条，${failures.length} 条创建失败。`, { title: '部分完成', tone: 'danger' })
  }
  catch (err) { error.value = err.message; await showNotice(err.message, { title: '操作失败', tone: 'danger' }) }
  finally { bulkAction.value = ''; bulkCompleted.value = 0; bulkTotal.value = 0 }
}
async function stopAll() {
  const tasks = [...runningTasks.value]
  if (!tasks.length) { showNotice('当前范围内没有可释放的抢票服务器。', { title: '一键释放' }); return }
  if (!await confirmAction(`${bulkScopeDescription.value}，一键释放 ${tasks.length} 台 CPP 抢票服务器？对应运行中的抢票进程都会终止。`, { title: '批量释放', confirmText: '确认释放' })) return
  bulkAction.value = 'release'; error.value = ''
  try {
    await runWithConcurrency(tasks, 10, async task => {
      await api.cppTaskAction(task.task_id, { action: 'release' })
      dismissCppTask(task.task_id)
    })
    await load()
  }
  catch (err) { error.value = err.message; await showNotice(err.message, { title: '操作失败', tone: 'danger' }) }
  finally { bulkAction.value = '' }
}
async function refreshSelectedTaskLogs(taskId = selectedTaskId.value) {
  if (!taskId) return
  const requestSequence = ++cppLogRequestSequence
  try {
    const lines = cleanCppLogLines((await api.cppTaskLogs(taskId)).lines)
    if (selectedTaskId.value === taskId && requestSequence === cppLogRequestSequence) localLogs.value = lines
  } catch (err) { error.value = err.message }
}
async function selectTask(task) {
  selectedTaskId.value = task.task_id
  localLogs.value = []
  await refreshSelectedTaskLogs(task.task_id)
}
async function showAccountLogs(account) { closeCppLogin(false); try { const result = await api.cppAccountLogs(account.account_id); Object.assign(drawer, { open: true, kind: 'logs', title: `${account.display_name} · CPP 日志`, eyebrow: 'Runtime log', copy: '敏感登录输入不会写入日志。', lines: cleanCppLogLines(result.lines), tasks: [] }) } catch (err) { error.value = err.message } }
function showAccountTasks(account) { closeCppLogin(false); Object.assign(drawer, { open: true, kind: 'tasks', title: `${account.display_name} · 历史申请`, eyebrow: 'Request history', copy: '仅显示该 CPP 账号提交的申请。', lines: [], tasks: accountTasks(account.account_id) }) }
function accountTasks(accountId) { return data.audit_tasks.filter(task => task.account_id === accountId) }
function accountActivities(account) {
  const keys = cppAccountActivityMap.value.get(account?.account_id) || new Set()
  return cppAccountActivities.value.filter(activity => keys.has(activity.key))
}
function accountActivityText(account) {
  const activities = accountActivities(account)
  if (!activities.length) return '未归属活动'
  if (activities.length === 1) return activities[0].label
  return `${activities[0].label} 等 ${activities.length} 个活动`
}
function isCppActivityExpanded(activityKey) { return expandedAccountActivities.value.has(activityKey) }
function toggleCppActivityExpanded(activityKey) {
  expandedAccountActivities.value = isCppActivityExpanded(activityKey) ? new Set() : new Set([activityKey])
}
function selectCppActivity(activity) {
  accountCampaign.value = activity.key
  expandedAccountActivities.value = activity.batches.length ? new Set([activity.key]) : new Set()
}
function selectCppActivityBatch(activity, batch) {
  accountCampaign.value = batch.key
  expandedAccountActivities.value = new Set([activity.key])
}
function selectStandaloneCppActivity(activityKey) {
  accountCampaign.value = activityKey
  expandedAccountActivities.value = new Set()
}
function canManageCppAccount(account) {
  return isSuperAdmin.value || String(account?.owner_admin_id ?? '') === String(auth.state.user?.id ?? '')
}
async function refreshCppAccount(account) {
  const accountId = account.account_id
  if (accountActionBusy[accountId]) return
  accountActionBusy[accountId] = 'refresh'
  try {
    const result = await api.cppAccountRefresh(accountId)
    await load({ silent: true })
    await showNotice(result.session_renewed ? 'CPP 会话已自动续期，账号与购票人已刷新' : (result.buyers_updated ? 'CPP 账号与购票人已刷新' : 'CPP 账号状态已刷新，购票人保留上次结果'), { title: '刷新完成', tone: 'success' })
  } catch (err) {
    await load({ silent: true })
    await showNotice(`刷新失败：${err.message}`, { title: '刷新失败', tone: 'danger' })
  } finally {
    delete accountActionBusy[accountId]
  }
}
async function deleteCppAccount(account) {
  const accountId = account.account_id
  if (accountActionBusy[accountId]) return
  if (!await confirmAction(`确认删除 CPP 账号 ${account.display_name}？历史申请和审计记录会继续保留。`, { title: '删除 CPP 账号', confirmText: '确认删除' })) return
  accountActionBusy[accountId] = 'delete'
  try {
    await api.cppAccountDelete(accountId)
    await load({ silent: true })
    await showNotice('CPP 账号已删除', { title: '删除完成', tone: 'success' })
  } catch (err) {
    await showNotice(`删除失败：${err.message}`, { title: '删除失败', tone: 'danger' })
  } finally {
    delete accountActionBusy[accountId]
  }
}
function openPortal() { window.open('/cpp/login.html', '_blank', 'noopener') }

function clearSmsCountdown() {
  if (smsCountdownTimer) window.clearInterval(smsCountdownTimer)
  smsCountdownTimer = 0
  smsCountdown.value = 0
}

function setLoginMethod(method) {
  if (loginBusy.value || smsSending.value || loginMethod.value === method) return
  loginMethod.value = method
  loginMessage.value = ''
  passwordVisible.value = false
  nextTick(() => (method === 'password' ? cppLoginPasswordInput.value : cppLoginCodeInput.value)?.focus())
}

function clearCppLoginFields() {
  loginForm.phone = ''
  loginForm.password = ''
  loginForm.code = ''
}

function openCppLogin(trigger) {
  cppLoginReturnFocus = trigger || null
  cppLoginDrawerSide.value = drawerSideFromTrigger(cppLoginReturnFocus)
  drawer.open = false
  pushOpen.value = false
  clearCppLoginFields()
  smsChallengeId.value = ''
  smsChallengePhone.value = ''
  passwordVisible.value = false
  loginMessage.value = ''
  loginMessageType.value = 'info'
  clearSmsCountdown()
  cppLoginOpen.value = true
  nextTick(() => cppLoginCloseButton.value?.focus())
}

function closeCppLogin(restoreFocus = true) {
  if (!cppLoginOpen.value || loginBusy.value || smsSending.value) return
  const returnFocus = cppLoginReturnFocus
  cppLoginOpen.value = false
  cppLoginReturnFocus = null
  clearCppLoginFields()
  smsChallengeId.value = ''
  smsChallengePhone.value = ''
  passwordVisible.value = false
  loginMessage.value = ''
  clearSmsCountdown()
  if (restoreFocus) nextTick(() => returnFocus?.focus())
}

async function sendCppSms() {
  if (!validLoginPhone.value || smsSending.value || smsCountdown.value > 0) return
  smsSending.value = true
  loginMessage.value = ''
  loginMessageType.value = 'info'
  try {
    const result = await api.cppAdminLoginSmsSend({ phone: normalizedLoginPhone.value })
    smsChallengeId.value = result.challenge_id || ''
    smsChallengePhone.value = normalizedLoginPhone.value
    smsCountdown.value = 60
    smsCountdownTimer = window.setInterval(() => {
      smsCountdown.value -= 1
      if (smsCountdown.value <= 0) clearSmsCountdown()
    }, 1000)
    loginMessage.value = result.message || '验证码已发送'
    loginMessageType.value = 'success'
    nextTick(() => cppLoginCodeInput.value?.focus())
  } catch (err) {
    loginMessage.value = err.message
    loginMessageType.value = 'error'
  } finally {
    smsSending.value = false
  }
}

async function submitCppLogin() {
  if (!canSubmitCppLogin.value || loginBusy.value || smsSending.value) return
  loginBusy.value = true
  loginMessage.value = ''
  loginMessageType.value = 'info'
  try {
    const result = loginMethod.value === 'password'
      ? await api.cppAdminLoginPassword({ phone: normalizedLoginPhone.value, password: loginForm.password })
      : await api.cppAdminLoginSmsVerify({ challenge_id: smsChallengeId.value, code: loginForm.code })
    const accountName = result.account?.display_name || normalizedLoginPhone.value
    loginForm.password = ''
    loginForm.code = ''
    loginMessage.value = `${accountName} 登录成功`
    loginMessageType.value = 'success'
    await load()
    loginSuccessTimer = window.setTimeout(() => {
      loginSuccessTimer = 0
      loginBusy.value = false
      closeCppLogin()
    }, 700)
    return
  } catch (err) {
    loginMessage.value = err.message
    loginMessageType.value = 'error'
    if (loginMethod.value === 'sms') {
      smsChallengeId.value = ''
      smsChallengePhone.value = ''
    }
  } finally {
    if (!loginSuccessTimer) loginBusy.value = false
  }
}

function onCppLoginKeydown(event) {
  if (event.key === 'Escape' && cppLoginOpen.value) closeCppLogin()
}

function onCppLoginPointerdown(event) {
  if (cppLoginOpen.value && pointerIsOutsideDrawer(event, cppLoginDrawer.value, cppLoginReturnFocus)) closeCppLogin()
}
function savePushOptions() { localStorage.setItem('cpp-push-preferences', JSON.stringify(pushOptions)); pushMessage.value = 'CPP 推送偏好已独立保存'; window.setTimeout(() => { pushMessage.value = '' }, 3000) }
function exportAudit() {
  const campaign = selectedAuditCampaign.value
  if (!campaign) return
  const rows = [['任务编号','活动','场次','票档','代理','CPP账号','状态','订单号','票数','金额','提交时间','更新时间'], ...selectedAuditTasks.value.map(task => [task.task_id, task.event_name, task.session_name, task.ticket_name, task.owner_admin_name, task.phone, statusText(task.status), task.order_id, task.quantity, Number(task.expected_revenue_cents || 0) / 100, formatTime(task.created_at), formatTime(task.updated_at)])]
  const csv = rows.map(row => row.map(value => `"${String(value ?? '').replaceAll('"','""')}"`).join(',')).join('\n')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' }))
  link.download = `cpp-${campaign.name}-audit.csv`
  link.click()
  URL.revokeObjectURL(link.href)
}
function maskPhone(value) { return String(value || '').replace(/^(\d{3})\d{4}(\d{4})$/, '$1****$2') }
function timestampMillis(value) {
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric >= 1e12 ? numeric : numeric * 1000
  const parsed = Date.parse(String(value || '').replace(' ', 'T'))
  return Number.isFinite(parsed) ? parsed : 0
}
function formatTime(value) {
  const milliseconds = timestampMillis(value)
  return milliseconds ? new Date(milliseconds).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) : '—'
}
function formatAuditOrderTime(value) {
  const milliseconds = timestampMillis(value)
  return milliseconds ? new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).format(new Date(milliseconds)) : '—'
}
function formatCampaignTime(value) {
  const milliseconds = timestampMillis(value)
  return milliseconds ? new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
  }).format(new Date(milliseconds)) : '未指定开抢时间'
}
function taskTimestamp(task) {
  return timestampMillis(task?.success_at || task?.updated_at || task?.created_at)
}
function percentNumber(value, total) { return total ? Math.round(Number(value || 0) / Number(total) * 1000) / 10 : 0 }
function formatMinuteBucket(value, includeDate = false) {
  const date = new Date(Number(value) * 60000)
  return date.toLocaleString('zh-CN', includeDate ? { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false } : { hour: '2-digit', minute: '2-digit', hour12: false })
}
function auditCampaignDateLabel(campaign) {
  const raw = campaign?.firstSaleTime
  if (!raw) return '未指定开抢时间'
  const milliseconds = timestampMillis(raw)
  if (!milliseconds) return '开抢时间待核对'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit',
  }).format(new Date(milliseconds))
}
function chartAxisValue(value) { return Number.isInteger(value) ? value : Number(value).toFixed(1) }
function auditCampaignState(tasks) {
  if (tasks.some(task => ['starting', 'running'].includes(task.status))) return { label: '进行中', className: 'running' }
  if (tasks.length && tasks.every(task => ['success', 'failed', 'rejected', 'stopped'].includes(task.status))) return { label: '已结束', className: 'ended' }
  return { label: '待开始', className: 'pending' }
}
function money(cents) { return new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' }).format(Number(cents || 0) / 100) }
function compactMoney(cents) { const yuan = Number(cents || 0) / 100; return yuan >= 10000 ? `¥${(yuan / 10000).toFixed(1)}万` : `¥${yuan.toFixed(0)}` }
function cppRevenueTaskSummary(tasks = []) {
  return tasks.reduce((summary, task) => {
    summary.orders += 1
    summary.tickets += Number(task.quantity || 0)
    summary.revenue_cents += Number(task.expected_revenue_cents || 0)
    return summary
  }, { orders: 0, tickets: 0, revenue_cents: 0 })
}
function cppRevenueSaleTimestamp(value) {
  if (!value) return 0
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 0) return numeric > 1e12 ? numeric : numeric * 1000
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? parsed : 0
}
function cppRevenueCampaignDate(campaign) {
  const value = campaign?.deadline || campaign?.firstSaleTime
  if (!value) return '未指定开抢时间'
  const timestamp = cppRevenueSaleTimestamp(value)
  if (!timestamp) return String(value)
  return new Date(timestamp).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
}
function cppRevenueBatchLabel(batch) { return cppRevenueCampaignDate(batch) }
function shortCppRevenueTitle(value) { const text = String(value || '活动'); return text.length > 8 ? `${text.slice(0, 8)}…` : text }
function cppRevenueBarHeight(value, max) { return !max || !value ? '4px' : `${Math.max(8, Number(value) / Number(max) * 100)}%` }
function cppRevenueContribution(manager) { return !manager || !currentCppRevenueSummary.value.revenue_cents ? '0%' : `${Math.round(manager.revenue_cents / currentCppRevenueSummary.value.revenue_cents * 100)}%` }
function cppRevenueManagerProgress(manager) { return cppRevenueManagerMax.value ? `${manager.revenue_cents / cppRevenueManagerMax.value * 100}%` : '0%' }
function cppRevenueOwnerInitial(manager) { return String(manager?.name || '管').slice(0, 1) }
function cppRevenueAvatarStyle(manager) { const color = manager?.color || cppRevenuePalette[0]; return { color, background: `${color}18` } }
function cppRevenuePriceState(task) {
  if (!task?.xianyu_order_id) return 'missing'
  return Number(task.expected_revenue_cents || 0) > 0 ? 'priced' : 'unpriced'
}
function cppRevenuePriceLabel(task) { return ({ priced: '已计入', unpriced: '待计价', missing: '缺少订单号' })[cppRevenuePriceState(task)] }
function toggleCppRevenueCampaign(key) { revenueExpandedCampaign.value = revenueExpandedCampaign.value === key ? '' : key }
function selectCppRevenueCampaign(campaign) {
  revenueCampaign.value = campaign.key
  revenueSaleWindow.value = 'all'
  revenueExpandedCampaign.value = campaign.batches.length > 1 ? campaign.key : ''
  revenueSearch.value = ''
  revenuePriceState.value = 'all'
}
function selectCppRevenueBatch(campaign, batch) {
  revenueCampaign.value = campaign.key
  revenueSaleWindow.value = batch.key
  revenueExpandedCampaign.value = campaign.key
  revenueSearch.value = ''
  revenuePriceState.value = 'all'
}
function selectCppRevenueCampaignByKey(key) {
  const campaign = cppRevenueCampaigns.value.find(item => item.key === key)
  if (campaign) selectCppRevenueCampaign(campaign)
}
function statusText(value) { return ({ pending: '待审核', approved: '已审核', provision_queued: '等待创建云服务器', provisioning: '创建云服务器', worker_booting: '等待云 worker', dispatching: '派发中', provision_failed: '创建失败', dispatch_failed: '派发失败', queued: '排队中', starting: '启动中', running: '进行中', instance_stopping: '停止实例中', instance_stopped: '已停止（节省停机）', instance_stop_failed: '停止实例失败', instance_starting: '启动实例中', success: '成功', failed: '失败', rejected: '已拒绝', stopped: '已停止', terminated: '已终止' })[value] || value }
function statusClass(value) { return ({ pending: 'pending', approved: 'approved', provision_queued: 'running', provisioning: 'running', worker_booting: 'running', dispatching: 'running', queued: 'running', starting: 'running', running: 'running', instance_stopping: 'running', instance_starting: 'running', instance_stopped: 'stopped', instance_stop_failed: 'failed', provision_failed: 'failed', dispatch_failed: 'failed', success: 'success', failed: 'failed', rejected: 'failed', stopped: 'stopped', terminated: 'stopped' })[value] || 'stopped' }
function isCloudInstanceStopped(task) { return task.status === 'instance_stopped' || String(task.cloud?.instance_state || '').toLowerCase() === 'stopped' }
function isCloudPowerTransitioning(task) { return ['instance_stopping', 'instance_starting'].includes(task.status) }
function canPowerCloudInstance(task) {
  const cloud = task.cloud || {}
  return Boolean(!isEnded(task) && cloud.instance_id && !cloud.released_at && !cloud.release_requested_at)
}
function cloudPowerButtonLabel(task) {
  if (actionBusy[task.task_id] === 'stop_instance' || task.status === 'instance_stopping') return '停止中…'
  if (actionBusy[task.task_id] === 'start_instance' || task.status === 'instance_starting') return '启动中…'
  return isCloudInstanceStopped(task) ? '启动实例' : '停止实例'
}
function canReleaseCloud(task) {
  const cloud = task.cloud || {}
  return Boolean(task.status !== 'success' && cloud.instance_id && !cloud.released_at && !cloud.release_requested_at)
}
function canDeleteCppTaskRecord(task) {
  const cloud = task.cloud || {}
  const deletableStatus = isEnded(task) || task.status === 'provision_failed'
  return deletableStatus && (!cloud.instance_id || Boolean(cloud.released_at))
}
function canRedispatch(task) {
  return !isEnded(task) && ['dispatch_failed', 'provision_failed', 'running', 'queued', 'stopped', 'stop_requested', 'instance_stop_failed'].includes(task.status)
}
function canApprove(task) { return !task.job_id && PENDING_INSTANCE_STATUSES.has(task.status) }
function canReject(task) { return !task.job_id && ['pending', 'provision_failed', 'dispatch_failed'].includes(task.status) }
function actionText(value) { return ({ account_login: '账号登录', task_submitted: '提交申请', task_approve: '审核通过', task_reject: '拒绝申请', task_start: '启动任务', task_started: '任务已启动', task_failed: '任务失败', task_stop: '停止任务', task_success: '确认成功' })[value] || value }
function taskSubtext(task) { return taskCardSubtext(task, task.event_name) }
function isEnded(task) { return ['success','failed','rejected','terminated'].includes(task.status) }
function campaignState(campaign) { if (!campaign) return '待同步'; if (campaign.applications && campaign.successes === campaign.applications) return '已完成'; return campaign.deadlines.length ? campaign.deadlineLabel : '进行中' }

watch([taskFilter, taskSearch, selectedCampaignKey, ownerFilter], () => { taskPage.value = 1 })
watch([accountCampaign, accountOwnerFilter, accountSearch, accountStatus, accountPageSize], () => { accountPage.value = 1 })
watch(accountCampaign, () => { accountOwnerFilter.value = 'all' })
watch(auditCampaigns, values => {
  if (!values.length) auditCampaign.value = ''
  else if (!values.some(item => item.key === auditCampaign.value)) auditCampaign.value = values[0].key
}, { immediate: true })
watch(selectedAuditCampaign, () => {
  auditTimeMode.value = 'all'
  auditSearch.value = ''
  auditOrderPage.value = 1
})
watch(auditMinuteOptions, values => {
  const options = values.map(item => String(item.value))
  auditMinute.value = options[0] || ''
  auditRangeStart.value = options[0] || ''
  auditRangeEnd.value = options.at(-1) || ''
})
watch([auditSearch, auditTimeMode, auditMinute, auditRangeStart, auditRangeEnd], () => { auditOrderPage.value = 1 })
watch(cppRevenueCampaigns, values => {
  if (!values.length) revenueCampaign.value = ''
  else if (!values.some(item => item.key === revenueCampaign.value)) {
    revenueCampaign.value = values[0].key
    revenueSaleWindow.value = 'all'
    revenueExpandedCampaign.value = ''
  }
  if (revenueSaleWindow.value !== 'all' && !currentCppRevenueCampaign.value?.batches.some(batch => batch.key === revenueSaleWindow.value)) revenueSaleWindow.value = 'all'
}, { immediate: true })
watch(visibleCppRevenueManagers, values => {
  if (!values.some(item => item.id === revenueOwner.value)) revenueOwner.value = values[0]?.id || ''
}, { immediate: true })
watch(taskPageCount, value => { if (taskPage.value > value) taskPage.value = value })
watch(accountPageCount, value => { if (accountPage.value > value) accountPage.value = value })
watch(auditOrderPageCount, value => { if (auditOrderPage.value > value) auditOrderPage.value = value })
watch(() => store.cppSnapshot, snapshot => {
  Object.assign(data, snapshot)
  if (Array.isArray(snapshot.owners)) cppOwnerDirectory.value = snapshot.owners
}, { deep: true })
watch(() => store.cppLoaded, loaded => { if (loaded) loading.value = false })
watch(() => route.path, () => { drawer.open = false; pushOpen.value = false; closeCppLogin(false); load({ silent: true }) })
onMounted(() => {
  document.addEventListener('keydown', onCppLoginKeydown)
  document.addEventListener('pointerdown', onCppLoginPointerdown, true)
  try { const saved = JSON.parse(localStorage.getItem('cpp-push-preferences') || '[]'); for (const option of saved) { const target = pushOptions.find(item => item.key === option.key); if (target) target.enabled = Boolean(option.enabled) } } catch { /* ignore malformed local preference */ }
  Object.assign(data, store.cppSnapshot)
  cppOwnerDirectory.value = Array.isArray(store.cppSnapshot.owners) ? store.cppSnapshot.owners : []
  void store.startCpp()
  timer = window.setInterval(async () => {
    if (document.hidden) return
    await refreshSelectedTaskLogs()
  }, 5000)
  cppLogPollTimer = window.setInterval(() => {
    if (document.hidden || !selectedTaskId.value) return
    refreshSelectedTaskLogs()
  }, CPP_LOG_REFRESH_MS)
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onCppLoginKeydown)
  document.removeEventListener('pointerdown', onCppLoginPointerdown, true)
  window.clearInterval(timer)
  window.clearInterval(cppLogPollTimer)
  clearSmsCountdown()
  if (loginSuccessTimer) window.clearTimeout(loginSuccessTimer)
})
</script>

<style scoped>
.cpp-business-page :deep(svg){fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.cpp-business-page{min-width:0;font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.55}
.cpp-business-page{min-width:0}.cpp-page-title{align-items:flex-end;margin-bottom:12px}.cpp-title-line{display:flex;align-items:center;gap:11px;flex-wrap:wrap}.cpp-title-line h1{margin:0;font-size:30px;line-height:1.2;letter-spacing:-.02em}.cpp-title-copy{margin:4px 0 0;color:var(--muted);font-size:13px}.cpp-freshness{min-height:26px;display:inline-flex;align-items:center;gap:6px;padding:3px 9px;border:1px solid rgba(15,159,154,.18);border-radius:999px;color:var(--teal);background:rgba(15,159,154,.07);font-size:12px;font-weight:700}.cpp-freshness i{width:6px;height:6px;flex:0 0 auto;border-radius:50%;background:currentColor}.cpp-freshness.error{color:var(--danger)}.title-actions{display:flex;gap:8px}.title-actions svg,.cpp-business-page button svg,.cpp-business-page a svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}.cpp-refresh-btn{border-color:rgba(15,159,154,.2);color:#177a76;background:linear-gradient(135deg,rgba(255,255,255,.96),rgba(234,249,248,.92))}.spinning{animation:cpp-spin .8s linear infinite}@keyframes cpp-spin{to{transform:rotate(360deg)}}
.cpp-console-workspace{display:grid;grid-template-columns:minmax(0,1fr) 378px;gap:14px;align-items:start}.cpp-dashboard-top{grid-column:1/-1;display:grid;grid-template-columns:220px minmax(0,1fr);gap:14px}.task-view-card{width:220px;margin:0;padding:12px;border-radius:18px}.task-view-head{display:flex;align-items:center;justify-content:space-between;padding:7px 6px 11px}.task-view-head h2{font-size:14px}.task-view-head>span,.count-badge{min-width:24px;min-height:24px;display:grid;place-items:center;padding:0 6px;border-radius:8px;color:var(--blue);background:var(--soft-blue);font-size:12px;font-weight:800}.task-view-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.task-view-grid button{min-height:82px;display:flex;position:relative;flex-direction:column;align-items:flex-start;justify-content:center;gap:8px;padding:10px;border:1px solid var(--line-soft);border-radius:12px;color:var(--ink);background:rgba(248,250,253,.68);text-align:left}.task-view-grid button.active{border-color:#c3d5ff;background:linear-gradient(145deg,#eaf3ff,#f3f0ff);box-shadow:0 8px 20px rgba(36,87,214,.09)}.task-view-icon{width:31px;height:31px;display:grid;place-items:center;border-radius:10px;color:var(--blue);background:#fff}.task-view-icon :deep(svg){width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.9}.task-view-grid button.active .task-view-icon{color:#fff;background:linear-gradient(135deg,var(--blue),var(--violet))}.task-view-grid strong{font-size:11px}.task-view-grid b{position:absolute;top:12px;right:11px;font-size:12px}.campaign-control-grid{display:grid;grid-template-columns:minmax(0,1fr) 420px;gap:12px;min-width:0}.campaign-spotlight,.request-control-card{min-height:239px;margin:0;border-radius:18px}.campaign-spotlight{display:grid;grid-template-columns:minmax(0,1fr) 170px;position:relative;padding:0;overflow:hidden;border:1px solid rgba(196,211,240,.82);background:linear-gradient(128deg,rgba(255,255,255,.98),rgba(236,244,255,.96) 62%,rgba(242,239,255,.95))}.campaign-spotlight::after{content:"";position:absolute;top:-165px;right:12%;width:330px;height:330px;border:1px solid rgba(36,87,214,.08);border-radius:50%;box-shadow:0 0 0 38px rgba(36,87,214,.025),0 0 0 76px rgba(112,87,232,.018)}.campaign-copy{align-self:center;position:relative;z-index:1;padding:20px 18px 64px;min-width:0}.campaign-kicker{display:flex;align-items:center;gap:7px;color:var(--blue);font-size:9px;font-weight:850;letter-spacing:.13em}.campaign-kicker i{width:7px;height:7px;border-radius:50%;background:var(--teal);box-shadow:0 0 0 4px rgba(15,159,154,.09)}.campaign-copy h2{margin:9px 0 6px;overflow:hidden;font-size:clamp(20px,2vw,28px);line-height:1.2;letter-spacing:-.035em;text-overflow:ellipsis;white-space:nowrap}.campaign-copy p{display:flex;gap:9px;color:#607087;font-size:11px}.campaign-copy p span+span{padding-left:9px;border-left:1px solid rgba(96,112,135,.2)}.campaign-countdown{display:grid;align-content:center;justify-items:end;position:relative;z-index:1;padding:20px 16px 64px;border-left:1px solid rgba(36,87,214,.12);text-align:right}.campaign-countdown small{color:var(--muted);font-size:10px}.campaign-countdown strong{margin:4px 0;color:var(--blue);font-size:25px}.campaign-countdown span{display:inline-flex;align-items:center;gap:6px;color:var(--teal);font-size:10px;font-weight:760}.campaign-countdown i{width:6px;height:6px;border-radius:50%;background:currentColor}.campaign-overview-metrics{height:49px;display:grid;grid-template-columns:repeat(3,1fr);position:absolute;left:0;right:0;bottom:0;z-index:3;border-top:1px solid rgba(36,87,214,.1);background:rgba(255,255,255,.52);backdrop-filter:blur(10px)}.campaign-overview-metrics span{display:flex;align-items:center;justify-content:center;gap:5px;color:var(--muted)}.campaign-overview-metrics span+span{border-left:1px solid rgba(36,87,214,.1)}.campaign-overview-metrics b{color:var(--ink);font-size:13px}.campaign-overview-metrics small{font-size:9px}.request-control-card{display:grid;align-content:center;gap:8px;padding:14px}.request-control-title{display:grid;grid-template-columns:36px minmax(0,1fr);align-items:center;gap:10px}.request-control-title>span{width:36px;height:36px;display:grid;place-items:center;border:1px solid rgba(36,87,214,.12);border-radius:11px;color:var(--blue);background:linear-gradient(145deg,var(--soft-blue),var(--soft-violet))}.request-control-title>div>div{display:flex;align-items:center;gap:8px}.request-control-title h2{font-size:16px}.request-control-title b{padding:3px 7px;border-radius:999px;color:var(--blue);background:var(--soft-blue);font-size:11px}.request-control-title small{color:var(--muted);font-size:11px}.campaign-scope-control{min-height:40px;display:grid;grid-template-columns:27px 58px minmax(0,1fr);align-items:center;gap:7px;padding:4px 7px;border:1px solid rgba(36,87,214,.14);border-radius:10px;background:linear-gradient(135deg,rgba(238,245,255,.82),rgba(247,245,255,.72));color:var(--muted);font-size:10px;font-weight:760}.scope-icon{width:27px;height:27px;display:grid;place-items:center;border-radius:8px;color:var(--blue);background:#fff}.campaign-scope-control select,.request-search-row select,.page-size select{width:100%;min-height:34px;border:1px solid rgba(196,211,240,.8);border-radius:8px;color:var(--ink);background:#fff;padding:0 9px;font:inherit}.request-search-row{display:grid;grid-template-columns:minmax(0,1fr) 132px;gap:8px}.cpp-search{position:relative;display:flex;align-items:center;min-width:0}.cpp-search svg{position:absolute;left:12px;width:17px;height:17px;stroke:var(--muted)}.cpp-search input{width:100%;min-width:0;min-height:40px;padding:9px 12px 9px 38px;border:1px solid var(--border);border-radius:10px;background:#fff;color:var(--ink);font:inherit}.bulk-actions{display:flex;justify-content:flex-end;gap:16px}.console-bulk-btn{min-height:40px;display:inline-flex;align-items:center;gap:6px;padding:0 8px;border:1px solid rgba(36,87,214,.18);border-radius:10px;color:var(--blue);background:var(--soft-blue);font-size:10px;font-weight:800}.console-bulk-btn.release{color:var(--danger);background:rgba(169,70,117,.07)}
.cpp-instances-panel{min-width:0;margin:0;padding:12px}.cpp-task-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:stretch;gap:10px}.cpp-task-card{width:100%;min-width:0;min-height:340px;height:auto;display:grid;grid-template-rows:55px minmax(0,1fr) auto;gap:7px;padding:12px 4px 12px 12px;overflow:hidden;border:1px solid var(--border);border-radius:16px;background:rgba(255,255,255,.64);box-shadow:0 10px 28px rgba(32,54,86,.06);transition:var(--transition)}.cpp-task-card:hover{transform:translateY(-1px);border-color:rgba(36,87,214,.32);box-shadow:0 16px 36px rgba(32,54,86,.1)}.cpp-task-card.active{border-color:rgba(36,87,214,.48);background:linear-gradient(135deg,rgba(255,255,255,.82),rgba(238,245,255,.78)),rgba(255,255,255,.64);box-shadow:0 18px 42px rgba(36,87,214,.14)}.cpp-task-card.ended{opacity:.66}.cpp-task-head{min-width:0;height:55px;display:flex;align-items:flex-start;justify-content:space-between;gap:10px;overflow:hidden}.cpp-task-head>div{min-width:0;overflow:hidden}.cpp-task-head b,.cpp-task-head small{display:block}.cpp-task-head b{max-width:100%;display:-webkit-box;overflow:hidden;margin-bottom:2px;color:var(--ink);font-size:14px;line-height:1.35;overflow-wrap:anywhere;-webkit-box-orient:vertical;-webkit-line-clamp:2}.cpp-task-head small{overflow:hidden;color:var(--subtle);font-size:11px;line-height:1.4;text-overflow:ellipsis;white-space:nowrap}.cpp-task-head .state{flex:0 0 auto;min-height:28px;max-width:170px;padding:4px 10px;border:0;font-size:12px;line-height:1.35;overflow:hidden;text-overflow:ellipsis}.state{display:inline-flex;align-items:center;width:max-content;padding:4px 8px;border-radius:999px;color:var(--muted);background:#f1f4f8;font-size:11px;font-weight:760;white-space:nowrap}.state.pending{color:#a66b00;background:#fff7df}.state.approved{color:var(--blue);background:var(--soft-blue)}.state.running,.state.success{color:var(--teal);background:var(--soft-teal)}.state.failed{color:var(--danger);background:rgba(169,70,117,.08)}.cpp-task-meta{min-height:0;display:grid;align-content:start;gap:6px;margin:0;overflow:visible}.cpp-task-meta div{display:grid;grid-template-columns:68px minmax(0,1fr);align-items:start;gap:8px}.cpp-task-meta dt{color:var(--muted);font-size:11px;font-weight:760}.cpp-task-meta dd{margin:0;color:var(--ink);font-size:12px;line-height:1.45;overflow-wrap:anywhere}.cpp-task-meta .instance-meta-single dd{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cpp-task-meta .instance-meta-multiline dd{display:-webkit-box;overflow:hidden;-webkit-box-orient:vertical;-webkit-line-clamp:2}.cpp-task-meta .instance-meta-buyers dd{display:block;overflow:visible;white-space:normal;-webkit-line-clamp:unset}.program-badge{display:inline-flex;padding:5px 9px;border:1px solid var(--border);border-radius:9px;background:#fff}.cpp-card-actions{display:flex;justify-content:flex-end;gap:6px;flex-wrap:wrap}.cpp-card-actions .btn{min-width:58px;min-height:34px;padding:6px 9px;font-size:12px}.btn-dark{color:#fff!important;border-color:transparent!important;background:linear-gradient(135deg,var(--blue),var(--violet))!important}.cpp-live-log-panel{position:sticky;top:74px;margin:0;padding:14px}.cpp-live-log{min-height:500px;max-height:720px;overflow:auto;padding:14px;border-radius:13px;background:#131d31;color:#d7e2f2;font:12px/1.65 ui-monospace,SFMono-Regular,Consolas,monospace;white-space:pre-wrap}.log-toolbar{display:flex;align-items:center;justify-content:space-between;margin-top:10px;color:var(--muted);font-size:12px}.cpp-empty{min-height:220px;display:grid;place-items:center;align-content:center;gap:5px;color:var(--muted);text-align:center}.cpp-empty strong{color:var(--ink)}.cpp-empty.compact{min-height:100px}.cpp-pagination{display:flex;align-items:center;justify-content:space-between;margin-top:12px;padding:10px 3px 0;color:var(--muted);font-size:12px}.cpp-pagination nav{display:flex;align-items:center;gap:8px}.cpp-pagination button{width:36px;height:36px;border:1px solid var(--border);border-radius:10px;background:#fff}
.cpp-directory-layout{display:grid;grid-template-columns:260px minmax(0,1fr);gap:14px;align-items:start}.cpp-directory{position:sticky;top:74px;margin:0;padding:12px}.directory-head{display:flex;align-items:center;justify-content:space-between;padding:6px 6px 12px}.directory-head h2{font-size:18px}.directory-head>span{padding:4px 8px;border-radius:8px;color:var(--blue);background:var(--soft-blue);font-size:12px;font-weight:800}.directory-list,.management-ledger nav{display:grid;gap:6px}.directory-list button,.management-ledger button{width:100%;display:grid;grid-template-columns:38px minmax(0,1fr) auto;align-items:center;gap:9px;min-height:64px;padding:9px;border:1px solid transparent;border-radius:14px;background:transparent;color:var(--ink);text-align:left}.directory-list button.active,.management-ledger button.active{border-color:#c3d5ff;background:linear-gradient(145deg,#eaf3ff,#f3f0ff)}.directory-list button>span:nth-child(2),.management-ledger button>span:nth-child(2){min-width:0}.directory-list strong,.directory-list small,.management-ledger strong,.management-ledger small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.directory-list small,.management-ledger small{margin-top:3px;color:var(--muted);font-size:11px}.directory-icon,.summary-icon,.management-icon{width:38px;height:38px;display:grid;place-items:center;border-radius:12px;color:var(--violet);background:var(--soft-violet)}.directory-icon svg,.summary-icon svg,.management-icon :deep(svg){width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8}.directory-icon.all{color:var(--blue);background:var(--soft-blue)}.cpp-account-main{margin:0;padding:15px}.account-main-head{display:flex;align-items:center;justify-content:space-between;gap:15px}.activity-summary{display:flex;align-items:center;gap:10px}.activity-summary h2{font-size:21px}.account-kpis{display:flex;gap:20px}.account-kpis span{display:grid;text-align:right}.account-kpis strong{font-size:20px}.account-kpis small{color:var(--muted);font-size:10px}.account-toolbar{display:grid;grid-template-columns:minmax(240px,1fr) auto 118px;gap:10px;margin:15px 0}.status-filter{display:flex;padding:3px;border-radius:10px;background:var(--soft-blue)}.status-filter button{min-height:34px;padding:5px 10px;border:0;border-radius:8px;color:var(--muted);background:transparent;font-size:11px}.status-filter button.active{color:#fff;background:var(--blue)}.page-size{display:grid;grid-template-columns:auto 1fr;align-items:center;gap:6px;color:var(--muted);font-size:11px}.cpp-account-table{overflow-x:auto}.account-row{min-width:850px;display:grid;grid-template-columns:1.25fr .7fr .8fr 1.1fr 1fr .7fr;align-items:center;gap:10px;min-height:62px;padding:9px 10px;border-bottom:1px solid var(--line-soft);font-size:12px}.account-row.table-head{min-height:38px;color:var(--subtle);font-size:10px;font-weight:800;text-transform:uppercase}.account-row small,.account-name small{display:block;color:var(--subtle);font-size:10px}.account-state{gap:5px}.account-state i{width:6px;height:6px;border-radius:50%;background:currentColor}.cpp-buyer-list{display:flex;flex-wrap:wrap;gap:4px}.cpp-buyer-list b{max-width:100%;overflow:hidden;padding:3px 6px;border-radius:7px;color:var(--blue);background:var(--soft-blue);font-size:11px;text-overflow:ellipsis;white-space:nowrap}.row-actions{display:flex;gap:6px}.icon-action{width:38px;min-width:38px;height:38px;padding:0}.icon-action svg{width:17px!important}
.audit-analytics-grid{display:grid;grid-template-columns:minmax(0,1fr) 390px;gap:14px;margin-bottom:14px}.audit-chart-card{margin:0;min-height:290px}.analytics-head,.audit-detail-head,.management-panel-head,.chart-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px}.analytics-head p,.chart-head p{margin-top:4px;color:var(--muted);font-size:12px}.peak-chip{display:grid;padding:8px 11px;border-radius:12px;background:var(--soft-blue);text-align:right}.peak-chip small{color:var(--muted);font-size:10px}.audit-bars{height:190px;display:flex;align-items:flex-end;justify-content:space-around;gap:18px;padding:20px 25px 0;border-bottom:1px solid var(--border)}.audit-bars>div{height:100%;display:grid;grid-template-rows:1fr auto auto;justify-items:center;align-items:end;gap:4px;flex:1}.audit-bars span{width:min(54px,80%);display:block;border-radius:10px 10px 2px 2px;background:linear-gradient(180deg,var(--blue),var(--violet))}.audit-bars small{color:var(--muted);font-size:10px}.metric-mosaic{display:grid;grid-template-columns:1fr 1fr;gap:10px}.analytics-kpi{display:flex;align-items:center;gap:12px;padding:16px;border:1px solid rgba(255,255,255,.7);border-radius:18px;background:var(--card);box-shadow:var(--shadow)}.analytics-kpi:first-child{grid-column:1/-1}.analytics-kpi strong{display:block;font-size:27px}.analytics-kpi small,.analytics-kpi p{color:var(--muted);font-size:11px}.metric-icon{width:42px;height:42px;display:grid;place-items:center;border-radius:13px;font-weight:900}.metric-icon.teal{color:var(--teal);background:var(--soft-teal)}.metric-icon.blue{color:var(--blue);background:var(--soft-blue)}.metric-icon.violet{color:var(--violet);background:var(--soft-violet)}.cpp-audit-workspace{display:grid;grid-template-columns:270px minmax(0,1fr);gap:14px;align-items:start}.audit-campaign-list{position:sticky;top:74px;margin:0;padding:12px}.audit-campaign-list>button{width:100%;display:grid;gap:3px;margin-top:6px;padding:12px;border:1px solid transparent;border-radius:13px;background:transparent;text-align:left}.audit-campaign-list>button.active{border-color:#c3d5ff;background:var(--soft-blue)}.audit-campaign-list time,.audit-campaign-list small{color:var(--muted);font-size:10px}.audit-detail-card{margin:0}.audit-detail-head{align-items:center;margin-bottom:14px}.audit-detail-head .cpp-search{width:min(340px,100%)}.audit-table-wrap{overflow:auto}.audit-table-wrap table{width:100%;min-width:820px;border-collapse:collapse}.audit-table-wrap th,.audit-table-wrap td{padding:11px 12px;border-bottom:1px solid var(--line-soft);text-align:left;font-size:12px}.audit-table-wrap th{color:var(--subtle);font-size:10px}.audit-table-wrap td small{display:block;color:var(--muted)}.audit-action{padding:5px 8px;border-radius:8px;color:var(--blue);background:var(--soft-blue);font-weight:760}
.cpp-revenue-workspace{display:grid;grid-template-columns:238px minmax(0,1fr);gap:14px;align-items:start}.revenue-ledger{position:sticky;top:74px;margin:0;padding:10px}.revenue-search{margin-bottom:9px}.revenue-list{display:grid;gap:5px}.revenue-list button{width:100%;display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:8px;min-height:72px;padding:7px 8px;border:1px solid transparent;border-radius:13px;background:transparent;text-align:left}.revenue-list button.active{border-color:#c3d5ff;background:var(--soft-blue)}.revenue-list strong,.revenue-list small{display:block;overflow-wrap:anywhere}.revenue-list small{margin-top:3px;color:var(--muted);font-size:10px}.revenue-list>b{font-size:12px}.revenue-main{display:grid;gap:14px;min-width:0}.revenue-hero{display:grid;grid-template-columns:minmax(0,1fr) auto;position:relative;margin:0;padding-bottom:58px;overflow:hidden;background:linear-gradient(135deg,rgba(255,255,255,.96),rgba(238,245,255,.9))}.hero-meta{display:flex;gap:9px;color:var(--muted);font-size:11px}.accounting-state{color:var(--teal);font-weight:760}.accounting-state i{display:inline-block;width:6px;height:6px;margin-right:5px;border-radius:50%;background:currentColor}.revenue-hero h2{margin-top:8px;font-size:26px}.campaign-total{text-align:right}.campaign-total small,.campaign-total span{display:block;color:var(--muted);font-size:11px}.campaign-total strong{display:block;margin:5px 0;font-size:30px;color:var(--blue)}.campaign-foot{position:absolute;left:0;right:0;bottom:0;display:flex;gap:20px;padding:14px 20px;border-top:1px solid var(--line-soft);color:var(--muted);font-size:11px}.revenue-analytics{display:grid;grid-template-columns:minmax(0,1fr) 330px;gap:14px}.revenue-chart,.revenue-focus{margin:0}.headline-metric{text-align:right}.headline-metric small{display:block;color:var(--muted);font-size:10px}.headline-metric strong{font-size:22px;color:var(--blue)}.vertical-chart{height:310px;display:flex;align-items:flex-end;gap:16px;padding:30px 10px 10px;border-bottom:1px solid var(--border)}.column-item{height:100%;display:grid;grid-template-rows:auto 1fr auto auto;justify-items:center;flex:1;min-width:42px;font-size:10px}.column-item>i{width:42px;height:100%;display:flex;align-items:flex-end;border-radius:8px;background:var(--soft-blue);overflow:hidden}.column-item em{width:100%;display:block;background:linear-gradient(180deg,var(--blue),var(--violet))}.column-item strong{max-width:90px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.column-item small{color:var(--muted)}.revenue-focus h2{margin:5px 0 18px}.focus-metrics{display:grid;gap:10px}.focus-metrics article{padding:14px;border:1px solid var(--line-soft);border-radius:14px;background:#fff}.focus-metrics small,.focus-metrics p{color:var(--muted);font-size:11px}.focus-metrics strong{display:block;margin:4px 0;font-size:24px}.focus-metrics em{font-size:12px;font-style:normal}
.management-overview{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(360px,.8fr);gap:14px;margin-bottom:14px}.invitation-card,.runtime-quick-card{margin:0}.invitation-card{display:flex;align-items:center;justify-content:space-between;gap:20px}.invitation-card p,.runtime-quick-card span{color:var(--muted);font-size:12px}.invitation-value{display:grid;grid-template-columns:1fr auto;align-items:center;gap:7px}.invitation-value small{grid-column:1/-1;color:var(--muted)}.invitation-value code{padding:9px 11px;border-radius:9px;background:var(--soft-blue)}.runtime-quick-card{display:grid;grid-template-columns:48px minmax(0,1fr) auto;align-items:center;gap:12px}.runtime-logo{width:48px;height:48px;display:grid;place-items:center;border-radius:14px;color:#fff!important;background:linear-gradient(135deg,var(--blue),var(--violet));font-weight:900}.runtime-quick-card strong,.runtime-quick-card small{display:block}.cpp-management-workspace{display:grid;grid-template-columns:238px minmax(0,1fr);gap:14px;align-items:start}.management-ledger{position:sticky;top:74px;margin:0;padding:10px}.management-ledger button>b{color:var(--muted);font-size:20px}.management-main{min-width:0}.management-panel{margin:0}.management-panel-head{align-items:center;margin-bottom:14px}.management-panel-head>span{padding:5px 9px;border-radius:9px;color:var(--blue);background:var(--soft-blue);font-size:11px;font-weight:800}.manager-list{display:grid}.manager-list button{display:grid;grid-template-columns:42px minmax(0,1.4fr) .6fr .8fr auto;align-items:center;gap:10px;min-height:68px;padding:9px;border:0;border-bottom:1px solid var(--line-soft);background:transparent;text-align:left}.manager-list button.active{background:var(--soft-blue)}.avatar{width:38px;height:38px;display:grid;place-items:center;border-radius:12px;color:#fff;background:linear-gradient(135deg,var(--blue),var(--violet));font-weight:800}.manager-list small{display:block;color:var(--muted);font-size:10px}.manager-list em{color:var(--muted);font-size:20px}.runtime-detail dl{display:grid;grid-template-columns:1fr 1fr;gap:10px}.runtime-detail dl div{padding:14px;border:1px solid var(--line-soft);border-radius:13px}.runtime-detail dt{color:var(--muted);font-size:11px}.runtime-detail dd{margin:5px 0 0;overflow-wrap:anywhere;font-size:13px}.isolation-grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}.isolation-grid article{padding:18px;border:1px solid var(--line-soft);border-radius:15px;background:linear-gradient(135deg,#fff,var(--soft-blue))}.isolation-grid p{margin-top:5px;color:var(--muted);font-size:12px}
.cpp-drawer{position:fixed;top:76px;right:12px;bottom:12px;z-index:72;width:min(520px,calc(100vw - 24px));display:grid;grid-template-rows:auto minmax(0,1fr);overflow:hidden;border:1px solid rgba(191,205,231,.86);border-radius:20px;background:rgba(255,255,255,.98);box-shadow:0 24px 64px rgba(17,26,43,.22)}.cpp-drawer.side-left{right:auto;left:12px}.cpp-drawer header{display:flex;justify-content:space-between;gap:16px;padding:19px 20px 16px;border-bottom:1px solid var(--line-soft);background:linear-gradient(135deg,#fff,var(--soft-blue))}.cpp-drawer header h2{margin:2px 0;font-size:20px}.cpp-drawer header span{color:var(--muted);font-size:12px}.cpp-drawer header button{width:44px;height:44px;border:1px solid var(--border);border-radius:12px;background:#fff;color:var(--muted);font-size:24px}.cpp-drawer-body{min-height:0;overflow:auto;padding:18px 20px}.cpp-drawer pre{min-height:300px;padding:14px;border-radius:13px;background:#131d31;color:#d7e2f2;font:12px/1.65 ui-monospace,monospace;white-space:pre-wrap}.drawer-task-list{display:grid;gap:9px}.drawer-task-list article{display:flex;justify-content:space-between;gap:10px;padding:12px;border:1px solid var(--line-soft);border-radius:12px}.drawer-task-list span{display:block;color:var(--muted);font-size:11px}.push-options{display:grid;align-content:start;gap:10px}.push-options label{display:flex;align-items:center;gap:10px;padding:12px;border:1px solid var(--line-soft);border-radius:13px}.push-options label span{display:grid}.push-options small{color:var(--muted)}.cpp-drawer-enter-active,.cpp-drawer-leave-active{transition:transform .22s ease,opacity .18s ease}.cpp-drawer-enter-from,.cpp-drawer-leave-to{transform:translateX(28px);opacity:0}.cpp-drawer.side-left.cpp-drawer-enter-from,.cpp-drawer.side-left.cpp-drawer-leave-to{transform:translateX(-28px)}
.cpp-login-drawer{width:min(460px,calc(100vw - 24px))}.cpp-login-body{display:flex;flex-direction:column;gap:18px}.cpp-login-methods{display:grid;grid-template-columns:1fr 1fr;gap:4px;padding:4px;border:1px solid rgba(36,87,214,.12);border-radius:13px;background:var(--soft-blue)}.cpp-login-methods button{min-height:44px;border:0;border-radius:10px;color:var(--muted);background:transparent;font:750 13px/1 inherit;cursor:pointer}.cpp-login-methods button.active{color:#fff;background:linear-gradient(135deg,var(--blue),var(--violet));box-shadow:0 7px 16px rgba(36,87,214,.18)}.cpp-login-methods button:focus-visible,.cpp-login-field input:focus-visible,.cpp-code-input>button:focus-visible,.cpp-password-input>button:focus-visible{outline:3px solid rgba(36,87,214,.2);outline-offset:2px}.cpp-login-form{display:grid;align-content:start;gap:17px;min-height:100%}.cpp-login-field{display:grid;gap:7px;color:var(--ink);font-size:13px;font-weight:750}.cpp-login-field>small{color:var(--muted);font-size:12px;font-weight:500;line-height:1.5}.cpp-login-field>input,.cpp-password-input,.cpp-code-input{min-height:46px;border:1px solid rgba(36,87,214,.18);border-radius:12px;background:#fff}.cpp-login-field>input{width:100%;padding:0 13px;color:var(--ink);font:600 14px/1.4 inherit}.cpp-login-field>input:disabled,.cpp-password-input:has(input:disabled),.cpp-code-input:has(input:disabled){opacity:.5;cursor:wait}.cpp-password-input{display:grid;grid-template-columns:minmax(0,1fr) 44px;align-items:center;overflow:hidden}.cpp-password-input input,.cpp-code-input input{width:100%;min-width:0;height:44px;padding:0 13px;border:0;outline:0;color:var(--ink);background:transparent;font:600 14px/1.4 inherit}.cpp-password-input>button{width:44px;height:44px;display:grid;place-items:center;border:0;border-left:1px solid var(--line-soft);color:var(--muted);background:transparent;cursor:pointer}.cpp-password-input>button svg{width:18px!important;height:18px}.cpp-code-input{display:grid;grid-template-columns:minmax(0,1fr) 120px;align-items:center;overflow:hidden}.cpp-code-input>button{align-self:stretch;border:0;border-left:1px solid var(--line-soft);color:var(--blue);background:var(--soft-blue);font:750 12px/1.25 inherit;cursor:pointer}.cpp-code-input>button:disabled,.cpp-password-input>button:disabled{opacity:.45;cursor:not-allowed}.cpp-login-message{margin:0;padding:11px 12px;border:1px solid rgba(36,87,214,.16);border-radius:11px;color:var(--blue);background:var(--soft-blue);font-size:12px;line-height:1.5}.cpp-login-message.error{border-color:rgba(169,70,117,.2);color:var(--danger);background:rgba(169,70,117,.06)}.cpp-login-message.success{border-color:rgba(15,159,154,.2);color:var(--teal);background:var(--soft-teal)}.cpp-login-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:auto;padding-top:5px}.cpp-login-actions .btn{min-height:44px;min-width:96px}.cpp-login-actions .btn:disabled{opacity:.45;cursor:not-allowed}
.cpp-password-input input::-ms-reveal,.cpp-password-input input::-ms-clear{display:none}
.campaign-scope-control .ui-select,.request-search-row .ui-select,.page-size .ui-select{width:100%;min-height:34px;border-radius:8px;background:#fff}

/* 与 B 站业务共用同一套字号、图标和组件密度。 */
.cpp-business-page :deep(.ui-select){font-family:inherit}
.cpp-business-page .title-actions svg{width:17px;height:17px}
.cpp-console-page .title-actions svg{width:18px;height:18px}
.cpp-management-page .title-actions svg{width:16px;height:16px}
.cpp-management-page .cpp-title-line h1{font-size:clamp(25px,2.2vw,32px);line-height:1.2;letter-spacing:-.02em}
.request-control-title svg{width:18px;height:18px}
.request-control-title b{min-width:22px;height:22px;display:grid;place-items:center;padding:0 6px}
.scope-icon svg{width:16px;height:16px}
.campaign-scope-control .ui-select,.request-search-row .ui-select,.page-size .ui-select,.cpp-search input{font-size:12px}
.cpp-pagination{min-height:50px;padding:8px 6px;color:var(--subtle);font-size:11px}
.cpp-pagination nav>span{min-width:74px;text-align:center}
.cpp-pagination button{width:32px;height:32px;display:grid;place-items:center;padding:0;border-radius:8px}
.cpp-pagination button svg{width:15px;height:15px;stroke-width:2}
.cpp-accounts-page .directory-head h2{font-size:19px}
.cpp-accounts-page .directory-list button{grid-template-columns:36px minmax(0,1fr) auto;min-height:58px;padding:8px 9px;border-radius:12px}
.cpp-accounts-page .directory-list strong{font-size:13px}
.cpp-accounts-page .directory-list small{font-size:11px}
.directory-icon{width:36px;height:36px;border-radius:11px}
.directory-icon svg{width:17px;height:17px}
.summary-icon{width:38px;height:38px;border-radius:11px}
.summary-icon svg{width:20px;height:20px}
.activity-summary h2{font-size:20px}
.account-kpis{gap:5px}
.account-kpis span{min-width:66px;display:flex;align-items:baseline;justify-content:center;gap:3px;padding:7px;border:1px solid var(--border);border-radius:9px;background:rgba(255,255,255,.72);text-align:center}
.account-kpis strong{font-size:17px;line-height:1}
.account-kpis small{order:2;font-size:10px}
.account-row.table-head{min-height:36px;font-size:12px}
.account-row>span{font-size:12px}
.account-name b{font-size:14px;line-height:1.3}
.row-actions{justify-content:center;gap:4px}
.icon-action{width:32px;min-width:32px;height:32px;min-height:32px;padding:7px}
.icon-action svg{width:17px!important;height:17px}
.cpp-audit-page .analytics-head h2{font-size:19px}
.cpp-audit-page .analytics-head p{font-size:12px}
.metric-icon{width:36px;height:36px;flex:0 0 auto;border-radius:11px}
.metric-icon svg{width:18px;height:18px}
.analytics-kpi small{font-size:12px}
.analytics-kpi strong{font-size:26px}
.analytics-kpi.success strong{font-size:42px}
.analytics-kpi p{font-size:10px}
.cpp-audit-page .panel-head h2{font-size:20px}
.cpp-audit-page .count-badge{font-size:14px}
.audit-campaign-list>button strong{font-size:15px}
.audit-campaign-list time,.audit-campaign-list small{font-size:13px}
.audit-table-wrap th{font-size:12px}
.audit-table-wrap td{font-size:12px}
.cpp-revenue-page .revenue-ledger{padding:10px 8px 8px;border-radius:17px}
.cpp-revenue-page .revenue-ledger .directory-head{min-height:36px;padding:0 8px}
.cpp-revenue-page .revenue-ledger .directory-head h2{font-size:12px;color:#526078}
.cpp-revenue-page .revenue-list strong,.cpp-revenue-page .revenue-list small,.cpp-revenue-page .revenue-list>b{font-size:12px}
.revenue-hero{min-height:238px;display:flex;align-items:center;justify-content:space-between;gap:26px;padding:28px 30px 58px}
.hero-meta{font-size:12px}
.revenue-hero h2{margin:15px 0 7px;font-size:clamp(25px,2.5vw,36px);line-height:1.2}
.campaign-total{min-width:220px;padding:12px 0 12px 24px;border-left:1px solid rgba(49,91,216,.18)}
.campaign-total small,.campaign-total span{font-size:12px;line-height:1.5}
.campaign-total strong{font-size:31px}
.campaign-foot{min-height:48px;padding:8px 30px;align-items:center;font-size:12px}
.chart-head h2{font-size:18px}
.chart-head p,.headline-metric small{font-size:12px}
.headline-metric strong{font-size:20px}
.column-item>span,.column-item strong,.column-item small{font-size:12px}
.cpp-management-page .management-overview{grid-template-columns:minmax(0,1.3fr) minmax(330px,.7fr)}
.cpp-management-page .invitation-card,.cpp-management-page .runtime-quick-card{min-height:126px;padding:17px 20px;border-color:rgba(36,87,214,.12);box-shadow:0 13px 35px rgba(33,68,135,.07)}
.cpp-management-page .invitation-card{overflow:hidden;background:radial-gradient(circle at 84% 14%,rgba(112,87,232,.11),transparent 30%),linear-gradient(135deg,#fff 0%,#f3f7ff 100%)}
.cpp-management-page .invitation-copy{min-width:0}
.cpp-management-page .invitation-copy .eyebrow{margin:0 0 5px;color:var(--blue);font-size:12px;font-weight:800;letter-spacing:.08em;text-transform:uppercase}
.cpp-management-page .invitation-card h2{margin:0 0 4px;font-size:18px;line-height:1.3}
.cpp-management-page .invitation-card p{max-width:480px;font-size:12px;line-height:1.5}
.cpp-management-page .invitation-value{min-width:190px;display:flex;flex:0 0 auto;flex-direction:column;align-items:flex-end;gap:5px;padding-left:18px;border-left:1px solid rgba(36,87,214,.14);text-align:right}
.cpp-management-page .invitation-value small{grid-column:auto;font-size:12px;font-weight:700}
.cpp-management-page .invitation-value code{padding:0;border:0;color:var(--blue);background:transparent;font-family:inherit;font-size:clamp(22px,2vw,27px);line-height:1.15;letter-spacing:.1em}
.cpp-management-page .invitation-value .btn{min-height:34px;padding-inline:11px;font-size:12px}
.cpp-management-page .runtime-quick-card{grid-template-columns:44px minmax(0,1fr) auto;align-content:center;gap:10px 12px;padding-inline:18px}
.cpp-management-page .runtime-logo{width:44px;height:44px;border-radius:13px}
.cpp-management-page .runtime-quick-copy{min-width:0;display:grid;gap:3px}
.cpp-management-page .runtime-quick-copy small{color:var(--muted);font-size:12px}
.cpp-management-page .runtime-quick-copy strong{overflow:hidden;font-size:15px;text-overflow:ellipsis;white-space:nowrap}
.cpp-management-page .runtime-quick-copy span{color:var(--subtle);font-size:12px;line-height:1.45}
.cpp-management-page .management-workspace{grid-template-columns:238px minmax(0,1fr)}
.cpp-management-page .management-ledger{padding:10px;border-color:rgba(36,87,214,.1);box-shadow:0 12px 32px rgba(33,68,135,.06)}
.cpp-management-page .ledger-head{min-height:auto;padding:8px 9px 12px}
.cpp-management-page .ledger-head h2{font-size:14px}
.cpp-management-page .ledger-head span{min-width:24px;height:24px;padding:0}
.cpp-management-page .ledger-list{display:grid;gap:5px}
.cpp-management-page .ledger-list button{grid-template-columns:36px minmax(0,1fr) 15px;min-height:67px;gap:10px;padding:10px;border-radius:12px}
.cpp-management-page .ledger-icon{width:36px;height:36px;border-radius:10px}
.cpp-management-page .ledger-icon :deep(svg){width:18px;height:18px}
.cpp-management-page .ledger-arrow{width:15px;height:15px;color:var(--subtle)}
.cpp-management-page .ledger-copy{min-width:0;display:grid;gap:3px}
.cpp-management-page .ledger-copy strong{font-size:13px}
.cpp-management-page .ledger-copy small{font-size:12px}
.cpp-management-page .management-main{display:grid;gap:14px}
.cpp-management-page .management-panel{padding:0;overflow:hidden;border-color:rgba(36,87,214,.1);box-shadow:0 12px 32px rgba(33,68,135,.06)}
.cpp-management-page .management-panel-head{min-height:88px;margin:0;padding:18px 20px;border-bottom:1px solid var(--line-soft)}
.cpp-management-page .management-panel-head h2{font-size:18px;line-height:1.35}
.cpp-management-page .management-panel-head p{margin:5px 0 0;font-size:13px;line-height:1.55}
.cpp-management-page .manager-list button{min-height:78px;padding:13px 20px;font-size:13px}
.cpp-management-page .manager-list small{font-size:12px;line-height:1.45}
.cpp-management-page .avatar{width:36px;height:36px;border-radius:10px}
.cpp-management-page .runtime-detail dl,.cpp-management-page .isolation-grid{padding:20px}
.cpp-management-page .runtime-detail dt{font-size:12px}
.cpp-management-page .runtime-detail dd{font-size:13px}
.cpp-drawer .drawer-close{width:44px;height:44px;min-width:44px;display:grid;place-items:center;padding:0;border-radius:12px;font-size:0}
.cpp-drawer .drawer-close svg{width:19px;height:19px}

/* CPP 账号页严格复用 B 站账号页的侧栏与工具栏尺寸。 */
.cpp-accounts-page{--cpp-account-sidebar-width:280px;font-size:inherit}
.cpp-accounts-page .cpp-directory-layout{grid-template-columns:var(--cpp-account-sidebar-width) minmax(0,1fr)}
.cpp-accounts-page .cpp-directory,.cpp-accounts-page .cpp-account-main{padding:0;overflow:hidden}
.cpp-accounts-page .directory-head{min-height:78px;gap:10px;padding:14px 16px;border-bottom:1px solid var(--border)}
.cpp-accounts-page .directory-head>span{display:grid;place-items:center;min-width:28px;height:28px;padding:0;border-radius:9px}
.cpp-accounts-page .directory-list{gap:4px;padding:10px}
.cpp-accounts-page .activity-root,.cpp-accounts-page .activity-main{grid-template-columns:36px minmax(0,1fr) auto;min-height:58px;padding:8px 9px;border-radius:12px}
.cpp-accounts-page .activity-tree{min-width:0}
.cpp-accounts-page .activity-tree-row{display:grid;grid-template-columns:minmax(0,1fr) 34px;align-items:stretch;gap:2px;border-radius:12px}
.cpp-accounts-page .activity-tree-row.childActive .activity-main{color:var(--blue);background:rgba(238,245,255,.62)}
.cpp-accounts-page .activity-expand{display:grid;place-items:center;width:34px;min-height:44px;padding:0;border:0;border-radius:9px;color:var(--subtle);background:transparent}
.cpp-accounts-page .activity-expand:hover{color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-expand svg{width:14px;height:14px;transition:transform .18s ease}
.cpp-accounts-page .activity-expand svg.expanded{transform:rotate(90deg)}
.cpp-accounts-page .activity-batches{display:grid;gap:2px;margin:2px 8px 5px 27px;padding-left:13px;border-left:1px solid rgba(36,87,214,.18)}
.cpp-accounts-page .activity-batches button{display:grid;grid-template-columns:8px minmax(0,1fr) auto;align-items:center;gap:8px;min-height:40px;padding:5px 8px;border:0;border-radius:9px;color:var(--muted);background:transparent;text-align:left}
.cpp-accounts-page .activity-batches button:hover{color:var(--ink);background:rgba(238,245,255,.58)}
.cpp-accounts-page .activity-batches button.active{color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-batches button>span:nth-child(2){min-width:0;display:grid;gap:1px}
.cpp-accounts-page .activity-batches strong,.cpp-accounts-page .activity-batches small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.cpp-accounts-page .activity-batches strong{font-size:11px}.cpp-accounts-page .activity-batches small{color:var(--subtle);font-size:9px}.cpp-accounts-page .activity-batches b{color:var(--subtle);font-size:10px}
.cpp-accounts-page .batch-dot{width:6px;height:6px;border-radius:50%;background:var(--blue);box-shadow:0 0 0 3px rgba(36,87,214,.09)}
.cpp-accounts-page .activity-icon{display:grid;place-items:center;width:36px;height:36px;border-radius:11px;color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-icon svg{width:17px;height:17px}.cpp-accounts-page .activity-icon.violet{color:var(--violet);background:var(--soft-violet)}.cpp-accounts-page .activity-icon.teal{color:var(--teal);background:var(--soft-teal)}.cpp-accounts-page .activity-icon.cyan{color:#1687a4;background:rgba(43,187,216,.12)}.cpp-accounts-page .activity-icon.muted{color:var(--muted);background:rgba(107,114,128,.11)}
.cpp-accounts-page .activity-copy{min-width:0;display:grid;gap:2px}.cpp-accounts-page .activity-copy strong,.cpp-accounts-page .activity-copy small{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cpp-accounts-page .activity-copy strong{font-size:13px}.cpp-accounts-page .activity-copy small{color:var(--subtle);font-size:11px}
.cpp-accounts-page .account-main-head{min-height:72px;gap:14px;padding:10px 18px;border-bottom:1px solid var(--border)}
.cpp-accounts-page .account-toolbar{display:flex;align-items:center;gap:8px;margin:0;padding:9px 18px;border-bottom:1px solid rgba(218,228,240,.72)}
.cpp-accounts-page .owner-compact-filter{min-width:230px;display:flex;align-items:center;border:1px solid var(--border);border-radius:10px;background:#fff}
.cpp-accounts-page .owner-compact-filter>span{display:inline-flex;align-items:center;gap:5px;padding:0 9px;color:var(--blue);font-size:10px;font-weight:760;white-space:nowrap}
.cpp-accounts-page .owner-compact-filter svg{width:15px;height:15px;fill:none;stroke:currentColor;stroke-width:1.8}
.cpp-accounts-page .owner-compact-filter .ui-select{min-width:0;flex:1;min-height:36px;border:0;border-left:1px solid var(--border);border-radius:0 9px 9px 0;color:var(--ink);background:#fff;font-size:11px;font-weight:650}
.cpp-accounts-page .account-search{width:min(336px,31vw)}
.cpp-accounts-page .account-search .sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.cpp-accounts-page .account-search input{min-height:38px;border-radius:12px;font-size:12px}
.cpp-accounts-page .status-filter{display:flex;gap:3px;padding:3px;border:1px solid var(--border);border-radius:10px;background:rgba(246,249,252,.8)}
.cpp-accounts-page .status-filter button{min-height:30px;padding:4px 10px;border-radius:7px;color:var(--muted);background:transparent;font-size:11px;font-weight:700}
.cpp-accounts-page .status-filter button.active{color:var(--blue);background:#fff;box-shadow:0 2px 7px rgba(32,54,86,.08)}
.cpp-accounts-page .page-size{margin-left:auto;display:flex;align-items:center;gap:6px;color:var(--subtle);font-size:10px}
.cpp-accounts-page .page-size .ui-select{min-width:88px;min-height:34px;border-radius:9px;color:var(--ink);background:#fff;font-size:11px}
.cpp-accounts-page .cpp-account-table{margin:0 18px}
.cpp-accounts-page .row-actions{justify-content:center;flex-wrap:nowrap;gap:4px}.cpp-accounts-page .row-actions .icon-action{width:32px;min-width:32px;min-height:32px;height:32px;padding:7px}.cpp-accounts-page .refresh-action.loading svg{animation:cpp-spin .8s linear infinite}.cpp-accounts-page .delete-action{color:#b73d4c}.cpp-accounts-page .delete-action:hover:not(:disabled){border-color:rgba(183,61,76,.28);background:rgba(183,61,76,.07)}
.cpp-accounts-page .cpp-pagination{margin-top:0;padding:8px 18px}
@media(max-width:980px){.cpp-accounts-page .cpp-directory-layout{grid-template-columns:1fr}.cpp-accounts-page .cpp-directory{position:static}.cpp-accounts-page .directory-head{display:none}.cpp-accounts-page .directory-list{display:flex;align-items:flex-start;overflow-x:auto;scrollbar-width:none}.cpp-accounts-page .directory-list::-webkit-scrollbar{display:none}.cpp-accounts-page .directory-list>button{min-width:178px;flex:0 0 178px}.cpp-accounts-page .directory-list>.activity-tree{min-width:220px;flex:0 0 220px}.cpp-accounts-page .account-toolbar{align-items:stretch;flex-wrap:wrap}.cpp-accounts-page .owner-compact-filter{min-width:230px}.cpp-accounts-page .account-search{width:min(100%,360px);flex:1}}
@media(max-width:720px){.cpp-accounts-page .account-main-head{min-height:66px;padding-inline:12px}.cpp-accounts-page .owner-compact-filter{width:100%;min-width:0}.cpp-accounts-page .owner-compact-filter .ui-select{min-height:44px}.cpp-accounts-page .account-toolbar{gap:7px;padding-inline:12px}.cpp-accounts-page .account-search{width:100%;flex:1 0 100%}.cpp-accounts-page .account-search input{min-height:44px;font-size:16px}.cpp-accounts-page .status-filter{order:3;max-width:100%;overflow-x:auto}.cpp-accounts-page .status-filter button{min-height:38px;flex:0 0 auto}.cpp-accounts-page .page-size{order:2;margin-left:auto}.cpp-accounts-page .page-size .ui-select{min-height:44px}.cpp-accounts-page .cpp-account-table{margin-inline:12px}.cpp-accounts-page .row-actions .icon-action{width:44px;min-width:44px;height:44px}}
@media(max-width:1280px){.cpp-console-workspace{grid-template-columns:1fr}.cpp-live-log-panel{position:static}.audit-analytics-grid{grid-template-columns:1fr}.metric-mosaic{grid-template-columns:repeat(3,1fr)}.analytics-kpi:first-child{grid-column:auto}.revenue-analytics{grid-template-columns:1fr}}
@media(max-width:1180px){.cpp-dashboard-top{grid-template-columns:1fr}.task-view-card{width:100%}.task-view-grid{grid-template-columns:repeat(4,1fr)}.campaign-control-grid{grid-template-columns:minmax(0,1.25fr) minmax(390px,.75fr)}}
@media(max-width:920px){.cpp-management-page .management-overview,.cpp-management-page .management-workspace{grid-template-columns:1fr}.cpp-management-page .invitation-card,.cpp-management-page .runtime-quick-card{min-height:auto}.cpp-management-page .management-ledger{position:static}.cpp-management-page .ledger-list{grid-template-columns:repeat(3,minmax(0,1fr))}.cpp-management-page .ledger-list button{min-height:76px;grid-template-columns:32px minmax(0,1fr)}.cpp-management-page .ledger-icon{width:32px;height:32px}.cpp-management-page .ledger-arrow{display:none}}
@media(max-width:900px){.campaign-control-grid,.cpp-directory-layout,.cpp-audit-workspace,.cpp-revenue-workspace,.cpp-management-workspace,.management-overview{grid-template-columns:1fr}.cpp-directory,.audit-campaign-list,.revenue-ledger,.management-ledger{position:static}.directory-list,.management-ledger nav{grid-template-columns:repeat(2,1fr)}.cpp-task-grid{grid-template-columns:repeat(2,1fr)}.revenue-analytics{grid-template-columns:1fr}.account-toolbar{grid-template-columns:1fr 1fr}.account-toolbar .cpp-search{grid-column:1/-1}}
@media(max-width:720px){.cpp-management-page .management-overview{gap:10px;margin-bottom:10px}.cpp-management-page .invitation-card{align-items:stretch;gap:16px;padding:19px}.cpp-management-page .invitation-value{min-width:0;align-items:stretch;padding:14px 0 0;border-top:1px solid rgba(36,87,214,.14);border-left:0;text-align:left}.cpp-management-page .invitation-value code{font-size:24px}.cpp-management-page .runtime-quick-card{grid-template-columns:48px minmax(0,1fr);padding:18px}.cpp-management-page .runtime-quick-card>.state{grid-column:1/-1;justify-content:center;width:100%;min-height:36px}.cpp-management-page .management-workspace,.cpp-management-page .management-main{gap:10px}.cpp-management-page .management-ledger{padding:8px}.cpp-management-page .ledger-head{display:none}.cpp-management-page .ledger-list{grid-template-columns:1fr}.cpp-management-page .ledger-list button{min-height:64px}.cpp-management-page .ledger-copy small{white-space:normal}.cpp-management-page .management-panel-head{min-height:auto;align-items:stretch;flex-direction:column;gap:13px;padding:16px}.cpp-management-page .manager-list button{grid-template-columns:36px minmax(0,1fr) auto;gap:10px;padding:14px}.cpp-management-page .manager-list button>span:nth-child(4){grid-column:2/-1}.cpp-management-page .manager-list .manager-row-arrow{display:none}}
@media(max-width:700px){.cpp-page-title{display:grid;align-items:start}.title-actions{display:grid;grid-template-columns:auto 1fr 1fr;width:100%}.cpp-title-line h1{font-size:25px}.task-view-grid{grid-template-columns:repeat(2,1fr)}.campaign-control-grid{grid-template-columns:1fr}.campaign-spotlight{min-height:268px;grid-template-columns:1fr}.campaign-copy{padding:20px 17px 10px}.campaign-copy h2{white-space:normal}.campaign-countdown{display:flex;align-items:center;justify-content:space-between;padding:12px 17px 59px;border-top:1px solid rgba(36,87,214,.1);border-left:0;text-align:left}.request-search-row{grid-template-columns:1fr}.cpp-task-grid{grid-template-columns:1fr}.cpp-live-log{min-height:360px}.cpp-directory-layout,.cpp-audit-workspace,.cpp-revenue-workspace,.cpp-management-workspace{grid-template-columns:1fr}.directory-list,.management-ledger nav{grid-template-columns:1fr}.account-main-head,.audit-detail-head,.chart-head,.invitation-card,.revenue-hero{align-items:stretch;flex-direction:column;display:flex}.account-kpis{justify-content:flex-start}.account-kpis span{text-align:left}.account-toolbar{grid-template-columns:1fr}.account-toolbar .cpp-search{grid-column:auto}.metric-mosaic{grid-template-columns:1fr}.analytics-kpi:first-child{grid-column:auto}.audit-bars{gap:7px;padding-inline:5px}.cpp-revenue-workspace,.revenue-analytics{grid-template-columns:1fr}.vertical-chart{overflow-x:auto}.management-overview{grid-template-columns:1fr}.invitation-value{grid-template-columns:1fr}.runtime-detail dl,.isolation-grid{grid-template-columns:1fr}.cpp-drawer,.cpp-drawer.side-left{top:auto;right:0;left:0;bottom:0;width:100%;max-height:88dvh;border-radius:20px 20px 0 0}.cpp-login-body{padding:16px}.cpp-login-field>input,.cpp-password-input input,.cpp-code-input input{font-size:16px}.cpp-login-actions{display:grid;grid-template-columns:1fr 1fr}.cpp-drawer-enter-from,.cpp-drawer-leave-to,.cpp-drawer.side-left.cpp-drawer-enter-from,.cpp-drawer.side-left.cpp-drawer-leave-to{transform:translateY(28px)}}
@media(prefers-reduced-motion:reduce){.spinning{animation:none}.cpp-drawer-enter-active,.cpp-drawer-leave-active,.cpp-login-methods button{transition:none}}
.cpp-audit-review{display:grid;gap:14px}.cpp-audit-analytics-grid{display:grid;grid-template-columns:minmax(620px,2.15fr) minmax(330px,1fr);gap:12px;align-items:stretch}.cpp-order-time-panel{min-width:0;min-height:500px;margin:0;padding:17px 18px 13px;overflow:hidden}.cpp-audit-analytics-head{min-height:52px;display:flex;align-items:flex-start;justify-content:space-between;gap:18px}.cpp-audit-analytics-head h2,.cpp-audit-breakdown-head h2{margin:0 0 2px;font-size:19px;letter-spacing:-.02em}.cpp-audit-analytics-head>div>p:last-child{margin:0;color:var(--muted);font-size:12px}.cpp-audit-peak{min-width:172px;display:grid;gap:1px;padding:8px 11px;border-left:3px solid var(--blue);border-radius:0 10px 10px 0;background:var(--soft-blue)}.cpp-audit-peak small{color:var(--muted);font-size:11px}.cpp-audit-peak b{font-size:12px;font-variant-numeric:tabular-nums}.cpp-audit-time-filter{min-height:82px;display:flex;align-items:center;gap:8px 10px;margin-top:7px;padding:8px;border:1px solid var(--line-soft);border-radius:14px;background:#f7f9fc}.cpp-audit-time-modes{min-height:44px;display:flex;flex:0 0 auto;align-items:center;padding:3px;border:1px solid var(--border);border-radius:10px;background:#edf2f8}.cpp-audit-time-modes button,.cpp-audit-breakdown-tabs button{min-height:44px;padding:6px 11px;border:0;border-radius:7px;color:var(--muted);background:transparent;font-size:12px;font-weight:750}.cpp-audit-time-modes button.active,.cpp-audit-breakdown-tabs button.active{color:var(--blue);background:#fff;box-shadow:0 3px 10px rgba(35,57,91,.1)}.cpp-audit-time-fields{width:190px}.cpp-audit-time-fields.range{width:min(390px,100%);display:grid;grid-template-columns:1fr 22px 1fr;align-items:center}.cpp-audit-time-fields.range>i{height:1px;background:#c7d3e3}.cpp-audit-time-filter>p{margin:0 0 0 auto;color:var(--muted);font-size:11px;text-align:right}.cpp-audit-chart-meta{height:31px;display:flex;align-items:center;gap:15px;padding:5px 3px 1px;color:var(--muted);font-size:11px}.cpp-audit-chart-meta span{display:flex;align-items:center;gap:6px}.cpp-audit-chart-meta span i{width:18px;height:3px;border-radius:999px;background:var(--blue)}.cpp-audit-chart-meta strong{color:var(--ink);font-size:12px}.cpp-audit-chart-meta small{margin-left:auto;color:var(--subtle);font-size:11px}.cpp-audit-line-wrap{height:260px}.cpp-audit-line-chart{width:100%;height:260px;display:block;overflow:visible}.cpp-audit-line-chart .grid-line{stroke:#e5ecf5;stroke-width:1}.cpp-audit-line-chart .axis-line{stroke:#cbd6e5;stroke-width:1}.cpp-audit-line-chart .axis-label,.cpp-audit-line-chart .x-label{fill:var(--subtle);font-family:inherit;font-size:11px}.cpp-audit-line-chart .x-label{fill:var(--muted)}.cpp-audit-line-chart .chart-area{fill:url(#cppAuditAreaGradient)}.cpp-audit-line-chart .chart-series{fill:none;stroke:var(--blue);stroke-width:3;stroke-linejoin:round;stroke-linecap:round}.cpp-audit-line-chart .chart-point{fill:var(--teal);stroke:#fff;stroke-width:3}.cpp-audit-line-chart .value-label{fill:var(--ink);font-family:inherit;font-size:12px;font-weight:850;text-anchor:middle}.cpp-audit-chart-empty{height:260px;display:grid;place-items:center;align-content:center;gap:7px;border:1px solid var(--line-soft);border-radius:12px;color:var(--muted);background:#f7f9fc;text-align:center}.cpp-audit-chart-empty svg{width:38px;height:38px;color:var(--subtle)}.cpp-audit-chart-empty strong{color:var(--ink);font-size:15px}.cpp-audit-chart-empty span{font-size:12px}.cpp-audit-chart-summary{height:29px;display:flex;align-items:center;justify-content:space-between;gap:9px;padding:8px 3px 0;border-top:1px solid var(--line-soft);color:var(--muted);font-size:11px}.cpp-audit-chart-summary span{display:flex;align-items:center;gap:5px}.cpp-audit-chart-summary i{width:6px;height:6px;border-radius:50%;background:var(--blue)}.cpp-audit-chart-summary span:last-child i{background:#b96d08}.cpp-audit-chart-summary b{color:var(--ink)}
.cpp-audit-analytics-side{min-width:0;display:grid;grid-template-rows:142px 346px;gap:12px}.cpp-audit-metric-mosaic{display:grid;grid-template-columns:1.1fr .9fr;grid-template-rows:1fr 1fr;gap:8px}.cpp-audit-kpi{min-width:0;display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid rgba(255,255,255,.94);border-radius:16px;background:var(--card);box-shadow:0 10px 27px rgba(38,61,98,.065)}.cpp-audit-kpi.success{grid-row:1/3;align-items:flex-start;flex-direction:column;justify-content:center;padding:11px 12px;background:linear-gradient(145deg,var(--soft-teal),rgba(255,255,255,.97))}.cpp-audit-kpi>div{min-width:0;display:grid;grid-template-columns:1fr auto;align-items:end;gap:0 6px}.cpp-audit-kpi.success>div{display:block}.cpp-audit-kpi small{display:block;color:var(--muted);font-size:12px;font-weight:750}.cpp-audit-kpi strong{grid-column:2;grid-row:1;display:block;font-size:26px;line-height:1}.cpp-audit-kpi.success strong{margin:3px 0;font-size:42px}.cpp-audit-kpi p{grid-column:1/-1;margin:2px 0 0;overflow:hidden;color:var(--subtle);font-size:10px;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-breakdown{height:346px;margin:0;padding:15px;overflow:hidden}.cpp-audit-breakdown-head{min-height:47px;display:flex;align-items:flex-start;justify-content:space-between;gap:8px}.cpp-audit-breakdown-tabs{min-height:44px;display:flex;padding:3px;border:1px solid var(--border);border-radius:10px;background:#f5f8fc}.cpp-audit-breakdown-tabs button{padding:5px 8px}.cpp-audit-breakdown-note{height:21px;margin:3px 0 4px;overflow:hidden;color:var(--muted);font-size:11px;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-breakdown-list{height:238px;display:grid;align-content:start;gap:4px;overflow-y:auto;scrollbar-width:thin}.cpp-audit-breakdown-row{min-height:43px;display:grid;grid-template-columns:23px minmax(0,1fr) 42px 44px;gap:7px;align-items:center;padding:4px}.cpp-audit-breakdown-row>span{width:22px;height:22px;display:grid;place-items:center;border-radius:7px;color:var(--blue);background:var(--soft-blue);font-size:11px;font-weight:850}.cpp-audit-breakdown-row>div{min-width:0;display:grid;gap:4px}.cpp-audit-breakdown-row b{overflow:hidden;font-size:11px;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-breakdown-row i{height:5px;overflow:hidden;border-radius:999px;background:#edf1f6}.cpp-audit-breakdown-row em{height:100%;display:block;border-radius:inherit;background:linear-gradient(90deg,var(--blue),var(--violet))}.cpp-audit-breakdown-row>strong{font-size:11px;text-align:right}.cpp-audit-breakdown-row>small{color:var(--subtle);font-size:10px;text-align:right}.cpp-audit-breakdown-empty{height:210px;display:grid;place-items:center;color:var(--muted);font-size:12px}
.cpp-audit-workspace-v2{display:grid;grid-template-columns:286px minmax(0,1fr);gap:14px;align-items:start}.cpp-audit-campaign-panel{position:sticky;top:74px;margin:0;padding:16px 13px 12px}.cpp-audit-campaign-list-v2{display:grid;gap:8px;max-height:calc(100vh - 172px);overflow-y:auto;padding-right:2px}.cpp-audit-campaign-list-v2>button{width:100%;height:128px;display:grid;gap:4px;padding:10px;overflow:hidden;border:1px solid transparent;border-radius:14px;color:var(--ink);background:transparent;text-align:left}.cpp-audit-campaign-list-v2>button:hover{border-color:var(--border);background:rgba(255,255,255,.72)}.cpp-audit-campaign-list-v2>button.active{border-color:rgba(36,87,214,.2);background:linear-gradient(135deg,var(--soft-blue),rgba(255,255,255,.94));box-shadow:inset 3px 0 0 var(--blue)}.cpp-audit-campaign-list-v2>button>span,.cpp-audit-campaign-list-v2>button>em{display:flex;align-items:center;justify-content:space-between;gap:7px}.cpp-audit-campaign-list-v2 time{color:var(--subtle);font-size:13px}.cpp-audit-campaign-list-v2>button>strong{overflow:hidden;font-size:15px;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-campaign-list-v2>button>small{overflow:hidden;color:var(--muted);font-size:13px;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-campaign-list-v2>button>em{color:var(--muted);font-size:12px;font-style:normal}.cpp-audit-campaign-list-v2>button>em b{color:var(--ink);font-size:13px}.campaign-status{display:inline-flex;align-items:center;min-height:24px;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:800;white-space:nowrap}.campaign-status.running{color:var(--blue);background:var(--soft-blue)}.campaign-status.pending{color:#9a5c08;background:#fff4df}.campaign-status.ended{color:var(--teal);background:var(--soft-teal)}
.cpp-audit-detail-v2{min-width:0;display:grid;gap:14px}.cpp-audit-campaign-hero{min-height:122px;display:flex;align-items:center;justify-content:space-between;gap:22px;margin:0;padding:20px 22px;background:linear-gradient(125deg,rgba(255,255,255,.95),rgba(238,245,255,.9))}.cpp-audit-campaign-hero h2{margin:5px 0 3px;font-size:26px;letter-spacing:-.02em}.cpp-audit-campaign-hero p{color:var(--muted)}.cpp-audit-comparison{min-width:220px;display:grid;gap:2px;padding:11px 14px;border-left:3px solid var(--subtle);border-radius:0 11px 11px 0;background:rgba(255,255,255,.7)}.cpp-audit-comparison span,.cpp-audit-comparison small{color:var(--muted);font-size:12px}.cpp-audit-comparison strong{font-size:14px}.cpp-audit-comparison.positive{border-left-color:var(--teal)}.cpp-audit-comparison.positive strong{color:var(--teal)}.cpp-audit-comparison.negative{border-left-color:var(--danger)}.cpp-audit-comparison.negative strong{color:var(--danger)}.cpp-audit-lifecycle,.cpp-audit-manager-panel,.cpp-audit-orders-panel{margin:0}.cpp-audit-section-head{align-items:flex-start;margin-bottom:14px}.cpp-audit-section-head h2,.cpp-audit-orders-head h2{font-size:20px}.cpp-audit-section-head p:last-child{margin-top:3px;color:var(--muted);font-size:12px}.cpp-audit-lifecycle-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px}.cpp-audit-lifecycle-stage{position:relative;height:126px;display:grid;align-content:center;gap:2px;padding:10px;overflow:hidden;border:1px solid var(--line-soft);border-radius:14px;background:#f9fbfe}.cpp-audit-lifecycle-stage:not(:last-child)::after{content:"";position:absolute;z-index:2;top:50%;right:-6px;width:12px;height:12px;border-top:1px solid var(--border);border-right:1px solid var(--border);background:#fff;transform:translateY(-50%) rotate(45deg)}.cpp-audit-lifecycle-stage>span{color:var(--muted);font-size:13px;font-weight:700}.cpp-audit-lifecycle-stage strong{font-size:28px;line-height:1.1}.cpp-audit-lifecycle-stage small{color:var(--blue);font-size:13px;font-weight:760}.cpp-audit-lifecycle-stage p{margin-top:4px;color:var(--subtle);font-size:12px}.cpp-audit-lifecycle-stage.success{border-color:rgba(15,159,154,.2);background:var(--soft-teal)}.cpp-audit-lifecycle-stage.success small{color:var(--teal)}
.cpp-audit-manager-table{overflow:hidden;border:1px solid var(--border);border-radius:14px}.cpp-audit-manager-head,.cpp-audit-manager-row{display:grid;grid-template-columns:minmax(170px,1.25fr) repeat(5,minmax(70px,.55fr)) minmax(120px,.85fr);gap:10px;align-items:center}.cpp-audit-manager-head{min-height:38px;padding:0 12px;color:var(--muted);background:#f2f6fb;font-size:12px;font-weight:760}.cpp-audit-manager-row{min-height:65px;padding:9px 12px;border-top:1px solid var(--line-soft);background:rgba(255,255,255,.46)}.cpp-audit-manager-row>b{font-size:13px}.cpp-audit-manager-row .manager-name{display:flex;align-items:center;gap:9px}.cpp-audit-manager-row .manager-name>i{width:33px;height:33px;display:grid;place-items:center;border-radius:10px;color:#fff;font-style:normal;font-size:11px;font-weight:800}.cpp-audit-manager-row .manager-name>span{display:grid}.cpp-audit-manager-row .manager-name b{font-size:13px}.cpp-audit-manager-row .manager-name small{color:var(--subtle);font-size:11px}.cpp-audit-manager-row .manager-rate{display:grid;gap:3px}.cpp-audit-manager-row .manager-rate b{font-size:12px}.cpp-audit-manager-row .manager-rate i{height:6px;overflow:hidden;border-radius:999px;background:#edf1f5}.cpp-audit-manager-row .manager-rate em{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,var(--blue),var(--violet))}.cpp-audit-orders-head{align-items:center;margin-bottom:14px}.cpp-audit-orders-head .cpp-search{width:min(340px,100%)}.cpp-audit-orders-table{overflow-x:auto;border:1px solid var(--border);border-radius:14px}.cpp-audit-orders-table table{width:100%;min-width:1030px;border-collapse:collapse;table-layout:fixed}.cpp-audit-orders-table th{height:42px;padding:0 11px;color:var(--muted);background:#f2f6fb;text-align:left;font-size:12px;white-space:nowrap}.cpp-audit-orders-table td{height:67px;padding:9px 11px;border-top:1px solid var(--line-soft);font-size:12px;vertical-align:middle}.cpp-audit-orders-table tbody tr:hover td{background:#f8fbff}.cpp-audit-orders-table .order-main,.cpp-audit-orders-table .cell-stack{min-width:0;display:grid;gap:2px}.cpp-audit-orders-table .order-main>b{overflow:hidden;font:700 11px/1.4 ui-monospace,SFMono-Regular,Consolas,monospace;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-orders-table .cell-stack b,.cpp-audit-orders-table .cell-stack small{overflow:hidden;white-space:nowrap;text-overflow:ellipsis}.cpp-audit-orders-table .cell-stack small{color:var(--subtle);font-size:10px}.cpp-audit-orders-table .order-status{display:inline-flex;align-items:center;gap:5px;color:var(--teal);font-size:11px;font-weight:730}.cpp-audit-orders-table .order-status i{width:6px;height:6px;border-radius:50%;background:currentColor}.cpp-audit-orders-table .owner-chip{display:inline-flex;min-height:26px;align-items:center;padding:3px 8px;border:1px solid rgba(36,87,214,.16);border-radius:999px;color:var(--blue);background:var(--soft-blue);font-size:11px;font-weight:760}.cpp-audit-empty-page{min-height:420px;display:grid;place-items:center;align-content:center;gap:8px;text-align:center}.cpp-audit-empty-page svg{width:44px;height:44px;color:var(--subtle)}.cpp-audit-empty-page p{color:var(--muted)}
@media(max-width:1280px){.cpp-audit-analytics-grid{grid-template-columns:1fr}.cpp-audit-analytics-side{grid-template-columns:1fr 1.25fr;grid-template-rows:346px}.cpp-audit-metric-mosaic{height:346px}}
@media(max-width:980px){.cpp-audit-workspace-v2{grid-template-columns:1fr}.cpp-audit-campaign-panel{position:static}.cpp-audit-campaign-list-v2{grid-template-columns:repeat(2,minmax(0,1fr));max-height:none}.cpp-audit-lifecycle-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.cpp-audit-manager-table{overflow-x:auto}.cpp-audit-manager-head,.cpp-audit-manager-row{min-width:860px}}
@media(max-width:720px){.cpp-audit-analytics-side{grid-template-columns:1fr;grid-template-rows:auto auto}.cpp-audit-metric-mosaic{height:auto;grid-template-columns:1fr}.cpp-audit-kpi.success{grid-row:auto}.cpp-audit-time-filter{align-items:stretch;flex-direction:column}.cpp-audit-time-modes{width:100%}.cpp-audit-time-modes button{flex:1}.cpp-audit-time-fields,.cpp-audit-time-fields.range{width:100%}.cpp-audit-time-filter>p{margin-left:0;text-align:left}.cpp-audit-analytics-head,.cpp-audit-campaign-hero,.cpp-audit-orders-head{align-items:stretch;flex-direction:column}.cpp-audit-peak,.cpp-audit-comparison{min-width:0}.cpp-audit-campaign-list-v2{grid-template-columns:1fr}.cpp-audit-lifecycle-grid{grid-template-columns:1fr}.cpp-audit-line-wrap,.cpp-audit-line-chart,.cpp-audit-chart-empty{height:230px}.cpp-audit-orders-head .cpp-search{width:100%}}
.cpp-revenue-workspace-v2{display:grid;grid-template-columns:238px minmax(0,1fr);align-items:start;gap:14px}.cpp-revenue-ledger{position:sticky;top:72px;margin:0;padding:10px 8px 8px;border-radius:17px}.cpp-revenue-ledger-head{min-height:36px;padding:0 8px;display:flex;align-items:center;justify-content:space-between}.cpp-revenue-ledger-head h2{color:#526078;font-size:12px}.cpp-revenue-ledger-head span,.cpp-revenue-section-head>span{min-width:24px;min-height:24px;padding:3px 8px;display:grid;place-items:center;border-radius:999px;color:var(--blue);background:var(--soft-blue);font-size:12px;font-weight:800}.cpp-revenue-ledger-list{display:grid;gap:3px}.cpp-revenue-ledger-tree:nth-child(even)>.cpp-revenue-ledger-row:not(.childActive) .cpp-revenue-ledger-campaign:not(.active){background:#f8fafc}.cpp-revenue-ledger-row{position:relative;border:1px solid transparent;border-radius:11px}.cpp-revenue-ledger-row.childActive{border-color:#d6e1ff;background:#f4f7ff}.cpp-revenue-ledger-campaign{width:100%;min-height:72px;padding:7px 8px;display:block;border:1px solid transparent;border-radius:11px;background:transparent;text-align:left}.cpp-revenue-ledger-row.expandable .cpp-revenue-ledger-campaign{padding-right:42px}.cpp-revenue-ledger-campaign:hover,.cpp-revenue-ledger-expand:hover,.cpp-revenue-ledger-batches button:hover{background:#f2f6fc}.cpp-revenue-ledger-campaign.active{border-color:#c9d7ff;background:#edf3ff}.cpp-revenue-ledger-expand{position:absolute;top:4px;right:2px;width:40px;height:44px;display:grid;place-items:center;border:0;border-radius:10px;color:#6b7890;background:transparent}.cpp-revenue-ledger-expand svg{width:17px;height:17px;transition:transform .18s ease}.cpp-revenue-ledger-expand svg.expanded{transform:rotate(90deg)}.cpp-revenue-ledger-copy,.cpp-revenue-ledger-value{min-width:0;display:grid;gap:2px}.cpp-revenue-ledger-copy strong{color:#27364f;font-size:12px;line-height:1.3;overflow-wrap:anywhere}.cpp-revenue-ledger-copy small,.cpp-revenue-ledger-value small{color:#68778f;font-size:12px;line-height:1.25;white-space:nowrap}.cpp-revenue-ledger-value{margin-top:4px;display:flex;align-items:center;justify-content:space-between;gap:6px}.cpp-revenue-ledger-value strong{color:var(--blue);font-size:12px;white-space:nowrap}.cpp-revenue-ledger-batches{position:relative;margin:2px 7px 6px 18px;padding-left:14px;display:grid;gap:3px}.cpp-revenue-ledger-batches::before{content:"";position:absolute;top:0;bottom:0;left:4px;width:1px;background:#d8e2f5}.cpp-revenue-ledger-batches button{width:100%;min-height:54px;padding:6px 8px;display:grid;grid-template-columns:12px minmax(0,1fr) auto;align-items:center;gap:7px;border:1px solid transparent;border-radius:10px;background:transparent;text-align:left}.cpp-revenue-ledger-batches button.active{border-color:#d3dfff;background:#edf3ff}.cpp-revenue-ledger-batches .batch-dot{width:7px;height:7px;border-radius:50%;background:#a9b7ce}.cpp-revenue-ledger-batches button>span:nth-child(2){min-width:0;display:grid;gap:2px}.cpp-revenue-ledger-batches button>span:last-child{display:grid;justify-items:end;gap:2px}.cpp-revenue-ledger-batches strong,.cpp-revenue-ledger-batches small{font-size:12px}.cpp-revenue-ledger-batches small{color:#8591a5}.cpp-revenue-ledger-batches button:focus-visible,.cpp-revenue-ledger-campaign:focus-visible,.cpp-revenue-ledger-expand:focus-visible{outline:3px solid rgba(49,91,216,.24);outline-offset:1px}
.cpp-revenue-main-v2{min-width:0;display:grid;gap:14px}.cpp-revenue-current-campaign{position:relative;min-height:238px;margin:0;padding:28px 30px 58px;display:flex;align-items:center;justify-content:space-between;gap:26px;overflow:hidden;border-color:rgba(211,222,238,.88);background:linear-gradient(125deg,rgba(255,255,255,.98),rgba(237,244,255,.94))}.cpp-revenue-current-campaign::after{content:"";position:absolute;top:-150px;right:12%;width:360px;height:360px;border:1px solid rgba(49,91,216,.08);border-radius:50%;box-shadow:0 0 0 40px rgba(49,91,216,.025),0 0 0 80px rgba(49,91,216,.016);pointer-events:none}.cpp-revenue-campaign-copy{position:relative;z-index:1;min-width:0}.cpp-revenue-campaign-copy h2{max-width:650px;margin-top:12px;font-size:28px;line-height:1.3}.cpp-revenue-current-campaign .campaign-total{position:relative;z-index:1}.cpp-revenue-current-campaign .campaign-total small,.cpp-revenue-current-campaign .campaign-total span{font-size:12px}.cpp-revenue-current-campaign .campaign-total strong{font-size:34px}.cpp-revenue-current-campaign .campaign-foot{z-index:1;min-height:50px;align-items:center;font-size:12px}.cpp-revenue-current-campaign .check{margin-right:5px;color:var(--teal);font-style:normal}.cpp-revenue-analytics-layout{display:grid;grid-template-columns:minmax(520px,1.25fr) minmax(350px,.85fr);gap:14px}.cpp-revenue-primary-chart,.cpp-revenue-manager-focus{min-width:0;min-height:520px;margin:0;padding:20px 20px 14px}.cpp-revenue-primary-chart .chart-head{min-height:70px}.cpp-revenue-primary-chart .chart-head h2{font-size:20px}.cpp-revenue-primary-chart .chart-head p{margin:3px 0 0}.cpp-revenue-primary-chart .headline-metric small{font-size:12px}.cpp-revenue-primary-chart .headline-metric strong{font-size:24px}.cpp-revenue-vertical-chart{--columns:1;position:relative;height:350px;display:grid;grid-template-columns:repeat(var(--columns),minmax(62px,1fr));align-items:end;gap:12px;padding:30px 6px 0;overflow-x:auto}.cpp-revenue-chart-grid{position:absolute;inset:20px 6px 54px;display:grid;grid-template-rows:repeat(4,1fr);pointer-events:none}.cpp-revenue-chart-grid i{border-top:1px dashed #dce5f0}.cpp-revenue-column{position:relative;z-index:1;height:100%;min-width:62px;display:grid;grid-template-rows:24px minmax(0,1fr) 24px 20px;justify-items:center;gap:4px;padding:0 3px;border:0;border-radius:10px;color:var(--ink);background:transparent}.cpp-revenue-column:hover,.cpp-revenue-column.active{background:rgba(237,243,255,.72)}.cpp-revenue-column>span:first-child{font-size:11px;font-weight:760}.cpp-revenue-column>span:nth-child(2){width:42px;height:100%;display:flex;align-items:flex-end;overflow:hidden;border-radius:8px 8px 2px 2px;background:rgba(49,91,216,.08)}.cpp-revenue-column>span:nth-child(2)>i{width:100%;display:block;min-height:4px;border-radius:7px 7px 2px 2px}.cpp-revenue-column strong{max-width:100%;overflow:hidden;font-size:12px;text-overflow:ellipsis;white-space:nowrap}.cpp-revenue-column small{color:var(--muted);font-size:11px;white-space:nowrap}.cpp-revenue-chart-empty{position:absolute;inset:0;display:grid;place-items:center;color:var(--muted);font-size:12px}.cpp-revenue-chart-legend{min-height:38px;display:flex;align-items:center;border-top:1px solid var(--line-soft);color:var(--muted);font-size:12px}.cpp-revenue-chart-legend span{display:flex;align-items:center;gap:6px}.cpp-revenue-chart-legend i,.cpp-revenue-focus-chart-head>span i{width:8px;height:8px;border-radius:50%}
.cpp-revenue-manager-focus{display:grid;grid-template-rows:auto auto auto minmax(180px,1fr);gap:14px}.cpp-revenue-manager-focus-head{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:10px}.cpp-revenue-manager-focus-head h2{font-size:20px}.cpp-revenue-manager-focus-head p:last-child{overflow:hidden;color:var(--muted);font-size:11px;white-space:nowrap;text-overflow:ellipsis}.cpp-revenue-avatar{width:42px;height:42px;display:grid;flex:0 0 auto;place-items:center;border-radius:13px;font-weight:850}.cpp-revenue-avatar.small{width:36px;height:36px;border-radius:11px}.cpp-revenue-rank{padding:4px 8px;border-radius:999px;color:var(--blue);background:var(--soft-blue);font-size:11px;font-weight:760}.cpp-revenue-manager-focus .focus-metrics{grid-template-columns:1fr 1fr}.cpp-revenue-manager-focus .focus-metrics article{min-width:0}.cpp-revenue-focus-chart-head{display:flex;align-items:flex-end;justify-content:space-between;gap:8px}.cpp-revenue-focus-chart-head h3{font-size:15px}.cpp-revenue-focus-chart-head>span{display:flex;align-items:center;gap:5px;color:var(--muted);font-size:11px}.cpp-revenue-vertical-chart.compact{height:205px;padding-top:18px;gap:6px}.cpp-revenue-vertical-chart.compact .cpp-revenue-chart-grid{inset-top:10px}.cpp-revenue-vertical-chart.compact .cpp-revenue-column{grid-template-rows:20px minmax(0,1fr) 22px 18px}.cpp-revenue-vertical-chart.compact .cpp-revenue-column>span:nth-child(2){width:30px}
.cpp-revenue-reconciliation{margin:0;padding:0;overflow:hidden}.cpp-revenue-section-head{min-height:90px;padding:18px 22px;display:flex;align-items:center;justify-content:space-between;gap:16px}.cpp-revenue-section-head h2{font-size:20px}.cpp-revenue-section-head p:last-child{margin-top:3px;color:var(--muted);font-size:12px}.cpp-revenue-manager-mosaic{padding:12px;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;background:#f8fafd}.cpp-revenue-manager-mosaic>button{position:relative;min-width:0;min-height:104px;padding:12px 12px 16px;display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:9px;overflow:hidden;border:1px solid var(--border);border-radius:13px;background:#fff;text-align:left}.cpp-revenue-manager-mosaic>button:hover{border-color:rgba(49,91,216,.28)}.cpp-revenue-manager-mosaic>button.active{border-color:rgba(49,91,216,.32);background:linear-gradient(145deg,var(--soft-blue),#fff);box-shadow:inset 3px 0 0 var(--blue)}.cpp-revenue-manager-mosaic>button>span:nth-child(2),.cpp-revenue-manager-mosaic>button>span:nth-child(3){min-width:0;display:grid;gap:1px}.cpp-revenue-manager-mosaic>button>span:nth-child(2) small,.cpp-revenue-manager-mosaic>button>span:nth-child(2) em,.cpp-revenue-manager-mosaic>button>span:nth-child(3) small{color:var(--muted);font-size:11px;font-style:normal}.cpp-revenue-manager-mosaic>button>span:nth-child(2) strong,.cpp-revenue-manager-mosaic>button>span:nth-child(3) strong{overflow:hidden;font-size:13px;white-space:nowrap;text-overflow:ellipsis}.cpp-revenue-manager-mosaic>button>span:nth-child(3){grid-column:1/-1}.cpp-revenue-manager-mosaic>button>i{position:absolute;right:12px;bottom:8px;left:12px;height:5px;overflow:hidden;border-radius:999px;background:#edf1f6}.cpp-revenue-manager-mosaic>button>i em{display:block;height:100%;border-radius:inherit}.cpp-revenue-orders-section{padding:22px 24px 24px}.cpp-revenue-orders-head{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-bottom:16px}.cpp-revenue-orders-owner{min-width:0;display:flex;align-items:center;gap:10px}.cpp-revenue-orders-owner h3{font-size:16px}.cpp-revenue-orders-owner p{color:var(--muted);font-size:12px}.cpp-revenue-order-tools{display:flex;align-items:center;gap:8px}.cpp-revenue-order-search{position:relative;width:260px;min-width:0}.cpp-revenue-order-search svg{position:absolute;z-index:2;top:50%;left:12px;width:17px;height:17px;color:var(--muted);transform:translateY(-50%)}.cpp-revenue-order-search input{width:100%;min-height:44px;padding:9px 34px 9px 38px;border:1px solid var(--border);border-radius:11px;color:var(--ink);background:#fff;font:inherit;font-size:13px}.cpp-revenue-order-search .order-search-hint{position:absolute;top:50%;right:32px;left:38px;overflow:hidden;color:var(--subtle);font-size:13px;white-space:nowrap;text-overflow:ellipsis;pointer-events:none;transform:translateY(-50%)}.cpp-revenue-order-tools>.ui-select{width:150px;min-height:44px}.cpp-revenue-order-list{overflow-x:auto;border:1px solid var(--border);border-radius:14px;background:#fff}.cpp-revenue-order-head,.cpp-revenue-order-strip{min-width:1080px;display:grid;grid-template-columns:46px minmax(220px,1.55fr) minmax(160px,1fr) minmax(170px,1fr) 142px minmax(130px,.8fr) 112px;align-items:center;gap:16px}.cpp-revenue-order-head{min-height:44px;padding:0 16px;color:#68768d;background:#f3f6fa;font-size:12px;font-weight:780}.cpp-revenue-order-strip{min-height:88px;padding:12px 16px;border-top:1px solid var(--line-soft);color:#536078;font-size:13px;line-height:1.45}.cpp-revenue-order-strip:hover{background:#f9fbfe}.cpp-revenue-order-strip>span{min-width:0}.cpp-revenue-order-strip>span:nth-child(2),.cpp-revenue-order-strip>span:nth-child(6){display:grid;gap:3px}.cpp-revenue-order-strip strong{overflow:hidden;color:var(--ink);text-overflow:ellipsis;white-space:nowrap}.cpp-revenue-order-strip small{overflow:hidden;color:var(--muted);font-size:11px;text-overflow:ellipsis;white-space:nowrap}.cpp-revenue-order-strip code{display:block;overflow:hidden;color:#3f4d66;font-family:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;font-size:12px;font-weight:520;text-overflow:ellipsis;white-space:nowrap}.cpp-revenue-order-strip em{color:var(--subtle);font-size:11px;font-style:normal}.cpp-revenue-order-status{display:inline-flex!important;width:max-content;align-items:center;gap:5px;font-size:11px;font-weight:730}.cpp-revenue-order-status i{width:6px;height:6px;border-radius:50%;background:currentColor}.cpp-revenue-order-status.priced{color:var(--teal)}.cpp-revenue-order-status.unpriced{color:#a86108}.cpp-revenue-order-status.missing{color:var(--danger)}.cpp-revenue-orders-empty{min-height:220px;display:grid;place-items:center;align-content:center;gap:5px;color:var(--muted);text-align:center}.cpp-revenue-orders-empty b{color:var(--ink)}.cpp-revenue-reconciliation-foot{min-height:52px;padding:11px 20px;display:flex;align-items:center;justify-content:space-between;gap:14px;border-top:1px solid var(--border);color:#69768b;background:#f8fafd;font-size:12px}.cpp-revenue-reconciliation-foot strong{color:var(--ink);font-size:13px}.cpp-revenue-empty-page{min-height:420px;display:grid;place-items:center;align-content:center;gap:6px;text-align:center}.cpp-revenue-empty-page p{color:var(--muted)}
@media(max-width:1280px){.cpp-revenue-analytics-layout{grid-template-columns:1fr}.cpp-revenue-primary-chart,.cpp-revenue-manager-focus{min-height:480px}.cpp-revenue-manager-mosaic{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:980px){.cpp-revenue-workspace-v2{grid-template-columns:1fr}.cpp-revenue-ledger{position:static}.cpp-revenue-ledger-list{grid-template-columns:repeat(2,minmax(0,1fr))}.cpp-revenue-current-campaign{align-items:flex-start;flex-direction:column}.cpp-revenue-current-campaign .campaign-total{text-align:left}.cpp-revenue-manager-mosaic{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:720px){.cpp-revenue-ledger-list,.cpp-revenue-manager-mosaic{grid-template-columns:1fr}.cpp-revenue-current-campaign{min-height:0;padding:20px 18px 70px}.cpp-revenue-current-campaign .campaign-foot{align-items:flex-start;flex-direction:column;gap:4px}.cpp-revenue-analytics-layout{grid-template-columns:1fr}.cpp-revenue-primary-chart,.cpp-revenue-manager-focus{min-height:0;padding:16px}.cpp-revenue-manager-focus-head{grid-template-columns:auto minmax(0,1fr)}.cpp-revenue-rank{grid-column:1/-1}.cpp-revenue-section-head,.cpp-revenue-orders-head{align-items:stretch;flex-direction:column}.cpp-revenue-orders-section{padding:16px 12px}.cpp-revenue-order-tools{align-items:stretch;flex-direction:column}.cpp-revenue-order-search,.cpp-revenue-order-tools>.ui-select{width:100%}.cpp-revenue-order-search input{font-size:16px}.cpp-revenue-reconciliation-foot{align-items:flex-start;flex-direction:column}}
.cpp-revenue-vertical-chart.compact .cpp-revenue-chart-grid{inset:10px 6px 54px}
@media(prefers-reduced-motion:reduce){.cpp-revenue-ledger-expand svg{transition:none}}

/* CPP 控制台顶部严格复用 B 站控制台的结构、字号、字重与组件密度。 */
.cpp-console-page{font-size:inherit}
.cpp-console-page .cpp-page-title{margin-bottom:14px}
.cpp-console-page .cpp-dashboard-top{align-items:start}
.cpp-console-page .task-view-card{position:relative;top:auto;z-index:auto;align-self:start}
.cpp-console-page .task-view-head h2{font-size:14px;font-weight:700}
.cpp-console-page .task-view-head>span{height:24px;min-height:0}
.cpp-console-page .task-view-grid button:hover{border-color:rgba(36,87,214,.22)}
.cpp-console-page .task-view-grid strong,.cpp-console-page .task-view-grid b{font-weight:700}
.cpp-console-page .task-view-grid b{font-variant-numeric:tabular-nums}
.cpp-console-page .campaign-spotlight::after{pointer-events:none}
.cpp-console-page .campaign-copy h2{color:var(--ink);font-size:clamp(20px,2vw,28px);font-weight:700}
.cpp-console-page .campaign-copy p{align-items:center}
.cpp-console-page .campaign-countdown small{font-weight:700}
.cpp-console-page .campaign-countdown strong{font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.025em}
.cpp-console-page .campaign-countdown span{white-space:nowrap}
.cpp-console-page .campaign-countdown span i{box-shadow:none}
.cpp-console-page .campaign-overview-metrics{grid-template-columns:repeat(3,minmax(0,1fr))}
.cpp-console-page .campaign-overview-metrics b{font-weight:700;font-variant-numeric:tabular-nums}
.cpp-console-page .request-control-card{padding:0;overflow:hidden}
.cpp-console-page .request-control-primary{min-height:239px;display:grid;align-content:center;gap:8px;padding:14px}
.cpp-console-page .request-control-title h2{font-size:16px;font-weight:700}
.cpp-console-page .request-control-title b{min-width:22px;height:22px;display:grid;place-items:center;padding:0 6px;font-weight:700}
.cpp-console-page .campaign-scope-control{min-width:0;color:inherit;font-size:inherit;font-weight:inherit}
.cpp-console-page .campaign-scope-icon{width:27px;height:27px;display:grid;place-items:center;border-radius:8px;color:var(--blue);background:#fff}
.cpp-console-page .campaign-scope-icon svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.8}
.cpp-console-page .campaign-scope-label{color:var(--muted);font-size:10px;font-weight:760;white-space:nowrap}
.cpp-console-page .campaign-scope-control :deep(.ui-select){min-width:0;width:100%;min-height:34px;height:auto;border:1px solid rgba(196,211,240,.8);border-radius:8px;color:var(--ink);background-color:rgba(255,255,255,.9);font-size:11px;font-weight:720}
.cpp-console-page .campaign-scope-control:focus-within{border-color:rgba(36,87,214,.42);box-shadow:0 0 0 3px rgba(36,87,214,.08)}
.cpp-console-page .request-search-row{grid-template-columns:minmax(0,1fr) 132px;gap:8px}
.cpp-console-page .request-search-row .cpp-search input,.cpp-console-page .request-search-row :deep(.ui-select){min-height:40px;font-size:12px}
.cpp-console-page .cpp-search input::placeholder{color:var(--subtle)}
.cpp-console-page .bulk-actions{width:100%;align-items:center;justify-content:flex-end;justify-self:stretch;gap:16px}
.cpp-console-page .console-bulk-btn{justify-content:center;white-space:nowrap}

/* 控制台筛选区直接复用 B 站工作台的结构与尺寸。 */
.cpp-business-page .sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.cpp-console-page .instance-tools{display:grid;align-content:start;justify-items:start;justify-self:end;gap:14px}
.cpp-console-page .instance-control-layout{display:grid;grid-template-columns:minmax(0,1fr) auto;justify-content:space-between;gap:24px;align-items:start;margin-bottom:16px}
.cpp-console-page .instance-control-main{min-width:0}
.cpp-console-page .instance-filter-bar{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 12px;align-items:center;width:100%;margin:0}
.cpp-console-page .instance-search-only{grid-template-columns:minmax(240px,320px);width:min(100%,320px)}
.cpp-console-page .instance-filter-title{grid-column:1/-1;color:var(--muted);font-size:12px;font-weight:760}
.cpp-console-page .instance-filter-bar :deep(.ui-select){width:100%;min-height:44px;border:1px solid var(--border);border-radius:12px;color:var(--ink);background:var(--solid-card);font:inherit;font-size:13px;font-weight:720}
.cpp-console-page .instance-request-search{position:relative;display:flex;align-items:center;width:100%}
.cpp-console-page .instance-request-search svg{position:absolute;left:12px;width:18px;height:18px;fill:none;stroke:var(--muted);stroke-width:1.8;stroke-linecap:round;pointer-events:none}
.cpp-console-page .instance-request-search input{width:100%;min-width:0;min-height:44px;padding:9px 34px 9px 38px;border:1px solid var(--border);border-radius:12px;color:var(--ink);background:var(--solid-card);font:inherit;font-size:13px}
.cpp-console-page .instance-request-search input::placeholder{color:var(--subtle)}
.cpp-console-page .instance-request-search input:focus-visible,.cpp-console-page .instance-filter-bar :deep(.ui-select):focus-within{outline:3px solid rgba(36,87,214,.2);outline-offset:2px;border-color:rgba(36,87,214,.52)}
.cpp-console-page .redesigned-control-layout{grid-template-columns:minmax(0,1fr);gap:8px;margin:0}
.cpp-console-page .redesigned-control-layout .instance-tools{width:100%;display:flex;align-items:center;justify-content:flex-end;justify-self:stretch;gap:16px}
.cpp-console-page .request-control-card .instance-filter-title,.cpp-console-page .console-filter-summary{display:none}
.cpp-console-page .request-control-card .instance-filter-bar{grid-template-columns:minmax(0,1fr) 132px;gap:8px}
.cpp-console-page .request-control-card .instance-search-only{width:100%}
.cpp-console-page .request-control-card .instance-search-only .instance-request-search{grid-column:1/-1}
.cpp-console-page .request-control-card .instance-request-search input,.cpp-console-page .request-control-card .instance-filter-bar :deep(.ui-select){min-height:40px;font-size:12px}
.cpp-console-page .console-bulk-btn.release{border-color:rgba(169,70,117,.17);color:var(--danger);background:rgba(169,70,117,.07)}
@media(max-width:700px){.cpp-console-page .request-control-card .instance-filter-bar{grid-template-columns:1fr}.cpp-console-page .request-control-card .instance-request-search{grid-column:1/-1}.cpp-console-page .redesigned-control-layout .instance-tools{justify-content:flex-end;gap:12px}.cpp-console-page .console-bulk-btn{min-height:44px}}

/* CPP 账号页标题与活动目录逐项复用 B 站的排版节奏。 */
.cpp-accounts-page .activity-directory{position:sticky;top:74px}
.cpp-accounts-page .directory-side-head{min-height:78px;display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 16px;border-bottom:1px solid var(--border)}
.cpp-accounts-page .directory-side-head h2{margin:0;font-size:19px}
.cpp-accounts-page .directory-side-head>span{display:grid;place-items:center;min-width:28px;height:28px;padding:0;border-radius:9px;color:var(--blue);background:var(--soft-blue);font-size:12px;font-weight:800}
.cpp-accounts-page .activity-list{display:grid;gap:4px;padding:10px}
.cpp-accounts-page .activity-root,.cpp-accounts-page .activity-main{width:100%;display:grid;grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:9px;min-height:58px;padding:8px 9px;border:1px solid transparent;border-radius:12px;color:var(--ink);background:transparent;text-align:left;transition:.18s ease}
.cpp-accounts-page .activity-root:hover,.cpp-accounts-page .activity-main:hover{border-color:var(--border);background:rgba(255,255,255,.7)}
.cpp-accounts-page .activity-root.active,.cpp-accounts-page .activity-main.active{border-color:rgba(36,87,214,.18);background:linear-gradient(135deg,rgba(238,245,255,.96),rgba(242,240,255,.84));box-shadow:0 7px 18px rgba(36,87,214,.07)}
.cpp-accounts-page .activity-copy{min-width:0;display:grid;gap:2px}
.cpp-accounts-page .activity-copy strong,.cpp-accounts-page .activity-copy small{display:block;overflow:hidden;margin:0;text-overflow:ellipsis;white-space:nowrap}
.cpp-accounts-page .activity-copy strong{font-size:13px;line-height:1.55}
.cpp-accounts-page .activity-copy small{color:var(--subtle);font-size:11px;line-height:1.55}
.cpp-accounts-page .activity-root>b,.cpp-accounts-page .activity-main>b{min-width:24px;color:var(--muted);font-size:11px;font-weight:700;text-align:right;font-variant-numeric:tabular-nums}
.cpp-accounts-page .activity-tree-row{display:grid;grid-template-columns:minmax(0,1fr) 34px;align-items:stretch;gap:2px;border-radius:12px}
.cpp-accounts-page .activity-expand{display:grid;place-items:center;width:34px;min-height:44px;padding:0;border:0;border-radius:9px;color:var(--subtle);background:transparent}
.cpp-accounts-page .activity-expand:hover{color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-expand svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;transition:transform .18s ease}
.cpp-accounts-page .activity-icon{display:grid;place-items:center;width:36px;height:36px;border-radius:11px;color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-icon svg{width:17px;height:17px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.cpp-accounts-page .activity-batches small{margin:0}
.cpp-accounts-page .account-main-head{min-height:72px;display:flex;align-items:center;justify-content:space-between;gap:14px;padding:10px 18px;border-bottom:1px solid var(--border)}
.cpp-accounts-page .activity-summary-copy{min-width:0;display:flex;align-items:center;gap:10px}
.cpp-accounts-page .activity-summary-copy>span:last-child{min-width:0;display:grid;gap:2px}
.cpp-accounts-page .activity-summary-copy .eyebrow{font-size:12px;line-height:1.15}
.cpp-accounts-page .activity-summary-copy h2{overflow:hidden;margin:0;font-size:20px;line-height:1.2;text-overflow:ellipsis;white-space:nowrap}
.cpp-accounts-page .activity-summary-icon{width:38px;height:38px;display:grid;flex:0 0 auto;place-items:center;border-radius:11px;color:var(--blue);background:var(--soft-blue)}
.cpp-accounts-page .activity-summary-icon.violet{color:var(--violet);background:var(--soft-violet)}
.cpp-accounts-page .activity-summary-icon.teal{color:var(--teal);background:var(--soft-teal)}
.cpp-accounts-page .activity-summary-icon.cyan{color:#1687a4;background:rgba(43,187,216,.12)}
.cpp-accounts-page .activity-summary-icon.muted{color:var(--muted);background:rgba(107,114,128,.11)}
.cpp-accounts-page .activity-summary-icon svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.cpp-accounts-page .account-kpis{display:flex;gap:5px}
.cpp-accounts-page .account-kpis span{min-width:66px;display:flex;align-items:baseline;justify-content:center;gap:3px;padding:7px;border:1px solid var(--border);border-radius:9px;background:rgba(255,255,255,.72)}
.cpp-accounts-page .account-kpis small{order:2;color:var(--subtle);font-size:10px}
.cpp-accounts-page .account-kpis strong{font-size:17px;line-height:1;font-variant-numeric:tabular-nums}
@media(max-width:980px){.cpp-accounts-page .activity-directory{position:static}.cpp-accounts-page .directory-side-head{display:none}.cpp-accounts-page .activity-list{display:flex;align-items:flex-start;overflow-x:auto;scrollbar-width:none}}
@media(max-width:720px){.cpp-accounts-page .account-main-head{min-height:66px;align-items:flex-start;flex-direction:row;padding-inline:12px}.cpp-accounts-page .account-kpis{display:none}.cpp-accounts-page .activity-expand,.cpp-accounts-page .activity-batches button{min-height:44px}}
@media(prefers-reduced-motion:reduce){.cpp-accounts-page .activity-root,.cpp-accounts-page .activity-main,.cpp-accounts-page .activity-expand svg{transition:none}}
.cpp-audit-line-wrap{position:relative}.cpp-audit-line-chart .chart-area{opacity:.4}.cpp-audit-line-chart .break-bg{fill:#f6f8fb}.cpp-audit-line-chart .break-slash{stroke:var(--subtle);stroke-width:2}.cpp-audit-line-chart .break-label{fill:var(--subtle);font-family:inherit;font-size:10px;text-anchor:middle}.cpp-audit-line-chart .empty-chart-bg{fill:#f7f9fc;stroke:#e3eaf3}.cpp-audit-line-chart .empty-chart-title{fill:var(--ink);font-family:inherit;font-size:17px;font-weight:800;text-anchor:middle}.cpp-audit-line-chart .empty-chart-copy{fill:var(--muted);font-family:inherit;font-size:12px;text-anchor:middle}.cpp-audit-manager-row>span:not(.manager-name):not(.manager-rate){display:grid;gap:2px}.cpp-audit-manager-row>span:not(.manager-name):not(.manager-rate)>small{color:var(--subtle);font-size:10px;font-weight:500}.cpp-audit-orders-head>div>p:last-child{margin:2px 0 0;color:var(--muted);font-size:12px}
</style>

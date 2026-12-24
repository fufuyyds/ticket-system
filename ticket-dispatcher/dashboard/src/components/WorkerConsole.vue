<template>
  <div class="console-shell">
    <aside class="console-index">
      <p class="console-index-title">Console</p>
      <nav aria-label="控制台索引">
        <router-link to="/" :class="{active: currentSection === 'overview'}">
          <svg class="side-icon" viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg>
          概览
        </router-link>
        <router-link to="/instances" :class="{active: currentSection === 'instances'}">
          <svg class="side-icon" viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></svg>
          实例中心
        </router-link>
        <router-link to="/settings" :class="{active: currentSection === 'settings'}">
          <svg class="side-icon" viewBox="0 0 24 24"><path d="M12 15.5A3.5 3.5 0 1 0 12 8a3.5 3.5 0 0 0 0 7.5Z"/><path d="M4 12h2M18 12h2M12 4v2M12 18v2"/></svg>
          设置中心
        </router-link>
      </nav>
    </aside>

    <section class="console-main">
      <PageHeader
        :title="sectionTitle"
        :ready="taskLoaded && (cppConsole || store.coreLoaded)"
        :refreshing="consoleRefreshing"
        :sync-state="pageSyncState"
        :connection-state="cppConsole ? '' : store.connectionState"
        @refresh="refreshConsole"
      >
        <button
          ref="pushPanelTrigger"
          class="btn"
          :class="{ 'panel-active': pushDialogOpen }"
          type="button"
          aria-controls="console-utility-panel"
          :aria-expanded="pushDialogOpen"
          @click="openPushDialog"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg>
          推送
        </button>
        <button
          ref="createPanelTrigger"
          class="btn primary"
          :class="{ 'panel-active': createDialogOpen }"
          type="button"
          aria-controls="console-utility-panel"
          :aria-expanded="createDialogOpen"
          @click="toggleCreatePanel"
        >
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
          创建申请
        </button>
      </PageHeader>

      <template v-if="currentSection === 'overview'">
        <section class="overview-grid">
          <article class="card overview-card">
            <div class="panel-head">
              <div>
                <p class="eyebrow">Live Overview</p>
                <h2>当前抢票运行态</h2>
                <div class="module-spacer" aria-hidden="true"></div>
              </div>
              <span class="tag tag-ok">实时</span>
            </div>
            <div class="large-metrics">
              <div><strong>{{ runningCount }}</strong><span>进行中实例</span></div>
              <div><strong>{{ stoppedCount }}</strong><span>已停止</span></div>
              <div><strong>{{ successCount }}</strong><span>成功任务</span></div>
            </div>
          </article>

          <article class="card summary-card">
            <div class="panel-head compact">
              <div>
                <p class="eyebrow">Status</p>
                <h2>今日摘要</h2>
                <div class="module-spacer" aria-hidden="true"></div>
              </div>
            </div>
            <ul class="note-list">
              <li>{{ pendingReviewCount }} 条待审核申请等待处理。</li>
              <li>{{ logFor ? '1' : '0' }} 个 Worker 正在显示实时日志。</li>
              <li>{{ successCount }} 条成功任务已完成。</li>
            </ul>
          </article>
        </section>

        <section class="feature-row">
          <article class="card original-module manual-card">
            <p class="eyebrow">Manual</p>
            <h2>手动创建申请</h2>
            <div class="module-spacer" aria-hidden="true"></div>
            <div class="manual-scope-grid">
              <label class="field">
                <span>代理</span>
                <UiSelect v-model="manualOwnerId" :options="manualOwnerOptions" aria-label="按代理筛选抢票账号" search-placeholder="搜索代理" />
              </label>
              <label class="field">
                <span>活动</span>
                <UiSelect v-model="manualActivityKey" :options="manualActivityOptions" aria-label="按活动筛选抢票账号" search-placeholder="搜索活动" />
              </label>
            </div>
            <label class="field">
              <span>抢票账号</span>
              <UiSelect v-model="manualForm.account_id" :options="manualAccountOptions" aria-label="选择抢票账号" search-placeholder="搜索账号" />
            </label>
            <label class="field">
              <span>项目 ID</span>
              <div class="inline-field">
                <input v-model="manualForm.project_id" inputmode="numeric" placeholder="如 1004021" />
                <button class="btn small" type="button" @click="loadManualEvent" :disabled="manualLoading || !manualForm.account_id || !manualForm.project_id">
                  {{ manualLoading ? '查询中' : '查询' }}
                </button>
              </div>
            </label>
            <p v-if="manualMsg" class="form-msg" :class="manualOk ? 'ok' : 'err'">{{ manualMsg }}</p>
            <div v-if="manualEventName" class="manual-event">
              <b>{{ manualEventName }}</b>
              <span>{{ manualIdBind === 0 ? '无需实名票' : '实名票' }}</span>
            </div>
            <label v-if="manualScreens.length" class="field">
              <span>场次</span>
              <UiSelect v-model="manualForm.screen_id" :options="manualScreenOptions" aria-label="选择场次" search-placeholder="搜索场次" />
            </label>
            <label v-if="manualSkus.length" class="field">
              <span>票档</span>
              <UiSelect v-model="manualForm.sku_id" :options="manualSkuOptions" aria-label="选择票档" search-placeholder="搜索票档" />
            </label>
            <div v-if="manualSelectedSku" class="manual-buyers">
              <span>{{ manualIdBind === 0 ? '购票信息' : `购买人（限购 ${manualLimit} 张）` }}</span>
              <div v-if="manualIdBind === 0" class="manual-grid">
                <input v-model="manualForm.contact_name" placeholder="姓名" />
                <input v-model="manualForm.contact_tel" inputmode="tel" placeholder="手机号" />
                <input v-model.number="manualForm.count" type="number" min="1" :max="manualLimit" />
              </div>
              <div v-else class="buyer-chip-list">
                <button
                  v-for="buyer in manualBuyers"
                  :key="buyer.id"
                  class="buyer-chip"
                  :class="{active: manualForm.buyer_ids.includes(buyer.id)}"
                  type="button"
                  @click="toggleManualBuyer(buyer.id)"
                >
                  {{ buyer.name }}
                </button>
                <em v-if="!manualBuyers.length">该账号暂无购买人，重新选择账号时会自动检测。</em>
              </div>
            </div>
            <label class="field">
              <span>闲鱼订单号</span>
              <input v-model="manualForm.xianyu_order_id" placeholder="必填" />
            </label>
            <button class="btn primary full" type="button" @click="createManualTask" :disabled="manualCreating || !canCreateManual">
              {{ manualCreating ? '创建中...' : '创建待审核申请' }}
            </button>
          </article>
          <div class="feature-slot" aria-hidden="true"></div>
          <div class="feature-slot" aria-hidden="true"></div>
        </section>
      </template>

      <section v-else-if="currentSection === 'instances'" class="instance-workspace">
        <section class="console-dashboard-top" aria-label="抢票申请控制区">
          <aside class="card task-view-card" aria-label="任务视图">
            <div class="task-view-head">
              <h2>任务视图</h2>
              <span>{{ taskViewCounts.all }}</span>
            </div>
            <div class="task-view-grid">
              <button type="button" :class="{active: instanceFilter === 'all'}" @click="instanceFilter = 'all'">
                <span class="task-view-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg></span>
                <strong>全部申请</strong><b>{{ taskViewCounts.all }}</b>
              </button>
              <button type="button" :class="{active: instanceFilter === 'pending'}" @click="instanceFilter = 'pending'">
                <span class="task-view-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg></span>
                <strong>等待审核</strong><b>{{ taskViewCounts.pending }}</b>
              </button>
              <button type="button" :class="{active: instanceFilter === 'running'}" @click="instanceFilter = 'running'">
                <span class="task-view-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m8 5 11 7-11 7z"/></svg></span>
                <strong>正在运行</strong><b>{{ taskViewCounts.running }}</b>
              </button>
              <button type="button" :class="{active: instanceFilter === 'success'}" @click="instanceFilter = 'success'">
                <span class="task-view-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg></span>
                <strong>抢票成功</strong><b>{{ taskViewCounts.success }}</b>
              </button>
            </div>
          </aside>

          <div class="campaign-control-grid">
            <article class="card campaign-spotlight" aria-labelledby="active-campaign-title">
              <div class="campaign-copy">
                <span class="campaign-kicker"><i></i>{{ selectedCampaignKey === ALL_INSTANCE_CAMPAIGNS ? 'ALL CAMPAIGNS' : 'CURRENT CAMPAIGN' }}</span>
                <h2 id="active-campaign-title">{{ selectedCampaign?.name || '暂无抢票活动' }}</h2>
                <p>
                  <span>{{ selectedCampaign?.deadlineLabel || '等待活动申请' }}</span>
                  <span>{{ selectedCampaign ? `${selectedCampaign.sessions} 个场次 · ${selectedCampaign.tickets} 张票` : '暂无活动数据' }}</span>
                </p>
              </div>
              <div class="campaign-countdown">
                <small>{{ selectedCampaign?.countdownLabel || '活动状态' }}</small>
                <strong>{{ selectedCampaign?.countdown || '待同步' }}</strong>
                <span><i></i>Worker {{ workerCapacity.ready }} / {{ workerCapacity.total }} {{ consoleConnected ? '就绪' : '连接中' }}</span>
              </div>
              <div class="campaign-overview-metrics" aria-label="活动数据概览">
                <span><b>{{ selectedCampaign?.applications || 0 }}</b><small>申请</small></span>
                <span><b>{{ selectedCampaign?.successes || 0 }}</b><small>成功</small></span>
                <span><b>{{ selectedCampaign?.tickets || 0 }}</b><small>张票</small></span>
              </div>
            </article>

            <article class="card request-control-card">
              <div class="request-control-primary">
                <div class="request-control-title">
                  <span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/><path d="M19 12v6a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h8"/></svg></span>
                  <div><div><h2>抢票申请</h2><b>{{ filteredInstances.length }}</b></div><small>{{ taskViewLabel }} · 按提交时间排序</small></div>
                </div>

                <label class="campaign-scope-control" for="campaign-scope-select">
                  <span class="campaign-scope-icon"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v5a2 2 0 0 0 0 4v5H5v-5a2 2 0 0 0 0-4z"/><path d="M12 7v2M12 15v2"/></svg></span>
                  <span class="campaign-scope-label">活动范围</span>
                  <UiSelect id="campaign-scope-select" v-model="selectedCampaignKey" :options="campaignSelectOptions" aria-label="选择下方实例所属活动" search-placeholder="搜索活动" />
                </label>

                <div class="instance-control-layout redesigned-control-layout">
                  <div class="instance-control-main">
                    <div v-if="canViewTeam" class="instance-filter-bar instance-owner-filter">
                      <label class="instance-filter-title" for="instance-owner-select">查看代理申请</label>
                      <label class="instance-request-search" for="instance-keyword-search">
                        <span class="sr-only">搜索代理申请</span>
                        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg>
                        <input id="instance-keyword-search" v-model="instanceSearchKeyword" type="search" autocomplete="off" placeholder="搜索闲鱼订单号、抢票账号" />
                      </label>
                      <UiSelect id="instance-owner-select" v-model="instanceOwnerFilter" :options="instanceOwnerSelectOptions" aria-label="选择代理查看申请" aria-describedby="instance-owner-summary" search-placeholder="搜索代理" />
                      <span id="instance-owner-summary" class="instance-filter-summary console-filter-summary" role="status" aria-live="polite">{{ instanceOwnerSummary }}</span>
                    </div>
                    <div v-else class="instance-filter-bar instance-search-only">
                      <label class="instance-filter-title" for="instance-keyword-search">搜索申请</label>
                      <label class="instance-request-search" for="instance-keyword-search">
                        <span class="sr-only">搜索申请</span>
                        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg>
                        <input id="instance-keyword-search" v-model="instanceSearchKeyword" type="search" autocomplete="off" placeholder="搜索闲鱼订单号、抢票账号" />
                      </label>
                      <span class="instance-filter-summary console-filter-summary" role="status" aria-live="polite">{{ instanceOwnerSummary }}</span>
                    </div>
                  </div>
                  <div class="instance-tools">
                    <button class="console-bulk-btn approve" type="button" @click="approveAllInstances" :disabled="approvingAll || releasingAll" :aria-busy="approvingAll">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>{{ approveAllLabel }}
                    </button>
                    <button class="console-bulk-btn release" type="button" @click="releaseAllInstances" :disabled="releasingAll || approvingAll" :aria-busy="releasingAll">
                      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9M7.1 5.6a8 8 0 1 0 9.8 0"/></svg>{{ releasingAll ? '正在一键释放…' : '一键释放' }}
                    </button>
                  </div>
                </div>
              </div>
            </article>
          </div>
        </section>

        <article class="card instances-panel">
          <template v-if="false">
          <div class="instance-control-layout">
            <div class="instance-control-main">
              <div class="instance-panel-title">
                <p class="eyebrow">Instances</p>
                <h2>抢票实例中枢</h2>
              </div>

              <div v-if="canViewTeam" class="instance-filter-bar instance-owner-filter">
                <label class="instance-filter-title" for="instance-owner-select">查看代理申请</label>
                <label class="instance-request-search" for="instance-keyword-search">
                  <span class="sr-only">搜索代理申请</span>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg>
                  <input
                    id="instance-keyword-search"
                    v-model="instanceSearchKeyword"
                    type="search"
                    autocomplete="off"
                    placeholder="搜索闲鱼订单号、抢票账号"
                  />
                </label>
                <UiSelect
                  id="instance-owner-select"
                  v-model="instanceOwnerFilter"
                  :options="instanceOwnerSelectOptions"
                  aria-label="选择代理查看申请"
                  aria-describedby="instance-owner-summary"
                  search-placeholder="搜索代理"
                />
                <span id="instance-owner-summary" class="instance-filter-summary" role="status" aria-live="polite">
                  {{ instanceOwnerSummary }}
                </span>
              </div>
              <div v-else class="instance-filter-bar instance-search-only">
                <label class="instance-filter-title" for="instance-keyword-search">搜索申请</label>
                <label class="instance-request-search" for="instance-keyword-search">
                  <span class="sr-only">搜索申请</span>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m16 16 4 4"/></svg>
                  <input
                    id="instance-keyword-search"
                    v-model="instanceSearchKeyword"
                    type="search"
                    autocomplete="off"
                    placeholder="搜索闲鱼订单号、抢票账号"
                  />
                </label>
                <span class="instance-filter-summary" role="status" aria-live="polite">{{ instanceOwnerSummary }}</span>
              </div>
            </div>
            <div class="instance-tools">
              <div class="segmented filter-tabs">
                <button type="button" :class="{active: instanceFilter==='all'}" @click="instanceFilter='all'">全部</button>
                <button type="button" :class="{active: instanceFilter==='running'}" @click="instanceFilter='running'">进行中</button>
                <button type="button" :class="{active: instanceFilter==='stopped'}" @click="instanceFilter='stopped'">已停止</button>
              </div>
              <div class="batch-action-stack">
                <button
                  type="button"
                  class="btn primary approve-all-btn"
                  @click="approveAllInstances"
                  :disabled="approvingAll || releasingAll"
                  :aria-busy="approvingAll"
                >
                  {{ approveAllLabel }}
                </button>
                <button
                  type="button"
                  class="btn primary approve-all-btn"
                  @click="releaseAllInstances"
                  :disabled="releasingAll || approvingAll"
                  :aria-busy="releasingAll"
                >
                  {{ releasingAll ? '正在一键释放…' : '一键释放' }}
                </button>
              </div>
            </div>
          </div>
          </template>

          <p v-if="taskError" class="form-msg" :class="taskMessageClass" role="status">{{ taskError }}</p>
          <div v-if="approvingAll && approvalProgress" class="batch-progress" role="status" aria-live="polite">
            <div>
              <strong>{{ approvalProgress.phase }}</strong>
              <span>{{ approvalProgress.current }}</span>
            </div>
            <progress :value="approvalProgress.completed" :max="approvalProgress.total"></progress>
            <small>
              已提交 {{ approvalProgress.completed }}/{{ approvalProgress.total }}
              · 已上线 {{ approvalProgress.started }}
              · 失败 {{ approvalProgress.failed }}
            </small>
          </div>
          <div v-if="!filteredInstances.length" class="empty stable-empty" :aria-busy="!taskLoaded">{{ instanceEmptyText }}</div>
          <div v-else class="instance-card-grid">
            <article
              v-for="row in filteredInstances"
              :key="row.key"
              class="instance-card"
              :class="{active: rowWorkerId(row) === logFor, ended: row.ended}"
            >
              <div class="instance-card-head">
                <div class="instance-card-identity">
                  <b :title="instanceName(row)">{{ instanceName(row) }}</b>
                  <small :title="instanceSubtext(row)">{{ instanceSubtext(row) }}</small>
                </div>
                <mark class="state" :class="rowStateClass(row)" :title="rowTitle(row)" @click="openDetail(row, $event.currentTarget)">
                  {{ rowStatus(row) }}
                </mark>
              </div>
              <dl class="instance-meta">
                <div v-if="canViewTeam" class="instance-meta-single">
                  <dt>所属代理</dt>
                  <dd :title="row.task?.owner_admin_name || row.worker?.owner_admin_name || '超级管理员'">{{ row.task?.owner_admin_name || row.worker?.owner_admin_name || '超级管理员' }}</dd>
                </div>
                <div>
                  <dt>抢票工具</dt>
                  <dd>
                    <UiSelect
                      v-if="row.task && canChooseProgram(row)"
                      class="program-select"
                      :model-value="taskProgram(row.task)"
                      :options="programOptions(row)"
                      :aria-label="`为 ${instanceName(row)} 选择抢票工具`"
                      :searchable="false"
                      @update:model-value="chooseProgram(row, $event)"
                    />
                    <span v-else class="program-badge">{{ programLabel(row) }}</span>
                  </dd>
                </div>
                <div class="instance-meta-single">
                  <dt>抢票账号</dt>
                  <dd :title="rowAccount(row)">{{ rowAccount(row) }}</dd>
                </div>
                <div class="instance-meta-multiline instance-meta-target">
                  <dt>目标票务</dt>
                  <dd :title="rowTarget(row)">{{ rowTarget(row) }}</dd>
                </div>
                <div class="instance-meta-single">
                  <dt>开票时间</dt>
                  <dd :title="rowDeadline(row)">{{ rowDeadline(row) }}</dd>
                </div>
                <div class="instance-meta-multiline instance-meta-buyers">
                  <dt>购买人</dt>
                  <dd :title="rowBuyers(row)">{{ rowBuyers(row) }}</dd>
                </div>
                <div class="instance-meta-single">
                  <dt>闲鱼订单</dt>
                  <dd :title="rowXianyu(row)">{{ rowXianyu(row) }}</dd>
                </div>
              </dl>
              <div v-if="successfulPeers.get(row.task?.task_id)?.length" class="sibling-success-notice" role="status" :title="successfulPeers.get(row.task.task_id).map(task => task.username || task.account_id).join('、')">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg>
                <div><strong>已有其他账号成功</strong><span>{{ successfulPeers.get(row.task.task_id).map(task => task.username || task.account_id).join('、') }}</span></div>
              </div>
              <div class="card-actions">
                <button
                  v-if="canApprove(row)"
                  class="btn btn-dark"
                  type="button"
                  :disabled="approvingAll || Boolean(approvingTasks[row.task.task_id])"
                  @click="approveInstance(row)"
                >
                  {{ approvingTasks[row.task.task_id] ? '处理中…' : '通过' }}
                </button>
                <button v-if="canDispatch(row)" class="btn btn-dark" type="button" @click="dispatchInstance(row)">
                  重新派发
                </button>
                <button v-if="canReject(row)" class="btn" type="button" @click="rejectInstance(row)">
                  拒绝
                </button>
                <button
                  v-if="canPowerCloudInstance(row)"
                  class="btn"
                  :class="{'btn-dark': isCloudInstanceStopped(row)}"
                  type="button"
                  :disabled="Boolean(cloudPowering[row.task.task_id]) || isCloudPowerTransitioning(row)"
                  :aria-busy="Boolean(cloudPowering[row.task.task_id]) || isCloudPowerTransitioning(row)"
                  :title="cloudPowerButtonTitle(row)"
                  @click="toggleCloudInstance(row)"
                >
                  {{ cloudPowerButtonLabel(row) }}
                </button>
                <button v-if="!canApprove(row) && rowWorkerId(row)" class="btn" type="button" @click="openLogs(row)">
                  {{ rowWorkerId(row) === logFor ? '显示中' : '日志' }}
                </button>
                <button
                  v-if="canReleaseCloud(row)"
                  class="btn btn-danger"
                  type="button"
                  :disabled="Boolean(releasingTasks[row.task.task_id])"
                  @click="releaseCloudInstance(row)"
                >
                  {{ releasingTasks[row.task.task_id] ? '正在终止…' : '释放云服务器' }}
                </button>
                <button
                  v-if="canDeleteTaskRecord(row)"
                  class="btn btn-danger"
                  type="button"
                  :disabled="Boolean(deletingTasks[row.task.task_id])"
                  :aria-busy="Boolean(deletingTasks[row.task.task_id])"
                  @click="deleteTaskRecord(row)"
                >
                  {{ deleteTaskButtonLabel(row) }}
                </button>
                <button v-if="!row.task && canManageRow(row)" class="btn btn-danger" type="button" @click="deleteInstance(row)">移除 Worker</button>
              </div>
            </article>
          </div>
        </article>

        <aside class="card log-panel live-log-panel">
          <div class="panel-head compact">
            <div>
              <h2>实时日志</h2>
            </div>
            <span class="tag tag-running">{{ !logFor ? '未选择' : logFailed ? '同步重试中' : logHistory ? '历史日志' : logConnected ? '实时订阅' : '轮询同步' }}</span>
          </div>
          <div ref="logPre" class="live-log-output" @scroll.passive="onLogScroll" role="log" aria-live="polite">
            <template v-for="(segment, index) in logSegments" :key="`${segment.type}-${index}`">
              <span v-if="segment.type === 'text'" class="live-log-text">{{ segment.text }}</span>
              <svg
                v-else
                class="terminal-qr"
                :viewBox="`0 0 ${segment.width} ${segment.height}`"
                role="img"
                aria-label="支付二维码"
              >
                <title>支付二维码</title>
                <rect :width="segment.width" :height="segment.height" fill="#fff" />
                <path :d="segment.path" fill="#111827" />
              </svg>
            </template>
          </div>
          <div class="log-toolbar">
            <label>
              <input type="checkbox" v-model="logAutoScroll" @change="onLogAutoScrollChange" />
              自动滚动
            </label>
            <button v-if="moreHistory" class="btn small" type="button" :disabled="historyBusy" @click="loadOlder">
              {{ historyBusy ? '加载中…' : '更早日志' }}
            </button>
            <button class="btn small" type="button" @click="clearLogs(logFor)" :disabled="!logFor">清空</button>
          </div>
        </aside>
      </section>

      <section v-else class="feature-row" :class="{ 'push-only': !isSuperAdmin }">
        <article v-if="isSuperAdmin" class="card original-module settings-card">
          <p class="eyebrow">Settings</p>
          <h2>抢票参数</h2>
          <div class="module-spacer" aria-hidden="true"></div>
          <label class="field">
            <span>修改下单间隔</span>
            <input v-model="bhygForm.order_interval_ms" type="number" min="50" step="10" />
            <small>毫秒</small>
          </label>
          <label class="field">
            <span>修改开票后延时</span>
            <input v-model="bhygForm.after_sale_begin_delay_ms" type="number" min="0" step="10" />
            <small>毫秒</small>
          </label>
          <label class="check-field">
            <input v-model="bhygForm.debug" type="checkbox" />
            <span>开启 BHYG DEBUG 输出</span>
          </label>
          <p v-if="bhygMsg" class="tool-msg">{{ bhygMsg }}</p>
          <div class="settings-actions single">
            <button class="btn primary" type="button" @click="saveBhygSettings" :disabled="bhygBusy">
              {{ bhygBusy ? '保存中...' : '保存参数' }}
            </button>
          </div>
        </article>

        <article class="card original-module push-card">
          <p class="eyebrow">Push</p>
          <h2>推送</h2>
          <div class="module-spacer" aria-hidden="true"></div>
          <div class="push-methods">
            <label class="push-method">
              <input v-model="pushForm.server_chan.enabled" type="checkbox" />
              <span>Server 酱</span>
            </label>
            <div v-if="pushForm.server_chan.enabled" class="push-fields">
              <input v-model="pushForm.server_chan.send_key" placeholder="SendKey" />
            </div>

            <label class="push-method">
              <input v-model="pushForm.pushplus.enabled" type="checkbox" />
              <span>PushPlus</span>
            </label>
            <div v-if="pushForm.pushplus.enabled" class="push-fields">
              <input v-model="pushForm.pushplus.token" placeholder="Token" />
            </div>

            <label class="push-method">
              <input v-model="pushForm.bark.enabled" type="checkbox" />
              <span>Bark</span>
            </label>
            <div v-if="pushForm.bark.enabled" class="push-fields">
              <input v-model="pushForm.bark.server" placeholder="Server" />
              <input v-model="pushForm.bark.key" placeholder="Key" />
              <label class="check-field compact-check">
                <input v-model="pushForm.bark.enhanced" type="checkbox" />
                <span>关键提醒</span>
              </label>
            </div>

            <label class="push-method">
              <input v-model="pushForm.ntfy.enabled" type="checkbox" />
              <span>ntfy</span>
            </label>
            <div v-if="pushForm.ntfy.enabled" class="push-fields">
              <input v-model="pushForm.ntfy.server" placeholder="Server" />
              <input v-model="pushForm.ntfy.topic" placeholder="Topic" />
            </div>

            <label class="push-method">
              <input v-model="pushForm.gotify.enabled" type="checkbox" />
              <span>Gotify</span>
            </label>
            <div v-if="pushForm.gotify.enabled" class="push-fields">
              <input v-model="pushForm.gotify.server" placeholder="Server" />
              <input v-model="pushForm.gotify.token" placeholder="Token" />
            </div>

            <label class="push-method">
              <input v-model="pushForm.ob11.enabled" type="checkbox" />
              <span>OneBot v11</span>
            </label>
            <div v-if="pushForm.ob11.enabled" class="push-fields mini-grid">
              <input v-model="pushForm.ob11.server" placeholder="Server" />
              <input v-model="pushForm.ob11.token" placeholder="Token（可空）" />
              <UiSelect v-model="pushForm.ob11.send_type" :options="sendTypeOptions" aria-label="OneBot 发送方式" :searchable="false" />
              <input v-model="pushForm.ob11.send_target" placeholder="目标 ID" />
            </div>

            <label class="push-method">
              <input v-model="pushForm.milky.enabled" type="checkbox" />
              <span>Milky</span>
            </label>
            <div v-if="pushForm.milky.enabled" class="push-fields mini-grid">
              <input v-model="pushForm.milky.server" placeholder="Server" />
              <input v-model="pushForm.milky.token" placeholder="Token（可空）" />
              <UiSelect v-model="pushForm.milky.send_type" :options="sendTypeOptions" aria-label="Milky 发送方式" :searchable="false" />
              <input v-model="pushForm.milky.send_target" placeholder="目标 ID" />
            </div>
          </div>
          <p v-if="pushMsg" class="tool-msg">{{ pushMsg }}</p>
          <div class="settings-actions">
            <button class="btn" type="button" @click="testPushConfig" :disabled="bhygBusy">
              测试推送
            </button>
            <button class="btn primary" type="button" @click="savePushSettings" :disabled="bhygBusy">
              保存推送
            </button>
          </div>
        </article>

        <div v-if="isSuperAdmin" class="feature-slot" aria-hidden="true"></div>
      </section>
    </section>

    <Transition name="console-utility">
      <aside
        v-if="createDialogOpen || pushDialogOpen"
        id="console-utility-panel"
        class="console-utility-drawer"
        role="complementary"
        :class="`side-${utilityDrawerSide}`"
        ref="utilityDrawer"
        :aria-labelledby="createDialogOpen ? 'create-request-title' : 'push-settings-title'"
      >
        <header class="console-utility-head">
          <div v-if="createDialogOpen">
            <p class="eyebrow">Create request</p>
            <h2 id="create-request-title">创建抢票申请</h2>
            <span>填写必要信息后，申请将进入等待审核队列。</span>
          </div>
          <div v-if="pushDialogOpen">
            <p class="eyebrow">Push center</p>
            <h2 id="push-settings-title">推送设置</h2>
            <span>配置抢票结果和任务状态通知渠道。</span>
          </div>
          <button ref="utilityCloseButton" type="button" class="drawer-close" aria-label="关闭操作面板" @click="closeUtilityPanel"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>

        <section v-if="createDialogOpen" class="console-utility-content" aria-labelledby="create-request-title">
          <div class="console-utility-scroll manual-card">
            <div class="manual-scope-grid">
              <label class="field"><span>代理</span><UiSelect v-model="manualOwnerId" :options="manualOwnerOptions" aria-label="按代理筛选抢票账号" search-placeholder="搜索代理" /></label>
              <label class="field"><span>活动</span><UiSelect v-model="manualActivityKey" :options="manualActivityOptions" aria-label="按活动筛选抢票账号" search-placeholder="搜索活动" /></label>
            </div>
            <label class="field"><span>抢票账号</span><UiSelect v-model="manualForm.account_id" :options="manualAccountOptions" aria-label="选择抢票账号" search-placeholder="搜索账号" /></label>
            <label class="field"><span>项目 ID</span><div class="inline-field"><input v-model="manualForm.project_id" inputmode="numeric" placeholder="如 1004021" /><button class="btn small" type="button" @click="loadManualEvent" :disabled="manualLoading || !manualForm.account_id || !manualForm.project_id">{{ manualLoading ? '查询中' : '查询' }}</button></div></label>
            <p v-if="manualMsg" class="form-msg" :class="manualOk ? 'ok' : 'err'" role="status">{{ manualMsg }}</p>
            <div v-if="manualEventName" class="manual-event"><b>{{ manualEventName }}</b><span>{{ manualIdBind === 0 ? '无需实名票' : '实名票' }}</span></div>
            <div class="console-form-grid">
              <label v-if="manualScreens.length" class="field"><span>场次</span><UiSelect v-model="manualForm.screen_id" :options="manualScreenOptions" aria-label="选择场次" search-placeholder="搜索场次" /></label>
              <label v-if="manualSkus.length" class="field"><span>票档</span><UiSelect v-model="manualForm.sku_id" :options="manualSkuOptions" aria-label="选择票档" search-placeholder="搜索票档" /></label>
            </div>
            <div v-if="manualSelectedSku" class="manual-buyers"><span>{{ manualIdBind === 0 ? '购票信息' : `购买人（限购 ${manualLimit} 张）` }}</span><div v-if="manualIdBind === 0" class="manual-grid"><input v-model="manualForm.contact_name" placeholder="姓名" /><input v-model="manualForm.contact_tel" inputmode="tel" placeholder="手机号" /><input v-model.number="manualForm.count" type="number" min="1" :max="manualLimit" /></div><div v-else class="buyer-chip-list"><button v-for="buyer in manualBuyers" :key="buyer.id" class="buyer-chip" :class="{active: manualForm.buyer_ids.includes(buyer.id)}" type="button" @click="toggleManualBuyer(buyer.id)">{{ buyer.name }}</button><em v-if="!manualBuyers.length">该账号暂无购买人，重新选择账号时会自动检测。</em></div></div>
            <label class="field"><span>闲鱼订单号</span><input v-model="manualForm.xianyu_order_id" placeholder="必填" /></label>
          </div>
          <footer class="console-utility-actions"><button class="btn" type="button" @click="closeUtilityPanel">取消</button><button class="btn primary" type="button" @click="createManualTask" :disabled="manualCreating || !canCreateManual">{{ manualCreating ? '创建中...' : '创建待审核申请' }}</button></footer>
        </section>

        <section v-if="pushDialogOpen" class="console-utility-content" aria-labelledby="push-settings-title">
          <div class="console-utility-scroll push-card">
            <div class="push-methods">
              <label class="push-method"><input v-model="pushForm.server_chan.enabled" type="checkbox" /><span>Server 酱</span></label><div v-if="pushForm.server_chan.enabled" class="push-fields"><input v-model="pushForm.server_chan.send_key" placeholder="SendKey" /></div>
              <label class="push-method"><input v-model="pushForm.pushplus.enabled" type="checkbox" /><span>PushPlus</span></label><div v-if="pushForm.pushplus.enabled" class="push-fields"><input v-model="pushForm.pushplus.token" placeholder="Token" /></div>
              <label class="push-method"><input v-model="pushForm.bark.enabled" type="checkbox" /><span>Bark</span></label><div v-if="pushForm.bark.enabled" class="push-fields"><input v-model="pushForm.bark.server" placeholder="Server" /><input v-model="pushForm.bark.key" placeholder="Key" /><label class="check-field compact-check"><input v-model="pushForm.bark.enhanced" type="checkbox" /><span>关键提醒</span></label></div>
              <label class="push-method"><input v-model="pushForm.ntfy.enabled" type="checkbox" /><span>ntfy</span></label><div v-if="pushForm.ntfy.enabled" class="push-fields"><input v-model="pushForm.ntfy.server" placeholder="Server" /><input v-model="pushForm.ntfy.topic" placeholder="Topic" /></div>
              <label class="push-method"><input v-model="pushForm.gotify.enabled" type="checkbox" /><span>Gotify</span></label><div v-if="pushForm.gotify.enabled" class="push-fields"><input v-model="pushForm.gotify.server" placeholder="Server" /><input v-model="pushForm.gotify.token" placeholder="Token" /></div>
              <label class="push-method"><input v-model="pushForm.ob11.enabled" type="checkbox" /><span>OneBot v11</span></label><div v-if="pushForm.ob11.enabled" class="push-fields mini-grid"><input v-model="pushForm.ob11.server" placeholder="Server" /><input v-model="pushForm.ob11.token" placeholder="Token（可空）" /><UiSelect v-model="pushForm.ob11.send_type" :options="sendTypeOptions" aria-label="OneBot 发送方式" :searchable="false" /><input v-model="pushForm.ob11.send_target" placeholder="目标 ID" /></div>
              <label class="push-method"><input v-model="pushForm.milky.enabled" type="checkbox" /><span>Milky</span></label><div v-if="pushForm.milky.enabled" class="push-fields mini-grid"><input v-model="pushForm.milky.server" placeholder="Server" /><input v-model="pushForm.milky.token" placeholder="Token（可空）" /><UiSelect v-model="pushForm.milky.send_type" :options="sendTypeOptions" aria-label="Milky 发送方式" :searchable="false" /><input v-model="pushForm.milky.send_target" placeholder="目标 ID" /></div>
            </div>
            <p v-if="pushMsg" class="tool-msg" role="status">{{ pushMsg }}</p>
          </div>
          <footer class="console-utility-actions"><button class="btn" type="button" @click="testPushConfig" :disabled="bhygBusy">测试推送</button><button class="btn primary" type="button" @click="savePushSettings" :disabled="bhygBusy">{{ bhygBusy ? '保存中...' : '保存推送' }}</button></footer>
        </section>
      </aside>
    </Transition>

    <Transition name="console-detail">
      <aside v-if="detailFor" class="console-detail-drawer" role="complementary" :class="`side-${detailDrawerSide}`" ref="detailDrawer" aria-labelledby="failure-detail-title">
        <header class="console-detail-head">
          <div><p class="eyebrow">Failure detail</p><h2 id="failure-detail-title">{{ detailFor }} · 上次失败详情</h2><span>最近一次执行失败的原因和日志尾部</span></div>
          <button ref="detailDrawerCloseButton" type="button" class="drawer-close" aria-label="关闭失败详情" @click="closeFailureDetail"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div v-if="detailResult" class="console-detail-body det-body">
          <div class="det-line"><span class="det-lbl">原因</span><span>{{ detailResult.reason || '—' }}</span></div>
          <div class="det-line" v-if="detailResult.order_id"><span class="det-lbl">订单</span><span>{{ detailResult.order_id }}</span></div>
          <div class="det-line"><span class="det-lbl">时间</span><span>{{ fmtTs(detailResult.ts) }}</span></div>
          <label class="det-log-label">日志尾巴</label>
          <pre class="det-log">{{ detailResult.detail || '（无详细输出）' }}</pre>
        </div>
        <footer class="console-detail-actions"><button class="btn" type="button" @click="closeFailureDetail">关闭</button></footer>
      </aside>
    </Transition>

  </div>
</template>

<script setup>
import PageHeader from './PageHeader.vue'
import { ref, computed, watch, nextTick, onMounted, onUnmounted, onActivated, onDeactivated } from 'vue'
import { formatWorkerLogSegments } from '../terminalLog'
import { selectWorkerLogSnapshot } from '../logSnapshot'
import { useLogFeed } from '../useLogFeed.js'
import { cppWorkerLogEntries } from '../cppWorkerLogAdapter.js'
import { BULK_APPROVAL_CONCURRENCY, runWithConcurrency } from '../concurrency'
import { ticketTargetText } from '../ticketDisplay'
import { taskCardSubtext } from '../taskCardHeader.js'
import { successfulSiblingTasks } from '../bookingDemand.js'
import { isTicketSelectable as ticketOptionSelectable } from '../ticketAvailability'
import { ALL_INSTANCE_OWNERS, filterInstanceRowsByOwner, instanceRowOwnerId } from '../instanceOwnerFilter'
import { filterInstanceRowsByKeyword } from '../instanceSearch'
import {
  appendArchivedSuccessCards,
  applyPendingPublicTaskApprovals,
  applyPendingPublicTaskPrograms,
  indexPublicTaskRunEvents,
  mergePublicTaskSnapshot,
  publicTaskHasStarted,
} from '../publicTaskSnapshot'
import { summarizeWorkerCapacity } from '../workerCapacity'
import {
  ALL_INSTANCE_CAMPAIGNS,
  filterInstanceRowsByCampaign,
  instanceCampaignDisplayNames,
  instanceTaskCampaignKey,
  instanceTaskCampaignScopeKey,
  instanceTaskSaleWindowTimestamp,
} from '../instanceCampaignFilter'
import { fetchOwnerDirectory, mergeOwnerDirectory, ownerRoleText } from '../ownerDirectory'
import { isPageDataFresh, pageDataPolicy } from '../pageDataPolicy.js'
import { createRefreshCoordinator } from '../refreshCoordinator'
import { mergeAuditApplicationRows } from '../auditCampaigns.js'
import { buildAccountActivityDirectory } from '../accountActivityDirectory.js'
import {
  ALL_MANUAL_ACTIVITIES,
  ALL_MANUAL_OWNERS,
  filterManualRequestAccounts,
  latestManualActivityKey,
  manualAccountOwnerId,
} from '../manualRequestFilters.js'
import { confirmAction, showNotice } from '../uiDialog.js'
import { api } from '../api'
import { useSchedulerStore } from '../stores/scheduler'
import { useAdminAuth } from '../auth'
import UiSelect from './UiSelect.vue'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'
import { filterBulkTaskRows } from '../bulkTaskScope.js'

const props = defineProps({
  cppConsole: { type: Boolean, default: false },
  cppSnapshot: { type: Object, default: null },
  cppRefresh: { type: Function, default: null },
  cppTaskAction: { type: Function, default: null },
  cppLogConnected: Boolean,
  cppSelectLog: { type: Function, default: null },
  cppTaskLogs: { type: Function, default: null },
  cppWorkerLogs: { type: Object, default: null },
  cppUpdateWorkerLogs: { type: Function, default: null },
})

const store = useSchedulerStore()
const auth = useAdminAuth()
const isSuperAdmin = auth.isSuperAdmin
const canViewTeam = auth.canViewTeam
const pageSyncState = computed(() => store.pageSyncState(props.cppConsole ? ['cpp'] : ['core', 'instances']))
const consoleConnected = computed(() => props.cppConsole || store.connected)
// 删除成功后的刷新可能仍会短暂返回旧快照；在本页生命周期内先隐藏该 Worker。
const dismissedWorkerIds = ref(new Set())
const list = computed(() => Object.entries(props.cppConsole ? (props.cppSnapshot?.workers || {}) : store.workers)
  .filter(([id]) => !dismissedWorkerIds.value.has(String(id)))
  .map(([id, w]) => ({ worker_id: id, ...w }))
  .sort((a, b) => a.worker_id.localeCompare(b.worker_id)))
const publicTasks = ref(Array.isArray(props.cppConsole ? props.cppSnapshot?.tasks : store.publicTasks) ? [...(props.cppConsole ? props.cppSnapshot.tasks : store.publicTasks)] : [])
const publicTaskRunEvents = computed(() => indexPublicTaskRunEvents(store.events))
const archivedSuccessTasks = ref([])
let archivedSuccessLoadedAt = 0
let archivedSuccessRequest = 0
let archivedSuccessLoading = false
let consoleArchiveActive = true
const displayedPublicTasks = computed(() => props.cppConsole
  ? publicTasks.value
  : appendArchivedSuccessCards(publicTasks.value, archivedSuccessTasks.value))
async function loadArchivedSuccesses() {
  if (props.cppConsole || !consoleArchiveActive || !auth.authenticated.value || archivedSuccessLoading || Date.now() - archivedSuccessLoadedAt < 90000) return
  const request = ++archivedSuccessRequest
  archivedSuccessLoading = true
  try {
    const result = await api.archivedPublicSuccesses()
    if (request !== archivedSuccessRequest) return
    archivedSuccessTasks.value = result.tasks || []
    archivedSuccessLoadedAt = Date.now()
  } catch (error) {
    if (request === archivedSuccessRequest) taskError.value = error.message || '历史成功申请读取失败'
  } finally {
    if (request === archivedSuccessRequest) archivedSuccessLoading = false
  }
}
watch([() => auth.state.user?.id, auth.perspective], () => {
  archivedSuccessRequest++
  archivedSuccessTasks.value = []
  archivedSuccessLoadedAt = 0
  archivedSuccessLoading = false
  loadArchivedSuccesses()
})
const successfulPeers = computed(() => successfulSiblingTasks(publicTasks.value))
const workerCapacity = computed(() => summarizeWorkerCapacity(list.value, publicTasks.value))
// 删除或拒绝接口成功后，该任务在本页生命周期内必然不可见。
// 记录已移除的任务，避免并发中的旧列表请求或 WebSocket 刷新把卡片短暂加回。
const dismissedPublicTaskIds = new Set()
// 审批接口响应可能先于并发列表请求返回；保留写接口的新状态直到列表追上。
const pendingApprovedPublicTasks = new Map()
const taskLoading = ref(false)
const consoleRefreshing = ref(false)
const taskLoaded = ref(Boolean(props.cppConsole ? props.cppSnapshot?.loaded : store.publicTasksLoaded))
const taskError = ref('')
const instanceFilter = ref('all')
const instanceOwnerFilter = ref(ALL_INSTANCE_OWNERS)
const instanceSearchKeyword = ref('')
const instanceOwners = ref(Array.isArray(props.cppConsole ? props.cppSnapshot?.owners : store.adminUsers) ? [...(props.cppConsole ? props.cppSnapshot.owners : store.adminUsers)] : [])
const createDialogOpen = ref(false)
const pushDialogOpen = ref(false)
const createPanelTrigger = ref(null)
const pushPanelTrigger = ref(null)
const utilityDrawer = ref(null)
const utilityCloseButton = ref(null)
const utilityDrawerSide = ref('right')
let utilityReturnFocus = null
const selectedCampaignKey = ref(ALL_INSTANCE_CAMPAIGNS)
const campaignClock = ref(Date.now())
const approvingAll = ref(false)
const releasingAll = ref(false)
const approvalProgress = ref(null)
const programSaveQueues = new Map()
const programSaveRevisions = new Map()
const pendingProgramSelections = new Map()
const sendTypeOptions = [
  { value: 'private', label: '私聊' },
  { value: 'group', label: '群聊' },
]
const approvingTasks = ref({})
const releasingTasks = ref({})
const deletingTasks = ref({})
const cloudPowering = ref({})
let campaignClockTimer = null
let taskRequestSeq = 0
let taskAppliedSeq = 0
let taskLoadSilent = true
let taskLoadForce = false

const runningCount = computed(() => instanceRows.value.filter(r => ['running', 'queued', 'busy', 'submitted'].includes(normalizedStatus(r))).length)
const stoppedCount = computed(() => instanceRows.value.filter(r => [
  'stopped',
  'stop_requested',
  'paused',
  'instance_stopping',
  'instance_stopped',
  'instance_stop_failed',
].includes(normalizedStatus(r))).length)
const successCount = computed(() => instanceRows.value.filter(r => normalizedStatus(r) === 'success').length)
const pendingReviewCount = computed(() => publicTasks.value.filter(t => ['pending_review', 'submitted', 'provision_failed'].includes(t.status || 'pending_review')).length)
const approveAllLabel = computed(() => {
  if (!approvingAll.value || !approvalProgress.value) return '一键审批'
  return `审批 ${approvalProgress.value.completed}/${approvalProgress.value.total}`
})
const taskMessageClass = computed(() => (
  /失败|错误|超时|没有待审批|请先等待/.test(taskError.value) ? 'err' : 'ok'
))
// 旧的 /instances 与 /settings 链接继续复用同一组件，但控制台统一呈现为单页工作台。
const currentSection = computed(() => 'instances')
const sectionTitle = computed(() => '任务调度')

const instanceRows = computed(() => {
  // 任务尚未完成首次同步时不能把云 Worker 当成独立实例渲染，否则任务到达后会整卡跳变。
  if (!taskLoaded.value) return []
  const usedWorkers = new Set()
  const rows = displayedPublicTasks.value.map(task => {
    const liveWorker = task.worker_id ? list.value.find(w => w.worker_id === task.worker_id) : null
    // 任务接口中的 task.worker 与 task.status 来自同一份后端快照，优先使用它；
    // 避免另一条 /workers 请求的新旧心跳覆盖任务状态后造成卡片来回闪变。
    const worker = task.worker || liveWorker || null
    if (worker) usedWorkers.add(worker.worker_id)
    return { key: task.task_id, task, worker, ended: isDone(task) || ['terminated', 'cancelled'].includes(task.status) }
  })
  for (const worker of list.value) {
    // public/cloud worker 都是一次性任务载体；它们必须通过申请记录展示，
    // 不能在任务快照短暂落后时作为独立卡片出现。
    const workerId = String(worker.worker_id || '')
    if (workerId.startsWith('public-worker-') || workerId.startsWith('cloud-worker-')) continue
    if (!usedWorkers.has(worker.worker_id)) rows.push({ key: worker.worker_id, task: null, worker, ended: worker.status === 'offline' })
  }
  return rows
})
const instanceOwnerOptions = computed(() => mergeOwnerDirectory(
  instanceOwners.value,
  displayedPublicTasks.value,
  auth.state.user,
))
// 代理下拉展示的是当前活动/开抢批次内的申请数，而不是账号数或全量历史申请数。
// 排除没有申请记录的孤立 worker，避免把运行实例误计为申请。
const campaignApplicationRows = computed(() => filterInstanceRowsByCampaign(
  instanceRows.value.filter(row => Boolean(row.task)),
  selectedCampaignKey.value,
))
const instanceOwnerSelectOptions = computed(() => [
  { value: ALL_INSTANCE_OWNERS, label: `全部代理 · ${campaignApplicationRows.value.length} 条` },
  ...instanceOwnerOptions.value.map(owner => ({
    value: String(owner.id),
    label: `${owner.username} · ${ownerRoleText(owner, auth.state.user)}${owner.active === false ? ' · 已停用' : ''} · ${ownerTaskCount(owner.id)} 条`,
  })),
])
const ownerScopedInstances = computed(() => filterInstanceRowsByOwner(
  instanceRows.value,
  instanceOwnerFilter.value,
  canViewTeam.value,
))
const bulkScopedInstances = computed(() => filterBulkTaskRows(instanceRows.value, {
  campaignKey: selectedCampaignKey.value,
  ownerFilter: instanceOwnerFilter.value,
  canViewTeam: canViewTeam.value,
}))
const pendingApprovalTasks = computed(() => bulkScopedInstances.value
  .map(row => row.task)
  .filter(task => (
    canManageRow({ task })
    && !task.job_id
    && ['pending_review', 'submitted', 'provision_failed'].includes(task.status || 'pending_review')
  )))
const releasableCloudTasks = computed(() => bulkScopedInstances.value
  .map(row => row.task)
  .filter(task => {
    const cloud = task.cloud || {}
    return Boolean(canManageRow({ task }) && cloud.instance_id && !cloud.released_at
      && (!cloud.release_requested_at || cloud.release_state === 'failed'))
  }))
const normalizedInstanceSearchKeyword = computed(() => instanceSearchKeyword.value.trim())
const keywordScopedInstances = computed(() => filterInstanceRowsByKeyword(
  ownerScopedInstances.value,
  normalizedInstanceSearchKeyword.value,
))
const campaignScopedInstances = computed(() => filterInstanceRowsByCampaign(
  keywordScopedInstances.value,
  selectedCampaignKey.value,
))
const selectedInstanceOwner = computed(() => instanceOwnerOptions.value.find(
  owner => String(owner.id) === String(instanceOwnerFilter.value),
))
const bulkActionScopeDescription = computed(() => {
  const campaign = selectedCampaign.value
  const campaignLabel = selectedCampaignKey.value === ALL_INSTANCE_CAMPAIGNS
    ? '全部活动'
    : campaign
      ? `${campaign.name} · ${campaign.deadlineLabel}`
      : '所选活动'
  const ownerLabel = canViewTeam.value
    ? (instanceOwnerFilter.value === ALL_INSTANCE_OWNERS
      ? '全部代理'
      : selectedInstanceOwner.value?.username || '所选代理')
    : (auth.state.user?.username || '当前代理')
  return `活动“${campaignLabel}”、代理“${ownerLabel}”`
})
const instanceOwnerSummary = computed(() => {
  const searchSummary = normalizedInstanceSearchKeyword.value
    ? `，匹配 ${keywordScopedInstances.value.length} 条`
    : ''
  if (!canViewTeam.value) {
    return `当前代理共 ${displayedPublicTasks.value.length} 条申请${searchSummary}`
  }
  if (instanceOwnerFilter.value === ALL_INSTANCE_OWNERS) {
    return `正在查看全部代理，共 ${displayedPublicTasks.value.length} 条申请${searchSummary}`
  }
  const ownerName = selectedInstanceOwner.value?.username || '所选代理'
  return `正在查看 ${ownerName}，共 ${ownerTaskCount(instanceOwnerFilter.value)} 条申请${searchSummary}`
})
const PENDING_INSTANCE_STATUSES = new Set(['pending_review', 'submitted', 'provision_failed'])
const RUNNING_INSTANCE_STATUSES = new Set([
  'approved',
  'provision_queued',
  'provisioning',
  'worker_booting',
  'dispatching',
  'running',
  'queued',
  'busy',
  'instance_starting',
])
const taskViewCounts = computed(() => campaignScopedInstances.value.reduce((counts, row) => {
  const status = normalizedStatus(row)
  counts.all += 1
  if (PENDING_INSTANCE_STATUSES.has(status)) counts.pending += 1
  if (RUNNING_INSTANCE_STATUSES.has(status)) counts.running += 1
  if (status === 'success') counts.success += 1
  return counts
}, { all: 0, pending: 0, running: 0, success: 0 }))
const taskViewLabel = computed(() => ({
  all: '全部申请',
  pending: '等待审核',
  running: '正在运行',
  success: '抢票成功',
}[instanceFilter.value] || '全部申请'))

function campaignTimestamp(task) {
  return instanceTaskSaleWindowTimestamp(task)
}

function campaignDisplayName(task) {
  return String(
    task?.assign_body?.project_name
    || task?.project_name
    || task?.label
    || (task?.project_id ? `项目 ${task.project_id}` : '未归属活动')
  ).trim()
}

function formatCampaignDeadline(timestamp) {
  if (!timestamp) return '开抢时间未记录'
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(timestamp)).replaceAll('/', '/') + ' 开抢'
}

function formatCampaignCountdown(timestamp, hasRunning) {
  if (!timestamp) return { label: '活动状态', value: hasRunning ? '进行中' : '待同步' }
  const difference = timestamp - campaignClock.value
  if (difference <= 0) return { label: '活动状态', value: hasRunning ? '进行中' : '已开票' }
  const seconds = Math.floor(difference / 1000)
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const rest = seconds % 60
  const clock = [hours, minutes, rest].map(part => String(part).padStart(2, '0')).join(':')
  const value = days ? `${days}天 ${clock}` : clock
  return { label: '距离开票', value }
}

const campaignGroups = computed(() => {
  const groups = new Map()
  const campaignNames = instanceCampaignDisplayNames(ownerScopedInstances.value)
  for (const row of ownerScopedInstances.value) {
    const task = row.task
    if (!task) continue
    const campaignKey = instanceTaskCampaignKey(task)
    const key = instanceTaskCampaignScopeKey(task)
    if (!groups.has(key)) {
      groups.set(key, {
        key,
        campaignKey,
        name: campaignNames.get(campaignKey) || campaignDisplayName(task),
        deadline: campaignTimestamp(task),
        applications: 0,
        successes: 0,
        tickets: 0,
        sessionIds: new Set(),
        hasRunning: false,
      })
    }
    const group = groups.get(key)
    const deadline = campaignTimestamp(task)
    if (deadline && (!group.deadline || deadline < group.deadline)) group.deadline = deadline
    group.applications += 1
    group.tickets += Math.max(1, Number(task.count || task.ticket_count || task.assign_body?.count || 1))
    group.successes += normalizedStatus(row) === 'success' ? 1 : 0
    group.hasRunning ||= RUNNING_INSTANCE_STATUSES.has(normalizedStatus(row))
    group.sessionIds.add(String(task.screen_id || task.assign_body?.screen_id || 'default'))
  }
  return [...groups.values()].map(group => {
    const countdown = formatCampaignCountdown(group.deadline, group.hasRunning)
    const statusLabel = group.hasRunning ? '进行中' : (group.deadline > campaignClock.value ? '待开票' : '已结束')
    return {
      ...group,
      sessions: group.sessionIds.size,
      deadlineLabel: formatCampaignDeadline(group.deadline),
      countdownLabel: countdown.label,
      countdown: countdown.value,
      statusLabel,
    }
  }).sort((left, right) => {
    if (left.hasRunning !== right.hasRunning) return left.hasRunning ? -1 : 1
    const leftFuture = left.deadline > campaignClock.value
    const rightFuture = right.deadline > campaignClock.value
    if (leftFuture !== rightFuture) return leftFuture ? -1 : 1
    return (right.deadline || 0) - (left.deadline || 0)
  })
})
const campaignActivityCount = computed(() => new Set(
  campaignGroups.value.map(campaign => campaign.campaignKey),
).size)
const campaignSelectOptions = computed(() => [
  { value: ALL_INSTANCE_CAMPAIGNS, label: `全部活动 · ${campaignActivityCount.value} 个` },
  ...campaignGroups.value.map(campaign => ({
    value: campaign.key,
    label: `${campaign.name} · ${campaign.deadline ? formatCampaignDeadline(campaign.deadline) : '开抢时间未记录'} · ${campaign.applications} 条`,
  })),
])
const allCampaignSummary = computed(() => {
  const campaigns = campaignGroups.value
  if (!campaigns.length) return null
  const applications = campaigns.reduce((sum, campaign) => sum + campaign.applications, 0)
  const successes = campaigns.reduce((sum, campaign) => sum + campaign.successes, 0)
  const tickets = campaigns.reduce((sum, campaign) => sum + campaign.tickets, 0)
  const sessions = campaigns.reduce((sum, campaign) => sum + campaign.sessions, 0)
  const hasRunning = campaigns.some(campaign => campaign.hasRunning)
  return {
    key: ALL_INSTANCE_CAMPAIGNS,
    name: '全部抢票活动',
    applications,
    successes,
    tickets,
    sessions,
    hasRunning,
    deadlineLabel: `共 ${campaignActivityCount.value} 个活动 · ${campaigns.length} 个开抢批次`,
    countdownLabel: '活动总览',
    countdown: hasRunning ? '运行中' : '已汇总',
    statusLabel: '全部',
  }
})
const selectedCampaign = computed(() => (
  selectedCampaignKey.value === ALL_INSTANCE_CAMPAIGNS
    ? allCampaignSummary.value
    : campaignGroups.value.find(campaign => campaign.key === selectedCampaignKey.value)
  || null
))
watch(campaignGroups, campaigns => {
  if (selectedCampaignKey.value === ALL_INSTANCE_CAMPAIGNS) return
  if (campaigns.some(campaign => campaign.key === selectedCampaignKey.value)) return
  selectedCampaignKey.value = ALL_INSTANCE_CAMPAIGNS
}, { immediate: true })
const instanceEmptyText = computed(() => {
  if (!taskLoaded.value) return '正在同步实例和任务信息…'
  if (selectedCampaignKey.value !== ALL_INSTANCE_CAMPAIGNS && !campaignScopedInstances.value.length) {
    if (normalizedInstanceSearchKeyword.value && keywordScopedInstances.value.length) {
      return '搜索结果不属于当前活动，请切换到“全部活动”。'
    }
    return `“${selectedCampaign.value?.name || '当前活动'}”暂无抢票实例。`
  }
  if (normalizedInstanceSearchKeyword.value) {
    if (campaignScopedInstances.value.length) return '匹配的申请不在当前状态分类中，请切换到“全部申请”。'
    return `未找到与“${normalizedInstanceSearchKeyword.value}”匹配的申请。`
  }
  return instanceOwnerFilter.value === ALL_INSTANCE_OWNERS
    ? '暂无抢票实例。用户提交或手动创建抢票申请后会出现在这里。'
    : `${selectedInstanceOwner.value?.username || '该代理'}暂无抢票申请。`
})
const filteredInstances = computed(() => {
  if (instanceFilter.value === 'all') return campaignScopedInstances.value
  return campaignScopedInstances.value.filter(row => {
    const s = normalizedStatus(row)
    if (instanceFilter.value === 'pending') return PENDING_INSTANCE_STATUSES.has(s)
    if (instanceFilter.value === 'running') return RUNNING_INSTANCE_STATUSES.has(s)
    if (instanceFilter.value === 'success') return s === 'success'
    return true
  })
})

function ownerTaskCount(ownerId) {
  const selected = String(ownerId)
  return campaignApplicationRows.value.filter(row => instanceRowOwnerId(row) === selected).length
}

async function loadInstanceOwners() {
  if (props.cppConsole) {
    instanceOwners.value = Array.isArray(props.cppSnapshot?.owners) ? [...props.cppSnapshot.owners] : []
    return
  }
  if (!canViewTeam.value) return
  try {
    instanceOwners.value = await fetchOwnerDirectory(() => store.refreshAdminUsers({ force: false }))
  } catch (error) {
    // 任务快照仍可提供已有归属，管理员目录失败不阻塞实例卡片。
    console.warn('[instances] 管理员目录加载失败，使用申请快照降级', error)
  }
}

const taskRefreshCoordinator = createRefreshCoordinator(async () => {
  const silent = taskLoadSilent
  const force = taskLoadForce
  taskLoadSilent = true
  taskLoadForce = false
  const result = await loadPublicTasksNow({ silent, force })
  return result
})

function loadPublicTasks(options = {}) {
  if (!options.silent) taskLoadSilent = false
  if (options.force) taskLoadForce = true
  return taskRefreshCoordinator.request().then(() => publicTasks.value)
}

async function loadPublicTasksNow(options = {}) {
  const silent = Boolean(options.silent)
  const requestSeq = ++taskRequestSeq
  if (!silent) taskLoading.value = true
  taskError.value = ''
  try {
    const snapshot = props.cppConsole && props.cppRefresh
      ? await props.cppRefresh({ silent })
      : null
    const tasks = props.cppConsole ? (snapshot?.tasks || []) : await store.refreshPublicTasks({ force: Boolean(options.force || silent) })
    // 慢请求不得覆盖后发先至的新快照。
    if (requestSeq >= taskAppliedSeq) {
      taskAppliedSeq = requestSeq
      commitPublicTasks(tasks)
    }
    return publicTasks.value
  } catch (e) {
    taskError.value = e.message || String(e)
    return publicTasks.value
  } finally {
    if (!silent) taskLoading.value = false
  }
}

function visiblePublicTaskSnapshot(tasks) {
  const snapshot = Array.isArray(tasks) ? tasks : []
  const visible = snapshot.filter(task => !dismissedPublicTaskIds.has(String(task?.task_id ?? '')))
  const approved = applyPendingPublicTaskApprovals(visible, pendingApprovedPublicTasks)
  return applyPendingPublicTaskPrograms(approved, pendingProgramSelections)
}

function commitPublicTasks(tasks) {
  const snapshot = visiblePublicTaskSnapshot(tasks)
  publicTasks.value = snapshot
  taskLoaded.value = true
  if (!props.cppConsole) {
    store.publicTasks = snapshot
    store.publicTasksLoaded = true
  }
}

function hydratePublicTasks(tasks) {
  publicTasks.value = visiblePublicTaskSnapshot(tasks)
  taskLoaded.value = props.cppConsole
    ? Boolean(props.cppSnapshot?.loaded)
    : Boolean(store.publicTasksLoaded)
}

function dismissPublicTask(taskId) {
  const normalizedTaskId = String(taskId ?? '')
  if (!normalizedTaskId) return
  dismissedPublicTaskIds.add(normalizedTaskId)
  pendingApprovedPublicTasks.delete(normalizedTaskId)
  commitPublicTasks(publicTasks.value)
}

async function refreshConsole() {
  loadArchivedSuccesses()
  if (consoleRefreshing.value) return
  consoleRefreshing.value = true
  try {
    if (props.cppConsole) {
      await loadPublicTasks({ silent: false })
      await loadInstanceOwners()
      return
    }
    await Promise.all([
      store.refreshAll(),
      loadPublicTasks({ silent: false, force: true }),
      loadInstanceOwners(),
    ])
  } finally {
    consoleRefreshing.value = false
  }
}

async function removeWorker(w) {
  if (props.cppConsole) return
  const tip = `移除 Worker「${w.worker_id}」？这会停止该 Worker 并终止正在运行的抢票进程。`
  if (!await confirmAction(tip, { title: '移除 Worker' })) return
  try {
    await api.workerDelete(w.worker_id)
    dismissedWorkerIds.value = new Set([...dismissedWorkerIds.value, String(w.worker_id)])
    if (logFor.value === w.worker_id) logFor.value = ''
    await Promise.all([
      store.refreshAll(),
      loadPublicTasks({ silent: true }),
    ])
  }
  catch (e) { await showNotice('移除失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' }) }
}

async function deleteInstance(row) {
  if (row.worker) await removeWorker(row.worker)
}

async function approveInstance(row) {
  const taskId = row.task?.task_id
  if (!taskId) return
  const program = taskProgram(row.task)
  if (!await confirmAction(`审核通过「${taskId}」，并创建一台使用 ${toolName(program)} 的阿里云抢票服务器？`, { title: '审核并创建服务器', tone: 'default' })) return
  approvingTasks.value = { ...approvingTasks.value, [taskId]: true }
  try {
    const response = props.cppConsole
      ? await props.cppTaskAction?.(taskId, 'approve')
      : await api.adminApprovePublicTask(taskId, program)
    if (!props.cppConsole) rememberApprovedPublicTask(taskId, response?.task)
    await refreshConsole()
  } catch (e) {
    await showNotice('审核/创建云服务器失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' })
    await loadPublicTasks({ silent: true })
  } finally {
    const next = { ...approvingTasks.value }
    delete next[taskId]
    approvingTasks.value = next
  }
}

function updatePublicTaskProgram(taskId, program) {
  const index = publicTasks.value.findIndex(task => task.task_id === taskId)
  if (index < 0) return
  const task = publicTasks.value[index]
  const next = [...publicTasks.value]
  next[index] = {
    ...task,
    program,
    assign_body: {
      ...(task.assign_body || {}),
      program,
    },
  }
  commitPublicTasks(next)
}

async function chooseProgram(row, program) {
  const taskId = row.task?.task_id
  if (!taskId || !canChooseProgram(row)) return
  const normalizedProgram = String(program || '').toLowerCase()
  if (!['bhyg', 'biliticket'].includes(normalizedProgram)) return
  if (normalizedProgram === 'biliticket' && Number(row.task.id_bind) === 0) return
  if (taskProgram(row.task) === normalizedProgram) return

  const revision = (programSaveRevisions.get(taskId) || 0) + 1
  programSaveRevisions.set(taskId, revision)
  pendingProgramSelections.set(String(taskId), normalizedProgram)
  taskError.value = ''
  // 先更新卡片，再将保存请求按实例排队；快速连续切换不会被旧响应覆盖。
  updatePublicTaskProgram(taskId, normalizedProgram)
  const previousSave = programSaveQueues.get(taskId) || Promise.resolve()
  const currentSave = previousSave
    .catch(() => undefined)
    .then(() => props.cppConsole
      ? Promise.resolve({ task: null })
      : api.adminSetPublicTaskProgram(taskId, normalizedProgram))
  programSaveQueues.set(taskId, currentSave)

  try {
    const result = await currentSave
    if (programSaveRevisions.get(taskId) !== revision) return
    if (result.task) updatePublicTaskSnapshot(taskId, result.task)
  } catch (e) {
    if (programSaveRevisions.get(taskId) !== revision) return
    pendingProgramSelections.delete(String(taskId))
    taskError.value = `抢票工具保存失败: ${e.message || e}`
    // 保存失败时以服务端状态为准，避免界面与实际抢票工具不一致。
    await loadPublicTasks({ silent: true })
  } finally {
    if (programSaveQueues.get(taskId) === currentSave) programSaveQueues.delete(taskId)
    if (programSaveRevisions.get(taskId) === revision) {
      pendingProgramSelections.delete(String(taskId))
      programSaveRevisions.delete(taskId)
    }
  }
}

async function approveAllInstances() {
  const candidates = pendingApprovalTasks.value.map(task => ({
    taskId: task.task_id,
    label: task.label || task.task_id,
    program: taskProgram(task),
  }))
  if (!candidates.length) {
    taskError.value = '当前范围内没有待审批申请。'
    return
  }
  const programCounts = candidates.reduce((counts, task) => {
    counts[task.program] = (counts[task.program] || 0) + 1
    return counts
  }, {})
  const summary = [
    programCounts.bhyg ? `BHYG ${programCounts.bhyg} 台` : '',
    programCounts.biliticket ? `Biliticket ${programCounts.biliticket} 台` : '',
  ].filter(Boolean).join('，')
  if (!await confirmAction(
    `${bulkActionScopeDescription.value}，一键通过 ${candidates.length} 条申请（${summary}）。系统将最多 ${BULK_APPROVAL_CONCURRENCY} 路并发创建，所有 Worker 并行启动；单台异常不会阻塞其他任务。是否继续？`,
    { title: '批量审批', tone: 'default', confirmText: '开始创建' },
  )) return
  approvingAll.value = true
  taskError.value = ''
  approvalProgress.value = {
    total: candidates.length,
    completed: 0,
    started: 0,
    failed: 0,
    phase: `准备 ${BULK_APPROVAL_CONCURRENCY} 路并发创建`,
    current: '',
  }
  const failures = []
  const accepted = []
  try {
    approvalProgress.value.phase = `正在并发创建服务器（最多 ${BULK_APPROVAL_CONCURRENCY} 路）`
    await runWithConcurrency(candidates, BULK_APPROVAL_CONCURRENCY, async candidate => {
      approvalProgress.value.current = `${toolName(candidate.program)} · ${candidate.label}`
      approvingTasks.value = { ...approvingTasks.value, [candidate.taskId]: true }
      try {
        const response = props.cppConsole
          ? await props.cppTaskAction?.(candidate.taskId, 'approve')
          : await api.adminApprovePublicTask(candidate.taskId, candidate.program)
        if (response.task) {
          updatePublicTaskSnapshot(candidate.taskId, response.task)
        }
        accepted.push(candidate)
      } catch (e) {
        approvalProgress.value.failed += 1
        failures.push(`${candidate.label}：${e.message || e}`)
        clearApprovingTask(candidate.taskId)
      } finally {
        approvalProgress.value.completed += 1
      }
    })

    if (accepted.length) {
      approvalProgress.value.phase = `${accepted.length} 台服务器正在并行启动`
      approvalProgress.value.current = '集中等待 Worker 上线并接收任务'
      const activations = await waitForApprovedTasks(accepted)
      for (const { candidate, result } of activations) {
        if (result === 'ready') {
          approvalProgress.value.started += 1
        } else {
          approvalProgress.value.failed += 1
          failures.push(`${candidate.label}：${result}`)
        }
        clearApprovingTask(candidate.taskId)
      }
    }

    await loadPublicTasks({ silent: true })
    taskError.value = failures.length
      ? `批量审批完成：已启动 ${approvalProgress.value.started} 台，异常 ${failures.length} 台。${failures.join('；')}`
      : `批量审批完成：${approvalProgress.value.started} 台服务器均已使用所选抢票工具上线并接收任务。`
  } finally {
    for (const candidate of candidates) clearApprovingTask(candidate.taskId)
    approvingAll.value = false
    approvalProgress.value = null
  }
}

function updatePublicTaskSnapshot(taskId, task) {
  const index = publicTasks.value.findIndex(item => item.task_id === taskId)
  if (index < 0) return
  const next = [...publicTasks.value]
  next[index] = mergePublicTaskSnapshot(next[index], task)
  commitPublicTasks(next)
}

function rememberApprovedPublicTask(taskId, task) {
  if (!task || typeof task !== 'object') return
  const normalizedTaskId = String(taskId ?? '')
  if (!normalizedTaskId) return
  pendingApprovedPublicTasks.set(normalizedTaskId, task)
  updatePublicTaskSnapshot(taskId, task)
}

function clearApprovingTask(taskId) {
  if (!approvingTasks.value[taskId]) return
  const next = { ...approvingTasks.value }
  delete next[taskId]
  approvingTasks.value = next
}

async function waitForApprovedTasks(candidates, timeoutMs = 180000) {
  const deadline = Date.now() + timeoutMs
  const pending = new Map(candidates.map(candidate => [candidate.taskId, candidate]))
  const results = []
  let approvalPollDelayMs = 2_000
  while (pending.size && Date.now() < deadline) {
    const jitterMs = Math.floor(Math.random() * Math.min(1_000, approvalPollDelayMs * 0.2))
    await new Promise(resolve => setTimeout(resolve, approvalPollDelayMs + jitterMs))
    await loadPublicTasks({ silent: true })
    for (const [taskId, candidate] of [...pending.entries()]) {
      const task = publicTasks.value.find(item => item.task_id === taskId)
      let result = ''
      if (!task) {
        result = '任务记录消失'
      } else if (task.job_id || ['queued', 'running', 'success'].includes(task.status)) {
        result = 'ready'
      } else if (['provision_failed', 'dispatch_failed', 'failed', 'terminated', 'cancelled'].includes(task.status)) {
        result = task.provision_error || task.dispatch_error || task.reason || `状态 ${task.status}`
      }
      if (!result) continue
      pending.delete(taskId)
      results.push({ candidate, result })
      if (approvalProgress.value) {
        approvalProgress.value.current = result === 'ready'
          ? `${candidate.label} 已上线`
          : `${candidate.label} 启动异常`
      }
    }
    approvalPollDelayMs = Math.min(approvalPollDelayMs * 1.5, 10_000)
  }
  for (const candidate of pending.values()) {
    results.push({
      candidate,
      result: '等待 Worker 上线超时，系统仍会在后台继续恢复',
    })
  }
  return results
}

async function dispatchInstance(row) {
  const taskId = row.task?.task_id
  if (!taskId) return
  if (!await confirmAction(`重新派发「${taskId}」会释放当前云服务器，并保留申请信息重新开一台新服务器继续抢票。确认继续？`, { title: '重新派发申请', confirmText: '重新派发' })) return
  try {
    if (props.cppConsole) await props.cppTaskAction?.(taskId, 'start')
    else await api.adminDispatchPublicTask(taskId)
    await refreshConsole()
  } catch (e) {
    await showNotice('重新派发失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' })
    await loadPublicTasks({ silent: true })
  }
}

async function rejectInstance(row) {
  const taskId = row.task?.task_id
  if (!taskId) return
  if (!await confirmAction(`确认拒绝申请「${taskId}」？拒绝后该申请将不再继续处理。`, { title: '拒绝申请', confirmText: '确认拒绝' })) return
  try {
    if (props.cppConsole) await props.cppTaskAction?.(taskId, 'reject')
    else await api.adminRejectPublicTask(taskId, '')
    dismissPublicTask(taskId)
    refreshConsole().catch(error => {
      console.warn('[instances] 拒绝成功后的后台刷新失败', error)
    })
  } catch (e) {
    await showNotice('拒绝失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' })
  }
}

async function releaseCloudInstance(row) {
  const taskId = row.task?.task_id
  if (!taskId) return
  if (!await confirmAction(`释放「${taskId}」绑定的阿里云服务器？运行中的抢票会停止。`, { title: '释放云服务器', confirmText: '确认释放' })) return
  releasingTasks.value = { ...releasingTasks.value, [taskId]: true }
  try {
    if (props.cppConsole) {
      await props.cppTaskAction?.(taskId, 'release')
      dismissPublicTask(taskId)
    } else await api.adminReleasePublicTaskCloud(taskId)
    await refreshConsole()
  } catch (e) {
    await showNotice('释放失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' })
  } finally {
    const next = { ...releasingTasks.value }
    delete next[taskId]
    releasingTasks.value = next
  }
}

async function releaseAllInstances() {
  const candidates = releasableCloudTasks.value
  if (!candidates.length) {
    taskError.value = '当前范围内没有可释放的云服务器。'
    return
  }
  if (!await confirmAction(
    `${bulkActionScopeDescription.value}，一键释放 ${candidates.length} 台云服务器？对应运行中的抢票进程都会终止。`,
    { title: '批量释放', confirmText: '确认释放' },
  )) return
  releasingAll.value = true
  taskError.value = ''
  releasingTasks.value = Object.fromEntries(candidates.map(task => [task.task_id, true]))
  try {
    const result = props.cppConsole
      ? await Promise.all(candidates.map(async task => {
        await props.cppTaskAction?.(task.task_id, 'release')
        dismissPublicTask(task.task_id)
      })).then(() => ({ requested: candidates.length, released: candidates.length, failed: 0 }))
      : await api.adminReleaseAllPublicTaskClouds(candidates.map(task => task.task_id))
    await refreshConsole()
    taskError.value = !result.requested
      ? '当前没有可释放的云服务器。'
      : Number.isInteger(result.queued)
      ? `已登记 ${result.queued} 台待释放${result.already_pending ? `，另有 ${result.already_pending} 台已在处理中` : ''}。后台将分批释放。`
      : result.failed
      ? `已提交 ${result.released} 台释放请求，${result.failed} 台失败。`
      : `已提交 ${result.released} 台云服务器的释放请求。`
  } catch (e) {
    taskError.value = `一键释放失败: ${e.message || e}`
    await loadPublicTasks({ silent: true })
  } finally {
    releasingTasks.value = {}
    releasingAll.value = false
  }
}

async function deleteTaskRecord(row) {
  const taskId = row.task?.task_id
  if (!taskId || !canDeleteTaskRecord(row)) return
  const failedCppProvision = props.cppConsole && normalizedStatus(row) === 'provision_failed'
  const targetLabel = failedCppProvision ? 'CPP 创建失败申请' : '抢票记录'
  if (!await confirmAction(`删除${targetLabel}「${taskId}」？该操作只清理管理端记录，不会删除用户账号。`, { title: `删除${targetLabel}`, confirmText: '确认删除' })) return
  deletingTasks.value = { ...deletingTasks.value, [taskId]: true }
  try {
    if (props.cppConsole) await props.cppTaskAction?.(taskId, 'delete')
    else await api.adminDeletePublicTask(taskId)
    dismissPublicTask(taskId)
    await refreshConsole()
  } catch (e) {
    await showNotice('删除记录失败: ' + (e.message || e), { title: '操作失败', tone: 'danger' })
    await loadPublicTasks({ silent: true })
  } finally {
    const next = { ...deletingTasks.value }
    delete next[taskId]
    deletingTasks.value = next
  }
}

const detailFor = ref('')        // 查看失败 detail 的 worker_id（空 = 不显示）
const detailDrawer = ref(null)
const detailDrawerCloseButton = ref(null)
const detailDrawerSide = ref('right')
let detailDrawerReturnFocus = null
const detailResult = computed(() => {
  const w = list.value.find(x => x.worker_id === detailFor.value)
  return w ? w.last_result : null
})

const logFor = ref('')           // 查看实时日志的 worker_id（空 = 不显示）
const logClearedAt = ref({})
const logConnected = computed(() => props.cppConsole ? props.cppLogConnected : store.connected)
const currentLogs = id => (props.cppConsole ? props.cppWorkerLogs?.[id] : store.workerLogs[id]) || []
const {
  logPre, logAutoScroll, history: logHistory, moreHistory, historyBusy, failed: logFailed,
  onLogScroll, onLogAutoScrollChange, loadOlder, resetView, sync: syncLogs,
} = useLogFeed({
  worker: logFor,
  connected: logConnected,
  clearedAt: logClearedAt,
  current: currentLogs,
  select(id) {
    if (props.cppConsole) props.cppSelectLog?.(id)
    else store.wsClient?.setLogWorker(id)
  },
  async read(id, cursor) {
    if (!props.cppConsole) return api.workerRecentLogs(id, cursor)
    const task = instanceRows.value.find(row => rowWorkerId(row) === id)?.task
    if (!task || !props.cppTaskLogs) throw new Error('等待实例同步')
    const payload = await props.cppTaskLogs(task.task_id, cursor)
    if ('has_more' in payload) return payload
    return { lines: selectWorkerLogSnapshot(currentLogs(id), payload.lines) }
  },
  update(id, lines) {
    if (props.cppConsole) props.cppUpdateWorkerLogs?.(id, lines)
    else store.workerLogs[id] = lines
  },
})
const selectedLogIsBiliticket = computed(() => {
  if (!logFor.value) return false
  const row = instanceRows.value.find(x => rowWorkerId(x) === logFor.value)
  if (!row) return false
  const program = row.task ? taskProgram(row.task) : row.worker?.program
  return String(program || '').toLowerCase() === 'biliticket'
})
const logSegments = computed(() => {
  if (!taskLoaded.value) return [{ type: 'text', text: '（正在同步实例任务，完成后显示对应日志。）' }]
  if (!logFor.value) return [{ type: 'text', text: '（未选择实例。点击左侧卡片的“日志”按钮后，这里会显示对应 worker 的实时黑盒输出。）' }]
  const entries = logHistory.value || currentLogs(logFor.value)
  const buf = props.cppConsole ? cppWorkerLogEntries({ lines: entries.map(row => row.line) }) : entries
  if (!buf.length) return [{ type: 'text', text: '（暂无日志。worker 拉起黑盒后实时输出会出现在这里。）' }]
  return formatWorkerLogSegments(buf, selectedLogIsBiliticket.value)
})
const logTailRevision = computed(() => {
  const workerId = logFor.value
  if (!workerId) return ''
  const entries = props.cppConsole
    ? (props.cppWorkerLogs?.[workerId] || [])
    : (store.workerLogs[workerId] || [])
  const tail = entries.at(-1) || {}
  return JSON.stringify([workerId, entries.length, tail.ts ?? null, tail.line ?? '', Boolean(tail.error)])
})
function clearLogs(id) {
  if (!id) return
  resetView()
  logClearedAt.value = { ...logClearedAt.value, [id]: Date.now() / 1000 }
  if (props.cppConsole) props.cppUpdateWorkerLogs?.(id, [])
  else store.workerLogs[id] = []
}

const bhygBusy = ref(false)
const bhygMsg = ref('')
const pushMsg = ref('')
const cachedBhygSettings = store.bhygSettings || {}
const bhygLoaded = ref(Boolean(store.navigationSettingsLoaded))
const bhygForm = ref({
  order_interval_ms: Math.round(Number(cachedBhygSettings.order_interval ?? 0.3) * 1000),
  after_sale_begin_delay_ms: Math.round(Number(cachedBhygSettings.after_sale_begin_delay ?? 0) * 1000),
  debug: Boolean(cachedBhygSettings.debug ?? true),
})

const KNOWN_PUSH_ACTIONS = ['server_chan', 'pushplus', 'bark', 'ntfy', 'gotify', 'ob11', 'milky']
const PUSH_DEFAULTS = {
  server_chan: { enabled: false, send_key: '' },
  pushplus: { enabled: false, token: '' },
  bark: { enabled: false, server: 'https://api.day.app', key: '', enhanced: false },
  ntfy: { enabled: false, server: 'https://ntfy.sh', topic: '' },
  gotify: { enabled: false, server: '', token: '' },
  ob11: { enabled: false, server: '', token: '', send_type: 'private', send_target: '' },
  milky: { enabled: false, server: '', token: '', send_type: 'private', send_target: '' },
}
const pushForm = ref(clonePushDefaults())
const hiddenPushConfig = ref({ push_actions: [] })

function clonePushDefaults() {
  return JSON.parse(JSON.stringify(PUSH_DEFAULTS))
}

function trimValue(value) {
  return String(value || '').trim()
}

function requirePush(value, label) {
  const v = trimValue(value)
  if (!v) throw new Error(`${label} 不能为空`)
  return v
}

function normalizeTarget(value, label) {
  const v = requirePush(value, label)
  return /^\d+$/.test(v) ? Number(v) : v
}

function applyPushConfig(config) {
  const source = config && typeof config === 'object' ? config : {}
  const next = clonePushDefaults()
  const actions = Array.isArray(source.push_actions) ? source.push_actions : []
  const hiddenActions = []
  for (const action of actions) {
    if (!KNOWN_PUSH_ACTIONS.includes(action)) {
      hiddenActions.push(action)
      continue
    }
    const current = source[action] || {}
    next[action] = { ...next[action], ...current, enabled: true }
  }
  hiddenPushConfig.value = { push_actions: hiddenActions }
  for (const action of hiddenActions) {
    if (source[action]) hiddenPushConfig.value[action] = source[action]
  }
  pushForm.value = next
}
if (store.pushSettings) {
  applyPushConfig(store.pushSettings.push_config || { push_actions: [] })
}
function buildPushConfig() {
  const out = { push_actions: [...(hiddenPushConfig.value.push_actions || [])] }
  for (const action of out.push_actions) {
    if (hiddenPushConfig.value[action]) out[action] = hiddenPushConfig.value[action]
  }
  const f = pushForm.value
  if (f.server_chan.enabled) {
    out.push_actions.push('server_chan')
    out.server_chan = { send_key: requirePush(f.server_chan.send_key, 'Server 酱 SendKey') }
  }
  if (f.pushplus.enabled) {
    out.push_actions.push('pushplus')
    out.pushplus = { token: requirePush(f.pushplus.token, 'PushPlus Token') }
  }
  if (f.bark.enabled) {
    out.push_actions.push('bark')
    out.bark = {
      server: requirePush(f.bark.server, 'Bark Server'),
      key: requirePush(f.bark.key, 'Bark Key'),
      enhanced: Boolean(f.bark.enhanced),
    }
  }
  if (f.ntfy.enabled) {
    out.push_actions.push('ntfy')
    out.ntfy = {
      server: requirePush(f.ntfy.server, 'ntfy Server'),
      topic: requirePush(f.ntfy.topic, 'ntfy Topic'),
    }
  }
  if (f.gotify.enabled) {
    out.push_actions.push('gotify')
    out.gotify = {
      server: requirePush(f.gotify.server, 'Gotify Server'),
      token: requirePush(f.gotify.token, 'Gotify Token'),
    }
  }
  if (f.ob11.enabled) {
    out.push_actions.push('ob11')
    out.ob11 = {
      server: requirePush(f.ob11.server, 'OneBot Server'),
      token: trimValue(f.ob11.token),
      send_type: f.ob11.send_type === 'group' ? 'group' : 'private',
      send_target: normalizeTarget(f.ob11.send_target, 'OneBot 目标 ID'),
    }
  }
  if (f.milky.enabled) {
    out.push_actions.push('milky')
    out.milky = {
      server: requirePush(f.milky.server, 'Milky Server'),
      token: trimValue(f.milky.token),
      send_type: f.milky.send_type === 'group' ? 'group' : 'private',
      send_target: normalizeTarget(f.milky.send_target, 'Milky 目标 ID'),
    }
  }
  return out
}

async function loadBhygSettings() {
  bhygBusy.value = true
  bhygMsg.value = ''
  pushMsg.value = ''
  try {
    const settings = await store.refreshNavigationSettings({
      superAdmin: isSuperAdmin.value,
      force: false,
    })
    if (isSuperAdmin.value && settings.bhyg) {
      const r = settings.bhyg
      bhygForm.value = {
        order_interval_ms: Math.round(Number(r.order_interval ?? 0.3) * 1000),
        after_sale_begin_delay_ms: Math.round(Number(r.after_sale_begin_delay ?? 0) * 1000),
        debug: Boolean(r.debug ?? true),
      }
    }
    const push = settings.push || {}
    applyPushConfig(push.push_config || { push_actions: [] })
  } catch (e) {
    pushMsg.value = '设置加载失败: ' + (e.message || e)
  } finally {
    bhygLoaded.value = true
    bhygBusy.value = false
  }
}

function focusUtilityPanel(trigger) {
  utilityReturnFocus = trigger
  utilityDrawerSide.value = drawerSideFromTrigger(utilityReturnFocus)
  nextTick(() => utilityCloseButton.value?.focus())
}

function closeUtilityPanel() {
  const returnFocus = utilityReturnFocus
  createDialogOpen.value = false
  pushDialogOpen.value = false
  utilityReturnFocus = null
  nextTick(() => returnFocus?.focus())
}

function toggleCreatePanel() {
  if (createDialogOpen.value) {
    closeUtilityPanel()
    return
  }
  pushDialogOpen.value = false
  createDialogOpen.value = true
  initializeManualRequestFilters()
  focusUtilityPanel(createPanelTrigger.value)
  prepareManualRequestFilters()
}

async function openPushDialog() {
  if (pushDialogOpen.value) {
    closeUtilityPanel()
    return
  }
  createDialogOpen.value = false
  pushDialogOpen.value = true
  focusUtilityPanel(pushPanelTrigger.value)
  if (!bhygLoaded.value || !isPageDataFresh(store.dataSync.settings, pageDataPolicy('settings'))) await loadBhygSettings()
}

function onConsoleKeydown(event) {
  if (event.key !== 'Escape') return
  if (detailFor.value) closeFailureDetail()
  else if (createDialogOpen.value || pushDialogOpen.value) closeUtilityPanel()
}

function onConsolePointerdown(event) {
  if (detailFor.value && pointerIsOutsideDrawer(event, detailDrawer.value, detailDrawerReturnFocus)) {
    closeFailureDetail()
    return
  }
  if ((createDialogOpen.value || pushDialogOpen.value) && pointerIsOutsideDrawer(event, utilityDrawer.value, utilityReturnFocus)) {
    closeUtilityPanel()
  }
}

async function saveBhygSettings() {
  bhygBusy.value = true
  bhygMsg.value = ''
  try {
    const r = await api.bhygSettingsSave({
      order_interval: Number(bhygForm.value.order_interval_ms || 300) / 1000,
      after_sale_begin_delay: Number(bhygForm.value.after_sale_begin_delay_ms || 0) / 1000,
      debug: Boolean(bhygForm.value.debug),
    })
    bhygForm.value = {
      order_interval_ms: Math.round(Number(r.order_interval ?? 0.3) * 1000),
      after_sale_begin_delay_ms: Math.round(Number(r.after_sale_begin_delay ?? 0) * 1000),
      debug: Boolean(r.debug ?? true),
    }
    store.bhygSettings = r
    store.bhygSettingsLoaded = true
    bhygLoaded.value = true
    bhygMsg.value = '参数已保存，后续新提交的抢票申请会使用最新参数。'
  } catch (e) {
    bhygMsg.value = '参数保存失败: ' + (e.message || e)
  }
  bhygBusy.value = false
}

async function savePushSettings() {
  bhygBusy.value = true
  pushMsg.value = ''
  try {
    const r = await api.pushSettingsSave({ push_config: buildPushConfig() })
    applyPushConfig(r.push_config || { push_actions: [] })
    pushMsg.value = '推送设置已保存，实例抢票成功后会发送通知。'
    closeUtilityPanel()
  } catch (e) {
    pushMsg.value = '推送保存失败: ' + (e.message || e)
  } finally {
    bhygBusy.value = false
  }
}

async function testPushConfig() {
  bhygBusy.value = true
  pushMsg.value = ''
  try {
    const pushConfig = buildPushConfig()
    if (!pushConfig.push_actions.length) {
      pushMsg.value = '推送配置为空，未发送测试。'
      return
    }
    const r = await api.pushSettingsTest({ push_config: pushConfig })
    pushMsg.value = r.success ? '测试推送已发送。' : `测试推送失败: ${r.error || r.status || 'unknown'}`
  } catch (e) {
    pushMsg.value = '测试推送失败: ' + (e.message || e)
  } finally {
    bhygBusy.value = false
  }
}

const manualForm = ref({
  account_id: '',
  project_id: '',
  screen_id: '',
  sku_id: '',
  buyer_ids: [],
  contact_name: '',
  contact_tel: '',
  count: 1,
  xianyu_order_id: '',
})
const manualOwnerId = ref(ALL_MANUAL_OWNERS)
const manualActivityKey = ref(ALL_MANUAL_ACTIVITIES)
const manualFiltersLoading = ref(false)
const manualScreens = ref([])
const manualEventName = ref('')
const manualIdBind = ref(null)
const manualLoading = ref(false)
const manualCreating = ref(false)
const manualMsg = ref('')
const manualOk = ref(false)

const manualAccounts = computed(() => Object.entries(store.accounts || {})
  .map(([id, account]) => ({
    id,
    ...account,
    buyers: account.buyers || [],
    hasCookie: account.has_cookie ?? account.hasCookie ?? false,
    cookieStatus: account.cookie_status || (account.has_cookie ? 'unknown' : 'missing'),
  }))
  .filter(account => account.hasCookie && account.cookieStatus !== 'invalid'))
const manualActivityRows = computed(() => [
  ...mergeAuditApplicationRows(store.auditResults, store.auditApplications),
  ...publicTasks.value,
])
const manualActivityDirectory = computed(() => buildAccountActivityDirectory({
  rows: manualActivityRows.value,
  catalog: store.ticketCatalog || [],
  accountIds: manualAccounts.value.map(account => account.id),
  activityOverrides: Object.fromEntries(
    manualAccounts.value
      .filter(account => Number(account.activity_project_id) > 0)
      .map(account => [account.id, Number(account.activity_project_id)]),
  ),
}))
const manualActivities = computed(() => manualActivityDirectory.value.activities)
const manualSelectedActivity = computed(() => (
  manualActivities.value.find(activity => activity.key === manualActivityKey.value) || null
))
const manualActivityScopedAccounts = computed(() => filterManualRequestAccounts(manualAccounts.value, {
  ownerId: ALL_MANUAL_OWNERS,
  activityKey: manualActivityKey.value,
  activityAccountIds: manualSelectedActivity.value?.accountIds,
}))
const manualOwnerDirectory = computed(() => mergeOwnerDirectory(
  instanceOwners.value,
  manualAccounts.value,
  auth.state.user,
))
const manualOwnerOptions = computed(() => {
  const owners = manualOwnerDirectory.value
    .map(owner => ({
      ...owner,
      count: manualActivityScopedAccounts.value.filter(account => (
        String(account.owner_admin_id ?? '') === String(owner.id)
      )).length,
    }))
    .filter(owner => owner.count > 0)
  return [
    { value: ALL_MANUAL_OWNERS, label: `全部代理 · ${manualActivityScopedAccounts.value.length} 个账号` },
    ...owners.map(owner => ({
      value: String(owner.id),
      label: `${owner.username} · ${ownerRoleText(owner, auth.state.user)} · ${owner.count} 个账号`,
    })),
  ]
})
const manualActivityOptions = computed(() => [
  { value: ALL_MANUAL_ACTIVITIES, label: `全部活动 · ${manualAccounts.value.length} 个账号` },
  ...manualActivities.value.map(activity => ({
    value: activity.key,
    label: `${activity.label} · ${activity.note} · ${activity.count} 个账号`,
  })),
])
const manualFilteredAccounts = computed(() => filterManualRequestAccounts(manualAccounts.value, {
  ownerId: manualOwnerId.value,
  activityKey: manualActivityKey.value,
  activityAccountIds: manualSelectedActivity.value?.accountIds,
}))
const manualSelectedAccount = computed(() => manualAccounts.value.find(account => account.id === manualForm.value.account_id) || null)
const manualBuyers = computed(() => manualSelectedAccount.value?.buyers || [])
const manualSelectedScreen = computed(() => manualScreens.value.find(screen => manualScreenKey(screen) === manualForm.value.screen_id) || null)
const manualSkus = computed(() => manualSelectedScreen.value?.skus || [])
const manualSelectedSku = computed(() => manualSkus.value.find(sku => String(sku.sku_id) === String(manualForm.value.sku_id)) || null)
const manualAccountOptions = computed(() => [
  {
    value: '',
    label: manualFiltersLoading.value
      ? '正在读取账号范围'
      : (manualFilteredAccounts.value.length ? `选择已保存账号 · ${manualFilteredAccounts.value.length} 个` : '当前代理和活动无可用账号'),
    disabled: !manualFilteredAccounts.value.length,
  },
  ...manualFilteredAccounts.value.map(account => ({
    value: account.id,
    label: `${account.username || account.id}${account.buyers?.length ? ` · ${account.buyers.length} 位购票人` : ''}`,
  })),
])
const manualScreenOptions = computed(() => [
  { value: '', label: '选择场次' },
  ...manualScreens.value.map(screen => ({
    value: manualScreenKey(screen),
    label: manualScreenTitle(screen),
  })),
])
const manualSkuOptions = computed(() => [
  { value: '', label: '选择票档' },
  ...manualSkus.value.map(sku => ({
    value: String(sku.sku_id),
    label: `${sku.desc || `票档 ${sku.sku_id}`} · ${manualSkuBrief(manualSelectedScreen.value, sku)}`,
    disabled: !manualTicketSelectable(manualSelectedScreen.value, sku),
  })),
])
const manualLimit = computed(() => Math.max(1, Number(manualSelectedSku.value?.max_per_order || 1) || 1))
const canCreateManual = computed(() => {
  if (!manualForm.value.account_id || !manualForm.value.project_id || !manualSelectedScreen.value || !manualSelectedSku.value) return false
  if (!manualTicketSelectable(manualSelectedScreen.value, manualSelectedSku.value)) return false
  if (!manualForm.value.xianyu_order_id.trim()) return false
  if (Number(manualIdBind.value) === 0) {
    const count = Number(manualForm.value.count || 0)
    return Boolean(manualForm.value.contact_name.trim() && /^\d{11}$/.test(manualForm.value.contact_tel.trim()) && count > 0 && count <= manualLimit.value)
  }
  return manualForm.value.buyer_ids.length > 0 && manualForm.value.buyer_ids.length <= manualLimit.value
})

function manualAccountInSelectedActivity(account) {
  if (!account) return false
  if (manualActivityKey.value === ALL_MANUAL_ACTIVITIES) return true
  return Boolean(manualSelectedActivity.value?.accountIds?.has(String(account.id)))
}

function defaultManualOwnerId() {
  const selectedAccount = manualSelectedAccount.value
  if (manualAccountInSelectedActivity(selectedAccount)) {
    return manualAccountOwnerId(selectedAccount, manualOwnerId.value)
  }
  const currentUserId = String(auth.state.user?.id ?? '')
  const activityAccounts = manualActivityScopedAccounts.value
  const preferred = activityAccounts.find(account => (
    String(account.owner_admin_id ?? '') === currentUserId
  )) || activityAccounts[0] || manualAccounts.value[0]
  return manualAccountOwnerId(preferred, currentUserId || ALL_MANUAL_OWNERS)
}

function initializeManualRequestFilters() {
  manualActivityKey.value = latestManualActivityKey(manualActivities.value)
  const activity = manualSelectedActivity.value
  if (activity?.projectId) manualForm.value.project_id = String(activity.projectId)

  if (manualSelectedAccount.value && !manualAccountInSelectedActivity(manualSelectedAccount.value)) {
    manualForm.value.account_id = ''
  }
  manualOwnerId.value = defaultManualOwnerId()
}

async function prepareManualRequestFilters() {
  manualFiltersLoading.value = true
  await Promise.allSettled([
    loadInstanceOwners(),
    store.refreshAudit({ force: false }),
    store.refreshTicketCatalog({ force: false }),
  ])
  if (createDialogOpen.value) initializeManualRequestFilters()
  manualFiltersLoading.value = false
}

function manualSaleDateValue(item) {
  if (!item) return ''
  return typeof item === 'string' ? item : String(item.date || item.sale_date || '')
}

function manualScreenKey(screen) {
  return [screen?.sale_date || '', screen?.screen_id || ''].join(':')
}

function manualScreenTitle(screen) {
  return [screen?.sale_date, screen?.name || `场次 ${screen?.screen_id}`].filter(Boolean).join(' · ')
}

function manualTicketSelectable(screen, sku) {
  return ticketOptionSelectable(screen, sku)
}

function manualSkuBrief(screen, sku) {
  const status = sku?.sale_status || screen?.sale_status || '状态未知'
  const limit = Math.max(1, Number(sku?.max_per_order || 1) || 1)
  const price = sku?.price ? `${(sku.price / 100).toFixed(0)}元` : ''
  return [
    price,
    status,
    `限购 ${limit}`,
  ].filter(Boolean).join(' · ')
}

function normalizeManualScreens(list) {
  const seen = new Set()
  const out = []
  for (const screen of list || []) {
    const key = manualScreenKey(screen)
    if (seen.has(key)) continue
    seen.add(key)
    out.push(screen)
  }
  return out
}

async function loadManualEvent() {
  manualLoading.value = true
  manualMsg.value = ''
  manualOk.value = false
  manualScreens.value = []
  manualForm.value.screen_id = ''
  manualForm.value.sku_id = ''
  manualForm.value.buyer_ids = []
  try {
    const first = await api.bilibiliEventInfo(manualForm.value.project_id, manualForm.value.account_id)
    if (first.error) throw new Error(first.error)
    manualEventName.value = first.name || ''
    manualIdBind.value = Number(first.id_bind ?? 1)
    const dates = (first.sales_dates || []).map(manualSaleDateValue).filter(Boolean)
    let combined = []
    if (Number(first.project_type || 1) === 2 && dates.length > 1) {
      const results = await Promise.all(dates.map(date => api.bilibiliEventInfo(manualForm.value.project_id, manualForm.value.account_id, date).catch(err => ({ error: err.message || String(err) }))))
      for (const result of results) {
        if (!result.error) combined.push(...(result.screens || []))
      }
    } else {
      combined = first.screens || []
    }
    manualScreens.value = normalizeManualScreens(combined)
    manualMsg.value = manualScreens.value.length ? `已读取 ${manualScreens.value.length} 个场次` : '未读取到可选场次'
    manualOk.value = Boolean(manualScreens.value.length)
  } catch (e) {
    manualMsg.value = e.message || String(e)
    manualOk.value = false
  } finally {
    manualLoading.value = false
  }
}

function toggleManualBuyer(id) {
  const i = manualForm.value.buyer_ids.indexOf(id)
  if (i >= 0) {
    manualForm.value.buyer_ids.splice(i, 1)
  } else if (manualLimit.value === 1) {
    manualForm.value.buyer_ids = [id]
  } else if (manualForm.value.buyer_ids.length < manualLimit.value) {
    manualForm.value.buyer_ids.push(id)
  } else {
    manualMsg.value = `该票档限购 ${manualLimit.value} 张，不能再选择更多购买人`
    manualOk.value = false
  }
}

async function createManualTask() {
  if (!canCreateManual.value) return
  manualCreating.value = true
  manualMsg.value = ''
  manualOk.value = false
  const screen = manualSelectedScreen.value
  const sku = manualSelectedSku.value
  const idBind = Number(manualIdBind.value ?? 1)
  const count = idBind === 0 ? Number(manualForm.value.count || 1) : manualForm.value.buyer_ids.length
  try {
    const r = await api.adminCreatePublicTask({
      account_id: manualForm.value.account_id,
      project_id: Number(manualForm.value.project_id),
      screen_id: Number(screen.screen_id),
      sku_id: Number(sku.sku_id),
      screen_name: screen.name || '',
      sku_desc: sku.desc || '',
      label: [manualEventName.value, screen.sale_date, screen.name, sku.desc].filter(Boolean).join(' '),
      id_bind: idBind,
      buyer_ids: idBind === 0 ? [] : manualForm.value.buyer_ids,
      contact_name: manualForm.value.contact_name.trim(),
      contact_tel: manualForm.value.contact_tel.trim(),
      count,
      prefill_phone: idBind === 0 ? manualForm.value.contact_tel.trim() : '',
      xianyu_order_id: manualForm.value.xianyu_order_id.trim(),
      sale_date: screen.sale_date || sku.sale_date || '',
    })
    manualMsg.value = r.duplicate ? '已存在相同的未结束申请，已定位到现有任务。' : (r.message || '手动申请已创建，等待审核')
    manualOk.value = true
    manualForm.value.xianyu_order_id = ''
    await loadPublicTasks({ silent: true })
    closeUtilityPanel()
  } catch (e) {
    manualMsg.value = e.message || String(e)
  } finally {
    manualCreating.value = false
  }
}

watch(manualOwnerId, () => {
  if (!manualSelectedAccount.value) return
  if (manualFilteredAccounts.value.some(account => account.id === manualSelectedAccount.value.id)) return
  manualForm.value.account_id = ''
})
watch(manualActivityKey, () => {
  const activity = manualSelectedActivity.value
  if (activity?.projectId) manualForm.value.project_id = String(activity.projectId)
  if (manualSelectedAccount.value && !manualAccountInSelectedActivity(manualSelectedAccount.value)) {
    manualForm.value.account_id = ''
  }
  const selectedOwnerAvailable = manualOwnerId.value === ALL_MANUAL_OWNERS
    || manualActivityScopedAccounts.value.some(account => (
      String(account.owner_admin_id ?? '') === String(manualOwnerId.value)
    ))
  if (!selectedOwnerAvailable) manualOwnerId.value = defaultManualOwnerId()
})
watch(() => manualForm.value.account_id, () => {
  const accountId = manualForm.value.account_id
  const account = manualAccounts.value.find(item => item.id === accountId)
  if (account) manualOwnerId.value = manualAccountOwnerId(account, manualOwnerId.value)
  manualScreens.value = []
  manualEventName.value = ''
  manualIdBind.value = null
  manualForm.value.screen_id = ''
  manualForm.value.sku_id = ''
  manualForm.value.buyer_ids = []
  manualMsg.value = ''
  manualOk.value = false
})
watch(() => manualForm.value.project_id, () => {
  manualScreens.value = []
  manualEventName.value = ''
  manualForm.value.screen_id = ''
  manualForm.value.sku_id = ''
})
watch(() => manualForm.value.screen_id, () => {
  manualForm.value.sku_id = ''
  manualForm.value.buyer_ids = []
})
watch(() => manualForm.value.sku_id, () => {
  manualForm.value.buyer_ids = []
  if (Number(manualForm.value.count || 1) > manualLimit.value) manualForm.value.count = manualLimit.value
})

watch(logTailRevision, () => {
  if (logAutoScroll.value) onLogAutoScrollChange()
})

watch(filteredInstances, (rows) => {
  if (props.cppConsole) return
  if (!taskLoaded.value) return
  if (logFor.value && rows.some(row => rowWorkerId(row) === logFor.value)) return
  const first = rows.find(row => row.worker && !row.ended)
  logFor.value = first ? rowWorkerId(first) : ''
}, { immediate: true })

async function toggleCloudInstance(row) {
  const taskId = row.task?.task_id
  if (!taskId || !canPowerCloudInstance(row)) return
  const starting = isCloudInstanceStopped(row)
  if (!starting) {
    const confirmed = await confirmAction(
      `停止实例「${instanceName(row)}」？\n\n`
      + '将使用阿里云节省停机模式，当前抢票进程会停止；系统盘仍会计费，启动时公网 IP 可能变化。',
      { title: '停止云实例', confirmText: '确认停止' },
    )
    if (!confirmed) return
  }
  cloudPowering.value = { ...cloudPowering.value, [taskId]: starting ? 'starting' : 'stopping' }
  try {
    const result = props.cppConsole
      ? await props.cppTaskAction?.(taskId, starting ? 'start_instance' : 'stop_instance')
      : (starting
        ? await api.adminStartPublicTaskInstance(taskId)
        : await api.adminStopPublicTaskInstance(taskId))
    if (result.task) updatePublicTaskSnapshot(taskId, result.task)
    await refreshConsole()
  } catch (e) {
    await showNotice(`${starting ? '启动' : '停止'}实例失败: ${e.message || e}`, { title: '操作失败', tone: 'danger' })
    await loadPublicTasks({ silent: true })
  } finally {
    const next = { ...cloudPowering.value }
    delete next[taskId]
    cloudPowering.value = next
  }
}

function openLogs(row) {
  const workerId = rowWorkerId(row)
  if (!workerId) return
  if (logFor.value === workerId) syncLogs()
  else logFor.value = workerId
}

function rowWorkerId(row) {
  return row.worker?.worker_id || row.task?.worker_id || ''
}

function openDetail(row, trigger) {
  if (!row.worker?.last_result?.detail) return
  detailDrawerReturnFocus = trigger || null
  detailDrawerSide.value = drawerSideFromTrigger(detailDrawerReturnFocus)
  detailFor.value = row.worker.worker_id
  nextTick(() => detailDrawerCloseButton.value?.focus())
}

function closeFailureDetail() {
  const returnFocus = detailDrawerReturnFocus
  detailFor.value = ''
  detailDrawerReturnFocus = null
  nextTick(() => returnFocus?.focus())
}

function normalizedStatus(row) {
  if (row.task?.status) return row.task.status
  if (row.worker?.status === 'busy') return 'busy'
  if (row.worker?.status === 'paused' || row.worker?.paused) return 'paused'
  if (row.worker?.status === 'offline') return 'offline'
  return row.worker?.status || 'submitted'
}

function rowHasStarted(row) {
  if (props.cppConsole || !row.task?.worker_id) return false
  const liveWorker = store.workers[row.task.worker_id]
  const heartbeat = Number(liveWorker?.ts || 0) >= Number(row.worker?.ts || 0)
    ? liveWorker || row.worker
    : row.worker
  return publicTaskHasStarted(row.task, heartbeat, publicTaskRunEvents.value)
}

function rowStatus(row) {
  if (row.task) return rowHasStarted(row) ? '进行中' : taskStatus(row.task)
  return statusTxt(row.worker)
}

function instanceName(row) {
  return row.task?.task_id || row.task?.label || row.worker?.worker_id || '抢票实例'
}

function instanceSubtext(row) {
  if (row.task?.archive_only) return `${taskCardSubtext(row.task)} · 历史归档`
  if (row.task) return taskCardSubtext(row.task)
  if (row.worker?.worker_id) return row.worker.worker_id
  return '实例已关闭'
}

function taskProgram(task) {
  // CPP 控制台的任务只能使用独立的 cppticket；不能继承 B 站的 BHYG 兜底。
  if (props.cppConsole) return 'cppticket'
  return String(task?.program || task?.assign_body?.program || 'bhyg').toLowerCase()
}

function toolName(program) {
  if (program === 'cppticket') return 'cppticket 1.0.9'
  return program === 'biliticket' ? 'Biliticket' : 'BHYG'
}

function programLabel(row) {
  if (row.task?.archive_only && !row.task.program) return '未记录'
  return toolName(row.task ? taskProgram(row.task) : String(row.worker?.program || 'bhyg').toLowerCase())
}

function canManageRow(row) {
  if (row.task?.archive_only) return false
  if (isSuperAdmin.value) return true
  const ownerId = row.task?.owner_admin_id ?? row.worker?.owner_admin_id
  return String(ownerId ?? '') === String(auth.state.user?.id ?? '')
}

function canChooseProgram(row) {
  if (props.cppConsole) return false
  const task = row.task
  if (!canManageRow(row) || !task || task.job_id || task.cloud?.instance_id) return false
  return ['pending_review', 'submitted', 'provision_failed'].includes(task.status || 'pending_review')
}

function programOptions(row) {
  return [
    { value: 'bhyg', label: 'BHYG' },
    {
      value: 'biliticket',
      label: 'Biliticket',
      disabled: Number(row?.task?.id_bind) === 0,
    },
  ]
}

function rowStateClass(row) {
  if (row.ended && normalizedStatus(row) !== 'success') return 'ended'
  const s = normalizedStatus(row)
  if (['pending_review', 'submitted'].includes(s)) return 'pending'
  if (['running', 'queued', 'busy', 'submitted', 'pending_review', 'approved', 'provision_queued', 'provisioning', 'worker_booting', 'dispatching', 'instance_starting'].includes(s)) return 'running'
  if (['stopped', 'stop_requested', 'paused', 'instance_stopping', 'instance_stopped', 'instance_stop_failed'].includes(s)) return 'stopped'
  if (s === 'success') return 'valid'
  return 'ended'
}

function rowTitle(row) {
  if (rowHasStarted(row)) return 'Worker 已启动当前任务。'
  if (row.task?.worker_missing) return 'Worker 暂未连接，任务记录会保留。'
  return row.worker ? statusTitle(row.worker) : ''
}

function rowAccount(row) {
  if (row.task) return row.task.username || (row.task.uid ? `uid=${row.task.uid}` : '—')
  return row.worker?.current?.account || '—'
}

function rowTarget(row) {
  if (row.task) return ticketTargetText(row.task)
  const current = row.worker?.current
  if (!current) return '空闲 · 待命中'
  return ticketTargetText(current)
}

function rowDeadline(row) {
  const value = row.task?.deadline || row.worker?.current?.deadline || row.worker?.current?.sale_start || ''
  if (!value) return '—'
  if (typeof value === 'number') return fmtTs(value)
  const numeric = Number(value)
  if (Number.isFinite(numeric) && numeric > 1000000000) return fmtTs(numeric)
  return String(value)
}

function rowBuyers(row) {
  const task = row.task
  if (task) {
    if (Number(task.id_bind) === 0) {
      const contact = [task.contact_name, task.contact_tel, task.count ? `${task.count} 张` : ''].filter(Boolean).join(' · ')
      return contact || '—'
    }
    const buyers = (task.buyer_snapshot || [])
      .map(b => [b.name, b.personal_id, b.tel].filter(Boolean).join(' · '))
      .filter(Boolean)
    if (buyers.length) return buyers.join('、')
    const contact = [task.contact_name, task.contact_tel, task.count ? `${task.count} 张` : ''].filter(Boolean).join(' · ')
    return contact || '—'
  }
  const current = row.worker?.current || {}
  const buyers = current.buyers || current.buyer_names || []
  if (Array.isArray(buyers) && buyers.length) {
    return buyers.map(b => typeof b === 'string' ? b : [b.name, b.personal_id, b.tel].filter(Boolean).join(' · ')).filter(Boolean).join('、')
  }
  return current.contact_name || current.contact_tel
    ? [current.contact_name, current.contact_tel, current.count ? `${current.count} 张` : ''].filter(Boolean).join(' · ')
    : '—'
}

function rowXianyu(row) {
  return row.task?.xianyu_order_id || row.worker?.current?.xianyu_order_id || '—'
}

function taskStatus(t) {
  const cloud = t.cloud || {}
  if (cloud.release_requested_at && !cloud.released_at) {
    return cloud.release_state === 'failed' ? '释放失败'
      : cloud.release_state === 'queued' ? '等待释放' : '释放中'
  }
  if (cloud.released_at && t.status === 'terminated') return '已释放'
  if (t.status === 'success') return t.order_id ? `成功 ${t.order_id}` : '成功'
  if (t.status === 'failed') return `失败 ${t.reason || ''}`
  if (t.status === 'pending_review' || t.status === 'submitted') return '待审核'
  if (t.status === 'approved') return '已审核'
  if (t.status === 'provision_queued') return '等待创建云服务器'
  if (t.status === 'provisioning') return '创建云服务器'
  if (t.status === 'worker_booting') return '等待云 worker'
  if (t.status === 'dispatching') return '派发中'
  if (t.status === 'provision_failed') return '创建失败'
  if (t.status === 'dispatch_failed') return '派发失败'
  if (t.status === 'instance_stopping') return '停止实例中'
  if (t.status === 'instance_stopped') return '已停止（节省停机）'
  if (t.status === 'instance_stop_failed') return '停止实例失败'
  if (t.status === 'instance_starting') return '启动实例中'
  if (t.status === 'rejected') return '已拒绝'
  if (t.status === 'running') return '进行中'
  if (t.status === 'queued') return '排队中'
  if (t.status === 'stop_requested') return '暂停中'
  if (t.status === 'terminated') return '已终止'
  if (t.status === 'stopped' || t.status === 'cancelled') return '已停止'
  return '已提交'
}

function isCloudInstanceStopped(row) {
  return row.task?.status === 'instance_stopped'
    || String(row.task?.cloud?.instance_state || '').toLowerCase() === 'stopped'
}

function isCloudPowerTransitioning(row) {
  return ['instance_stopping', 'instance_starting'].includes(row.task?.status)
}

function canPowerCloudInstance(row) {
  const task = row.task
  const cloud = task?.cloud || {}
  return Boolean(canManageRow(row) && task && !isDone(task) && cloud.instance_id && !cloud.released_at && !cloud.release_requested_at)
}

function cloudPowerButtonLabel(row) {
  const pending = cloudPowering.value[row.task?.task_id]
  if (pending === 'stopping' || row.task?.status === 'instance_stopping') return '停止中…'
  if (pending === 'starting' || row.task?.status === 'instance_starting') return '启动中…'
  return isCloudInstanceStopped(row) ? '启动实例' : '停止实例'
}

function cloudPowerButtonTitle(row) {
  if (isCloudInstanceStopped(row)) return '启动已停止的阿里云 ECS 实例'
  return '使用阿里云节省停机模式停止 ECS 实例'
}

function canApprove(row) {
  const status = normalizedStatus(row)
  return Boolean(canManageRow(row) && row.task && !row.task.job_id && ['pending_review', 'submitted', 'provision_failed'].includes(status))
}

function canReject(row) {
  const status = normalizedStatus(row)
  return Boolean(canManageRow(row) && row.task && !row.task.job_id && ['pending_review', 'submitted', 'provision_failed', 'dispatch_failed'].includes(status))
}

function canDispatch(row) {
  const status = normalizedStatus(row)
  return Boolean(canManageRow(row) && row.task && !isDone(row.task) && ['dispatch_failed', 'provision_failed', 'running', 'queued', 'stopped', 'stop_requested', 'instance_stop_failed'].includes(status))
}

function canReleaseCloud(row) {
  const cloud = row.task?.cloud || {}
  return Boolean(canManageRow(row) && row.task && cloud.instance_id && !cloud.released_at
    && (!cloud.release_requested_at || cloud.release_state === 'failed'))
}

function canDeleteTaskRecord(row) {
  const task = row.task
  const cloud = task?.cloud || {}
  const failedCppProvision = props.cppConsole && normalizedStatus(row) === 'provision_failed'
  return Boolean(
    canManageRow(row)
    && task
    && (isDone(task) || failedCppProvision)
    && (!cloud.instance_id || cloud.released_at)
  )
}

function deleteTaskButtonLabel(row) {
  if (deletingTasks.value[row.task?.task_id]) return '正在删除…'
  return props.cppConsole && normalizedStatus(row) === 'provision_failed' ? '删除' : '删除记录'
}

function isDone(t) { return ['success', 'failed', 'cancelled', 'terminated', 'rejected'].includes(t.status) }

function statusTxt(w) {
  if (w.status === 'busy') return '运行中'
  if (w.status === 'paused') return '已暂停'
  if (w.status === 'offline') return '离线'
  // idle：有 last_result → 显示成功/失败，否则空闲
  const r = w.last_result
  if (!r) return '空闲'
  if (r.success) return `成功 ${r.order_id || ''}`
  return `失败 ${r.reason || ''}`
}
function statusTitle(w) {
  const r = w.last_result
  if (!r) return ''
  return r.detail ? '点击查看详情' : (r.reason || '')
}
function fmtTs(ts) { if (!ts) return '—'; return new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false, timeZone: 'Asia/Shanghai' }) }
watch(() => store.publicTasks, tasks => hydratePublicTasks(tasks))
watch(() => props.cppSnapshot?.tasks, tasks => {
  if (props.cppConsole) hydratePublicTasks(tasks)
}, { deep: true })
watch(() => store.adminUsers, users => {
  instanceOwners.value = Array.isArray(users) ? [...users] : []
})
watch(() => store.bhygSettings, settings => {
  if (!settings) return
  bhygForm.value = {
    order_interval_ms: Math.round(Number(settings.order_interval ?? 0.3) * 1000),
    after_sale_begin_delay_ms: Math.round(Number(settings.after_sale_begin_delay ?? 0) * 1000),
    debug: Boolean(settings.debug ?? true),
  }
})
watch(() => store.pushSettings, settings => {
  if (settings) applyPushConfig(settings.push_config || { push_actions: [] })
})
watch(() => store.navigationSettingsLoaded, loaded => {
  if (loaded) bhygLoaded.value = true
})

onMounted(() => {
  document.addEventListener('keydown', onConsoleKeydown)
  document.addEventListener('pointerdown', onConsolePointerdown, true)
  loadPublicTasks({ silent: props.cppConsole ? Boolean(props.cppSnapshot?.loaded) : false })
  loadInstanceOwners()
  loadArchivedSuccesses()
})
onActivated(() => {
  consoleArchiveActive = true
  loadArchivedSuccesses()
  taskRefreshCoordinator.start()
  if (!campaignClockTimer) campaignClockTimer = setInterval(() => { campaignClock.value = Date.now() }, 1000)
})
onDeactivated(() => {
  consoleArchiveActive = false
  taskRefreshCoordinator.stop()
  if (campaignClockTimer) { clearInterval(campaignClockTimer); campaignClockTimer = null }
})
onUnmounted(() => {
  archivedSuccessRequest++
  document.removeEventListener('keydown', onConsoleKeydown)
  document.removeEventListener('pointerdown', onConsolePointerdown, true)
  taskRefreshCoordinator.stop()
  if (campaignClockTimer) clearInterval(campaignClockTimer)
})
</script>

<style scoped>
.console-shell {
  display: grid;
  grid-template-columns: 132px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
.console-index {
  position: sticky;
  top: 74px;
  padding: 10px;
  border: 1px solid rgba(255,255,255,.7);
  border-radius: var(--panel-r);
  background: var(--card);
  box-shadow: var(--shadow);
  backdrop-filter: blur(16px);
}
.console-index-title {
  margin: 0 0 8px;
  color: var(--muted);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: .06em;
  text-transform: uppercase;
}
.console-index nav {
  display: grid;
  gap: 4px;
}
.console-index a {
  min-height: 38px;
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 8px;
  border-radius: 12px;
  color: var(--muted);
  text-decoration: none;
  font-size: 13px;
  font-weight: 720;
}
.console-index a:hover {
  color: var(--ink);
  background: rgba(238,245,255,.68);
}
.console-index a.active,
.console-index a.router-link-active {
  color: var(--blue);
  background: var(--soft-blue);
}
.side-icon {
  width: 16px;
  height: 16px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}
.console-main {
  min-width: 0;
}
.module-spacer {
  height: 17px;
}
.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 360px;
  gap: 14px;
  margin-bottom: 14px;
  align-items: start;
}
.overview-card {
  align-self: start;
  background:
    linear-gradient(135deg, rgba(255,255,255,.88), rgba(235,246,255,.72)),
    radial-gradient(circle at 80% 10%, rgba(112,87,232,.16), transparent 36%);
}
.large-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.large-metrics div {
  min-height: 86px;
  display: grid;
  align-content: center;
  gap: 8px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: rgba(255,255,255,.62);
}
.large-metrics strong {
  font-size: 34px;
  line-height: 1;
  color: var(--ink);
}
.large-metrics span,
.panel-head p {
  color: var(--muted);
}
.summary-card {
  min-height: 168px;
}
.note-list {
  margin: 0;
  padding-left: 18px;
  color: var(--muted);
  font-size: 13px;
}
.note-list li + li {
  margin-top: 7px;
}
.feature-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  align-items: start;
}
.feature-slot {
  min-height: 1px;
}
.feature-row.push-only .push-card {
  grid-column: span 2;
}
.original-module {
  min-height: 410px;
  padding: 20px;
}
.original-module > .eyebrow {
  color: var(--muted);
  font-size: 13px;
  letter-spacing: .1em;
}
.original-module > h2 {
  margin-bottom: 0;
  font-size: 26px;
  line-height: 1.15;
}
.settings-card .field {
  position: relative;
  display: grid;
  gap: 7px;
  margin-bottom: 12px;
}
.settings-card .field span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.settings-card .field input,
.push-fields input {
  width: 100%;
  min-height: 42px;
  padding: 10px 48px 10px 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: rgba(255,255,255,.74);
}
.push-fields input {
  padding-right: 12px;
}
.push-fields .ui-select { width: 100%; min-height: 42px; border-radius: 12px; background: rgba(255,255,255,.74); }
.check-field {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  margin-bottom: 12px;
  color: var(--muted);
  font-size: 13px;
  font-weight: 760;
}
.check-field input {
  width: 16px;
  height: 16px;
}
.settings-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.settings-actions.single {
  grid-template-columns: 1fr;
}
.push-card {
  display: grid;
  gap: 12px;
}
.push-methods {
  display: grid;
  gap: 10px;
}
.push-method {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: 44px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 14px;
  color: var(--muted);
  background: rgba(255,255,255,.62);
  font-size: 15px;
  font-weight: 760;
}
.push-method input {
  width: 20px;
  height: 20px;
}
.push-fields {
  display: grid;
  gap: 8px;
  margin-top: -4px;
  padding: 0 0 2px;
}
.push-fields.mini-grid {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.compact-check {
  margin: 0;
}
.stable-empty {
  min-height: 72px;
  display: grid;
  place-items: center;
}
.batch-progress {
  display: grid;
  gap: 8px;
  margin-bottom: 14px;
  padding: 12px 14px;
  border: 1px solid rgba(36,87,214,.2);
  border-radius: 16px;
  background: var(--soft-blue);
}
.batch-progress div {
  display: flex;
  justify-content: space-between;
  gap: 12px;
}
.batch-progress span,
.batch-progress small { color: var(--muted); }
.batch-progress progress {
  width: 100%;
  height: 8px;
  accent-color: var(--blue);
}
.settings-card .field small {
  position: absolute;
  right: 12px;
  bottom: 11px;
  color: var(--subtle);
}
.manual-card {
  display: grid;
  gap: 12px;
}
.manual-scope-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.manual-card .field,
.manual-buyers {
  display: grid;
  gap: 7px;
  margin: 0;
}
.manual-card .field > span,
.manual-buyers > span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.manual-card input {
  width: 100%;
  min-height: 42px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: rgba(255,255,255,.74);
}
.manual-card .ui-select { width: 100%; min-height: 42px; border-radius: 12px; background: rgba(255,255,255,.74); }
.inline-field {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 72px;
  gap: 8px;
}
.manual-event {
  display: grid;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid rgba(36,87,214,.18);
  border-radius: 14px;
  background: rgba(237,245,255,.68);
}
.manual-event b {
  color: var(--ink);
  font-size: 13px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.manual-event span {
  color: var(--blue);
  font-size: 12px;
  font-weight: 760;
}
.manual-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 76px;
  gap: 8px;
}
.buyer-chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  min-height: 34px;
}
.buyer-chip {
  min-height: 32px;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--muted);
  background: rgba(255,255,255,.72);
  font-weight: var(--font-semibold);
}
.buyer-chip.active {
  border-color: rgba(36,87,214,.35);
  color: white;
  background: var(--blue);
}
.buyer-chip-list em {
  color: var(--subtle);
  font-size: 12px;
  font-style: normal;
  line-height: 1.5;
}
.full {
  width: 100%;
}
.segmented {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 5px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--soft-blue);
}
.segmented button {
  min-width: 72px;
  min-height: 32px;
  padding: 6px 10px;
  border: 0;
  border-radius: 10px;
  color: var(--muted);
  background: transparent;
}
.segmented .active {
  color: white;
  background: var(--blue);
}
.instance-tools {
  display: grid;
  align-content: start;
  justify-items: start;
  justify-self: end;
  gap: 14px;
}
.instance-control-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  justify-content: space-between;
  gap: 24px;
  align-items: start;
  margin-bottom: 16px;
}
.instance-control-main { min-width: 0; }
.instance-panel-title { margin-bottom: 14px; }
.instance-filter-bar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px 12px;
  align-items: center;
  width: 100%;
  margin: 0;
}
.instance-search-only {
  grid-template-columns: minmax(240px, 320px);
  width: min(100%, 320px);
}
.instance-filter-title {
  grid-column: 1 / -1;
  color: var(--muted);
  font-size: 12px;
  font-weight: var(--font-medium);
}
.instance-filter-bar .ui-select {
  width: 100%;
  min-height: 44px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: var(--solid-card);
  font: inherit;
  font-size: 13px;
  font-weight: var(--font-medium);
}
.instance-request-search {
  position: relative;
  display: flex;
  align-items: center;
  width: 100%;
}
.instance-request-search .sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}
.instance-request-search svg {
  position: absolute;
  left: 12px;
  width: 18px;
  height: 18px;
  fill: none;
  stroke: var(--muted);
  stroke-width: 1.8;
  stroke-linecap: round;
  pointer-events: none;
}
.instance-request-search input {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  padding: 9px 8px 9px 38px;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--ink);
  background: var(--solid-card);
  font: inherit;
  font-size: 13px;
}
.instance-request-search input::placeholder { color: var(--subtle); }
.instance-request-search input:focus-visible {
  outline: 3px solid rgba(36,87,214,.2);
  outline-offset: 2px;
  border-color: rgba(36,87,214,.52);
}
.instance-filter-bar .ui-select:focus-within {
  outline: 3px solid rgba(36,87,214,.2);
  outline-offset: 2px;
  border-color: rgba(36,87,214,.52);
}
.instance-filter-summary {
  grid-column: 1 / -1;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}
.batch-action-stack {
  display: grid;
  gap: 8px;
  min-width: 132px;
}
.filter-tabs button {
  min-width: 86px;
}
.approve-all-btn {
  min-height: 44px;
  padding: 10px 18px;
  border-radius: 12px;
  white-space: nowrap;
}
.instance-workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 430px;
  gap: 16px;
  align-items: start;
}
.instances-panel {
  min-width: 0;
  padding: 12px;
  container-type: inline-size;
}
.instance-card-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  align-items: stretch;
  gap: 10px;
}
.instance-card {
  min-width: 0;
  width: 100%;
  min-height: 340px;
  height: auto;
  display: grid;
  grid-template-rows: 55px minmax(0, 1fr) auto;
  gap: 7px;
  padding: 12px 4px 12px 12px;
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: rgba(255,255,255,.64);
  box-shadow: 0 10px 28px rgba(32,54,86,.06);
  transition: var(--transition);
}
.instance-card:hover {
  transform: translateY(-1px);
  border-color: rgba(36,87,214,.32);
  box-shadow: 0 16px 36px rgba(32,54,86,.1);
}
.sibling-success-notice {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  padding: 4px 7px;
  border: 1px solid rgba(13,148,136,.2);
  border-radius: 7px;
  background: rgba(13,148,136,.07);
  color: #0f766e;
}
.sibling-success-notice svg { flex: 0 0 12px; width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 2; }
.sibling-success-notice div { display: flex; align-items: center; gap: 5px; min-width: 0; }
.sibling-success-notice strong { flex-shrink: 0; font-size: 11px; font-weight: 500; line-height: 1.4; white-space: nowrap; }
.sibling-success-notice span { min-width: 0; font-size: 11px; line-height: 1.4; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sibling-success-notice span::before { content: '· '; }
.instance-card.active {
  border-color: rgba(36,87,214,.48);
  background:
    linear-gradient(135deg, rgba(255,255,255,.82), rgba(238,245,255,.78)),
    rgba(255,255,255,.64);
  box-shadow: 0 18px 42px rgba(36,87,214,.14);
}
.instance-card.ended {
  opacity: .66;
}
.instance-card-head {
  min-width: 0;
  height: 55px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
  overflow: hidden;
}
.instance-card-identity {
  min-width: 0;
  overflow: hidden;
}
.instance-card-head b,
.instance-card-head small {
  display: block;
}
.instance-card-head b {
  max-width: 100%;
  margin-bottom: 2px;
  display: -webkit-box;
  overflow: hidden;
  color: var(--ink);
  font-size: 14px;
  line-height: 1.35;
  overflow-wrap: anywhere;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.instance-card-head small {
  overflow: hidden;
  color: var(--subtle);
  font-size: 11px;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.state {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  max-width: 170px;
  padding: 4px 10px;
  border: 0;
  border-radius: 999px;
  color: #596579;
  background: rgba(107,114,128,.14);
  font-size: 12px;
  font-weight: 760;
  line-height: 1.35;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.state.running {
  color: var(--blue);
  background: rgba(36,87,214,.11);
}
.state.pending {
  color: #a66b00;
  background: #fff7df;
}
.state.stopped {
  color: var(--violet);
  background: rgba(112,87,232,.12);
}
.state.valid {
  color: var(--teal);
  background: rgba(15,159,154,.11);
}
.state.ended {
  color: #596579;
  background: rgba(107,114,128,.14);
}
.instance-meta {
  min-height: 0;
  display: grid;
  align-content: start;
  gap: 6px;
  margin: 0;
  overflow: visible;
}
.instance-meta div {
  display: grid;
  grid-template-columns: 68px minmax(0, 1fr);
  gap: 8px;
  align-items: start;
}
.instance-meta dt {
  color: var(--muted);
  font-size: 11px;
  font-weight: 760;
}
.instance-meta dd {
  margin: 0;
  color: var(--ink);
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.instance-meta dd small {
  display: block;
  margin-top: 3px;
  color: var(--muted);
  font-size: 11px;
}
.instance-meta-single dd {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.instance-meta-multiline dd {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.instance-meta-buyers dd {
  display: block;
  overflow: visible;
  white-space: normal;
  -webkit-line-clamp: unset;
}
@media (min-width: 561px) {
  .instance-card-head .state {
    margin-right: 8px;
  }
  .instance-meta-target dd {
    padding-right: 8px;
  }
  .card-actions {
    padding-right: 8px;
  }
}
.program-select {
  width: 148px;
  max-width: 100%;
  min-height: 36px;
  border: 1px solid var(--border);
  border-radius: 9px;
  background: var(--solid-card);
  color: var(--ink);
  font-size: 11px;
  line-height: 1.35;
  cursor: pointer;
  transition: border-color .18s ease, background-color .18s ease, box-shadow .18s ease;
}
.program-select:hover {
  border-color: rgba(36,87,214,.32);
  background: #fff;
}
.program-select:focus-within {
  outline: none;
  border-color: rgba(36,87,214,.56);
  box-shadow: 0 0 0 3px rgba(36,87,214,.11);
}
.program-badge {
  display: inline-flex;
  align-items: center;
  min-height: 28px;
  padding: 4px 9px;
  border: 1px solid rgba(36,87,214,.16);
  border-radius: 999px;
  color: var(--blue);
  background: var(--soft-blue);
  font-size: 12px;
  font-weight: 760;
}
.card-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  flex-wrap: wrap;
}
.card-actions .btn {
  min-width: 58px;
  min-height: 34px;
  padding: 6px 9px;
  font-size: 12px;
}
.live-log-panel {
  position: sticky;
  top: 74px;
  min-width: 0;
}
.live-log-output,
.det-log {
  margin: 0;
  overflow: auto;
  border: 1px solid rgba(255,255,255,.08);
  border-radius: 16px;
  background:
    linear-gradient(180deg, rgba(23,32,51,.96), rgba(15,23,42,.98)),
    #172033;
  color: #c9d7ff;
}
.det-log {
  padding: 14px;
  font: 13px/1.6 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  white-space: pre-wrap;
  word-break: break-word;
}
/* 英文与数字使用等宽字体，中文回退到站点统一字体。 */
.live-log-output {
  padding: 12px 10px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", var(--font-ui);
  font-size: 11px;
  line-height: 1.55;
  min-height: 520px;
  max-height: calc(100vh - 250px);
  overflow-anchor: none;
}
.live-log-text {
  display: block;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.terminal-qr {
  width: 100%;
  max-width: 316px;
  height: auto;
  display: block;
  margin: 8px auto;
  border-radius: 4px;
  background: #fff;
  shape-rendering: crispEdges;
}
.log-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 12px;
}
.log-toolbar label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  font-size: 13px;
}
.log-toolbar input {
  width: 15px;
  height: 15px;
}
.form-msg {
  margin: 0 0 12px;
  font-size: 13px;
}
.form-msg.err {
  color: var(--danger);
}
.tool-msg {
  margin: 8px 0 10px;
  color: var(--muted);
  font-size: 13px;
}
.ok {
  color: var(--teal);
}
.warn {
  color: var(--violet);
}
.stale {
  color: var(--danger);
}
.det-body {
  font-size: 14px;
}
.det-line {
  display: flex;
  gap: 10px;
  padding: 4px 0;
}
.det-lbl {
  min-width: 48px;
  color: var(--muted);
}
.det-log {
  min-height: 180px;
  max-height: 360px;
  font-size: 12px;
}
.det-log-label { display: block; margin: 14px 0 6px; font-size: 12px; font-weight: 700; }
.console-detail-drawer { position: fixed; top: 76px; right: 12px; bottom: 12px; z-index: 72; width: min(560px,calc(100vw - 24px)); min-height: 0; display: grid; grid-template-rows: auto minmax(0,1fr) auto; overflow: hidden; border: 1px solid rgba(191,205,231,.86); border-radius: 20px; background: rgba(255,255,255,.98); box-shadow: 0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.console-detail-drawer.side-left { right: auto; left: 12px; }
.console-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding: 19px 20px 16px; border-bottom: 1px solid var(--line-soft); background: linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.console-detail-head h2 { margin: 2px 0 0; color: var(--ink); font-size: 20px; line-height: 1.3; overflow-wrap: anywhere; }
.console-detail-head > div > span { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; }
.console-detail-body { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 20px 22px; scrollbar-gutter: stable; }
.console-detail-actions { display: flex; justify-content: flex-end; gap: 8px; padding: 14px 20px; border-top: 1px solid var(--line-soft); background: rgba(255,255,255,.98); }
.console-detail-enter-active,.console-detail-leave-active { transition: transform .22s ease,opacity .18s ease; }
.console-detail-enter-from,.console-detail-leave-to { transform: translateX(28px); opacity: 0; }
.console-detail-drawer.side-left.console-detail-enter-from,.console-detail-drawer.side-left.console-detail-leave-to { transform: translateX(-28px); }
.actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 12px;
}
@media (max-width: 1180px) {
  .console-shell,
  .overview-grid,
  .instance-workspace {
    grid-template-columns: 1fr;
  }
  .console-index {
    position: static;
  }
  .console-index nav {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }
  .console-index a {
    flex: 1 1 150px;
  }
  .live-log-panel {
    position: static;
  }
  .live-log-output {
    max-height: 520px;
  }
}
@media (max-width: 1520px) {
  .feature-row,
  .instance-card-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@container (max-width: 760px) {
  .instance-control-layout { grid-template-columns: 1fr; }
  .instance-tools {
    justify-self: start;
  }
}
@media (max-width: 820px) {
  .feature-row,
  .instance-card-grid,
  .large-metrics {
    grid-template-columns: 1fr;
  }
  .feature-row.push-only .push-card {
    grid-column: span 1;
  }
  .panel-head {
    flex-direction: column;
  }
  .instance-tools,
  .segmented {
    width: 100%;
  }
  .instance-control-layout { grid-template-columns: 1fr; }
  .instance-tools {
    justify-self: stretch;
  }
  .instance-filter-bar,
  .instance-filter-bar .ui-select,
  .instance-request-search {
    width: 100%;
  }
  .instance-filter-bar { grid-template-columns: 1fr; }
  .instance-request-search input { font-size: 16px; }
  .segmented button {
    flex: 1 1 80px;
  }
  .batch-action-stack,
  .approve-all-btn {
    width: 100%;
  }
  .push-fields.mini-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 560px) {
  .instance-card-head,
  .card-actions,
  .log-toolbar {
    align-items: stretch;
    flex-direction: column;
  }
  .state,
  .card-actions .btn,
  .log-toolbar .btn {
    width: 100%;
    max-width: none;
  }
  .instance-meta div {
    grid-template-columns: 1fr;
    gap: 3px;
  }
  .inline-field,
  .manual-grid {
    grid-template-columns: 1fr;
  }
}

/* 已确认的控制台单页工作台布局。旧分区样式保留给历史选择器和测试，以下规则负责正式呈现。 */
.console-shell {
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
}
.console-index { display: none; }
.console-main { width: 100%; }
.campaign-kicker i,
.campaign-countdown span i {
  width: 7px;
  height: 7px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: var(--teal);
  box-shadow: 0 0 0 4px rgba(15,159,154,.09);
}
.console-bulk-btn svg,
.request-control-title svg,
.task-view-card svg,
.console-utility-drawer svg {
  width: 18px;
  height: 18px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.9;
  stroke-linecap: round;
  stroke-linejoin: round;
}
@keyframes console-refresh-spin { to { transform:rotate(360deg); } }
.instance-workspace {
  grid-template-columns: minmax(0, 1fr) 378px;
  gap: 14px;
}
.console-dashboard-top {
  grid-column: 1 / -1;
  display: grid;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 14px;
  align-items: start;
}
.task-view-card {
  width: 220px;
  position: relative;
  top: auto;
  z-index: auto;
  align-self: start;
  margin: 0;
  padding: 12px;
  border-radius: 18px;
}
.task-view-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 6px 11px;
}
.task-view-head h2 { font-size: 14px; }
.task-view-head > span {
  min-width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  padding: 0 6px;
  border-radius: 8px;
  color: var(--blue);
  background: var(--soft-blue);
  font-size: 12px;
  font-weight: 800;
}
.task-view-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
}
.task-view-grid button {
  min-height: 82px;
  display: flex;
  position: relative;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  gap: 8px;
  padding: 10px;
  border: 1px solid var(--line-soft);
  border-radius: 12px;
  color: var(--ink);
  background: rgba(248,250,253,.68);
  text-align: left;
}
.task-view-grid button:hover { border-color: rgba(36,87,214,.22); }
.task-view-grid button.active {
  border-color: #c3d5ff;
  background: linear-gradient(145deg,#eaf3ff,#f3f0ff);
  box-shadow: 0 8px 20px rgba(36,87,214,.09);
}
.task-view-icon {
  width: 31px;
  height: 31px;
  display: grid;
  place-items: center;
  border-radius: 10px;
  color: var(--blue);
  background: #fff;
}
.task-view-grid button.active .task-view-icon {
  color: #fff;
  background: linear-gradient(135deg,var(--blue),var(--violet));
}
.task-view-grid strong { font-size: 11px; }
.task-view-grid b {
  position: absolute;
  top: 12px;
  right: 11px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.campaign-control-grid {
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 420px;
  gap: 12px;
}
.campaign-spotlight,
.request-control-card {
  min-height: 239px;
  margin: 0;
  border-radius: 18px;
}
.campaign-spotlight {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 170px;
  position: relative;
  padding: 0;
  border: 1px solid rgba(196,211,240,.82);
  background: linear-gradient(128deg,rgba(255,255,255,.98),rgba(236,244,255,.96) 62%,rgba(242,239,255,.95));
  overflow: hidden;
}
.campaign-spotlight::after {
  content: "";
  position: absolute;
  top: -165px;
  right: 12%;
  width: 330px;
  height: 330px;
  border: 1px solid rgba(36,87,214,.08);
  border-radius: 50%;
  box-shadow: 0 0 0 38px rgba(36,87,214,.025),0 0 0 76px rgba(112,87,232,.018);
  pointer-events: none;
}
.campaign-copy {
  min-width: 0;
  align-self: center;
  position: relative;
  z-index: 1;
  padding: 20px 18px 64px;
}
.campaign-kicker {
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--blue);
  font-size: 9px;
  font-weight: 850;
  letter-spacing: .13em;
}
.campaign-copy h2 {
  margin: 9px 0 6px;
  overflow: hidden;
  color: var(--ink);
  font-size: clamp(20px,2vw,28px);
  line-height: 1.2;
  letter-spacing: -.035em;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.campaign-copy p {
  display: flex;
  align-items: center;
  gap: 9px;
  color: #607087;
  font-size: 11px;
}
.campaign-copy p span + span {
  padding-left: 9px;
  border-left: 1px solid rgba(96,112,135,.2);
}
.campaign-countdown {
  display: grid;
  align-content: center;
  justify-items: end;
  position: relative;
  z-index: 1;
  padding: 20px 16px 64px;
  border-left: 1px solid rgba(36,87,214,.12);
  text-align: right;
}
.campaign-countdown small { color: var(--muted); font-size: 10px; font-weight: 700; }
.campaign-countdown strong {
  margin: 4px 0;
  color: var(--blue);
  font-size: 25px;
  font-variant-numeric: tabular-nums;
  letter-spacing: -.025em;
}
.campaign-countdown span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--teal);
  font-size: 10px;
  font-weight: 760;
  white-space: nowrap;
}
.campaign-countdown span i { width: 6px; height: 6px; box-shadow: none; }
.campaign-overview-metrics {
  height: 49px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 3;
  border-top: 1px solid rgba(36,87,214,.1);
  background: rgba(255,255,255,.52);
  backdrop-filter: blur(10px);
}
.campaign-overview-metrics span {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  color: var(--muted);
}
.campaign-overview-metrics span + span {
  border-left: 1px solid rgba(36,87,214,.1);
}
.campaign-overview-metrics b { color: var(--ink); font-size: 13px; font-variant-numeric: tabular-nums; }
.campaign-overview-metrics small { font-size: 9px; }
.request-control-card {
  padding: 0;
  overflow: hidden;
}
.request-control-primary {
  min-height: 239px;
  display: grid;
  align-content: center;
  gap: 8px;
  padding: 14px;
}
.request-control-title {
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr);
  align-items: center;
  gap: 10px;
}
.request-control-title > span {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  border: 1px solid rgba(36,87,214,.12);
  border-radius: 11px;
  color: var(--blue);
  background: linear-gradient(145deg,var(--soft-blue),var(--soft-violet));
}
.request-control-title > div > div { display: flex; align-items: center; gap: 8px; }
.request-control-title h2 { font-size: 16px; }
.request-control-title b {
  min-width: 22px;
  height: 22px;
  display: grid;
  place-items: center;
  padding: 0 6px;
  border-radius: 999px;
  color: var(--blue);
  background: var(--soft-blue);
  font-size: 11px;
}
.request-control-title small { color: var(--muted); font-size: 11px; }
.campaign-scope-control {
  min-width: 0;
  min-height: 40px;
  display: grid;
  grid-template-columns: 27px 58px minmax(0, 1fr);
  align-items: center;
  gap: 7px;
  padding: 4px 7px;
  border: 1px solid rgba(36,87,214,.14);
  border-radius: 10px;
  background: linear-gradient(135deg,rgba(238,245,255,.82),rgba(247,245,255,.72));
}
.campaign-scope-icon {
  width: 27px;
  height: 27px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  color: var(--blue);
  background: #fff;
}
.campaign-scope-icon svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.8; }
.campaign-scope-label {
  color: var(--muted);
  font-size: 11px;
  font-weight: var(--font-medium);
  white-space: nowrap;
}
.campaign-scope-control .ui-select {
  min-width: 0;
  width: 100%;
  min-height: 34px;
  height: auto;
  border: 1px solid rgba(196,211,240,.8);
  border-radius: 8px;
  color: var(--ink);
  background-color: rgba(255,255,255,.9);
  font-size: 12px;
  font-weight: var(--font-medium);
}
.campaign-scope-control:focus-within {
  border-color: rgba(36,87,214,.42);
  box-shadow: 0 0 0 3px rgba(36,87,214,.08);
}
.redesigned-control-layout {
  grid-template-columns: minmax(0, 1fr);
  gap: 8px;
  margin: 0;
}
.redesigned-control-layout .instance-tools {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  justify-self: stretch;
  gap: 16px;
}
.console-bulk-btn {
  min-height: 40px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 0 8px;
  border: 1px solid rgba(36,87,214,.18);
  border-radius: 10px;
  color: var(--blue);
  background: var(--soft-blue);
  font-family: inherit;
  font-size: 13px;
  font-weight: var(--font-medium);
  line-height: 1.4;
  white-space: nowrap;
}
.console-bulk-btn.release {
  border-color: rgba(169,70,117,.17);
  color: var(--danger);
  background: rgba(169,70,117,.07);
}
.request-control-card .instance-filter-title,
.console-filter-summary { display: none; }
.request-control-card .instance-filter-bar {
  grid-template-columns: minmax(0, 1fr) 144px;
  gap: 8px;
}
.request-control-card .instance-search-only { width: 100%; }
.request-control-card .instance-search-only .instance-request-search { grid-column: 1 / -1; }
.request-control-card .instance-request-search input,
.request-control-card .instance-filter-bar .ui-select { min-height: 40px; font-size: 12px; }
.instance-card-grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}
.console-utility-drawer {
  position: fixed;
  top: 76px;
  right: 12px;
  bottom: 12px;
  z-index: 70;
  width: min(480px, calc(100vw - 24px));
  min-height: 0;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  overflow: hidden;
  border: 1px solid rgba(191,205,231,.86);
  border-radius: 20px;
  background: rgba(255,255,255,.98);
  box-shadow: 0 24px 64px rgba(17,26,43,.22), 0 4px 18px rgba(36,87,214,.08);
}
.console-utility-drawer.side-left { right: auto; left: 12px; }
.console-utility-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 19px 20px 16px;
  border-bottom: 1px solid var(--line-soft);
  background: linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94));
}
.console-utility-head h2 { font-size: 20px; }
.console-utility-head span {
  display: block;
  margin-top: 3px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.5;
}
.drawer-close {
  width: 44px;
  height: 44px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 12px;
  color: var(--muted);
  background: #fff;
  cursor: pointer;
  transition: color .18s ease,border-color .18s ease,background .18s ease;
}
.drawer-close:hover:not(:disabled) { border-color: rgba(36,87,214,.3); color: var(--blue); background: var(--soft-blue); }
.drawer-close:focus-visible {
  outline: 3px solid rgba(36,87,214,.22);
  outline-offset: 2px;
}
.drawer-close:disabled { opacity: .45; cursor: wait; }
.drawer-close svg { width: 19px; height: 19px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.console-utility-content {
  min-height: 0;
  display: grid;
  grid-template-rows: minmax(0, 1fr) auto;
}
.console-utility-scroll {
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 18px 20px 22px;
  scrollbar-gutter: stable;
}
.console-form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.console-utility-actions {
  display: flex;
  justify-content: flex-end;
  gap: 9px;
  padding: 14px 20px;
  border-top: 1px solid var(--line-soft);
  background: rgba(255,255,255,.98);
}
.console-utility-scroll.manual-card { align-content: start; }
.console-utility-scroll.push-card { gap: 10px; }
.console-utility-enter-active,
.console-utility-leave-active { transition: transform .22s ease, opacity .18s ease; }
.console-utility-enter-from,
.console-utility-leave-to { transform: translateX(28px); opacity: 0; }
.console-utility-drawer.side-left.console-utility-enter-from,
.console-utility-drawer.side-left.console-utility-leave-to { transform: translateX(-28px); }

@media (max-width: 1280px) {
  .instance-workspace { grid-template-columns: 1fr; }
  .live-log-panel { position: static; }
}
@media (max-width: 720px) {
  .console-detail-drawer,.console-detail-drawer.side-left { top: auto; right: 0; left: 0; bottom: 0; width: 100%; max-height: min(78dvh,620px); border-radius: 20px 20px 0 0; }
  .console-detail-head,.console-detail-body,.console-detail-actions { padding-inline: 16px; }
  .console-detail-enter-from,.console-detail-leave-to,.console-detail-drawer.side-left.console-detail-enter-from,.console-detail-drawer.side-left.console-detail-leave-to { transform: translateY(28px); opacity: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .drawer-close,.console-detail-enter-active,.console-detail-leave-active { transition: none; }
}
@media (max-width: 1180px) {
  .console-dashboard-top { grid-template-columns: 1fr; }
  .task-view-card { width: 100%; }
  .task-view-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .campaign-control-grid { grid-template-columns: minmax(0, 1.35fr) minmax(400px, .65fr); }
}
@media (max-width: 900px) {
  .campaign-control-grid { grid-template-columns: 1fr; }
  .instance-card-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 700px) {
  .task-view-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .campaign-spotlight { min-height: 268px; grid-template-columns: 1fr; }
  .campaign-copy { padding: 20px 17px 10px; }
  .campaign-copy h2 { white-space: normal; }
  .campaign-countdown { display: flex; align-items: center; justify-content: space-between; padding: 12px 17px 59px; border-top: 1px solid rgba(36,87,214,.1); border-left: 0; text-align: left; }
  .campaign-countdown small { display: none; }
  .campaign-countdown strong { font-size: 19px; }
  .campaign-scope-control { min-height: 44px; grid-template-columns: 27px 52px minmax(0, 1fr); }
  .campaign-scope-control .ui-select { min-height: 34px; height: auto; font-size: 12px; font-weight: var(--font-medium); }
  .request-control-card .instance-filter-bar { grid-template-columns: 1fr; }
  .request-control-card .instance-request-search { grid-column: 1 / -1; }
  .redesigned-control-layout .instance-tools { justify-content: flex-end; gap: 12px; }
  .console-bulk-btn { min-height: 44px; }
  .instance-card-grid { grid-template-columns: 1fr; }
  .console-form-grid { grid-template-columns: 1fr; }
  .manual-scope-grid { grid-template-columns: 1fr; }
  .console-utility-drawer,
  .console-utility-drawer.side-left {
    top: auto;
    right: 0;
    left: 0;
    bottom: 0;
    width: 100%;
    max-height: 88dvh;
    border-radius: 20px 20px 0 0;
  }
  .console-utility-head,
  .console-utility-scroll,
  .console-utility-actions { padding-inline: 16px; }
  .console-utility-enter-from,
  .console-utility-leave-to,
  .console-utility-drawer.side-left.console-utility-enter-from,
  .console-utility-drawer.side-left.console-utility-leave-to { transform: translateY(28px); opacity: 0; }
}
@media (prefers-reduced-motion: reduce) {
  .console-utility-enter-active,
  .console-utility-leave-active { transition: none; }
}
@media (max-width: 600px) {
  .request-control-card .instance-request-search input { font-size: 16px; }
}
.request-control-card .instance-request-search input::placeholder { font-size: 12px; }
</style>

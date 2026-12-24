<template>
  <section class="management-page">
    <PageHeader title="管理中心" :sync-state="pageSyncState" :ready="store.managementLoaded" :refreshing="refreshPending" @refresh="refreshAll().catch(() => {})">
      <div v-if="auth.isActualSuperAdmin.value" class="perspective-switcher" aria-label="管理端身份视角">
        <div role="group" aria-label="选择管理端身份视角">
          <button
            type="button"
            :class="{ active: isSuperAdminPerspective }"
            :aria-pressed="isSuperAdminPerspective"
            @click="setGlobalPerspective(MANAGEMENT_PERSPECTIVE.SUPER_ADMIN)"
          >超级管理员</button>
          <button
            type="button"
            :class="{ active: !isSuperAdminPerspective }"
            :aria-pressed="!isSuperAdminPerspective"
            @click="setGlobalPerspective(MANAGEMENT_PERSPECTIVE.LEVEL_ONE)"
          >一级代理</button>
        </div>
      </div>
    </PageHeader>

    <div class="management-workspace">
      <aside class="card management-ledger" aria-label="管理系统分区">
        <div class="ledger-head">
          <h2>管理分区</h2>
          <span>{{ managementSections.length }}</span>
        </div>
        <nav class="ledger-list">
          <button
            v-for="section in managementSections"
            :key="section.key"
            type="button"
            :class="{ active: managementSection === section.key }"
            :aria-pressed="managementSection === section.key"
            @click="managementSection = section.key"
          >
            <span class="ledger-icon" aria-hidden="true">
              <svg v-if="section.key === 'agents'" viewBox="0 0 24 24"><path d="M16 18a4 4 0 0 0-8 0M12 3a4 4 0 1 0 0 8"/><path d="M18 8a3 3 0 0 1 0 6M6 8a3 3 0 0 0 0 6"/></svg>
              <svg v-else-if="section.key === 'xianyu'" viewBox="0 0 24 24"><path d="M7 8.5a5 5 0 0 1 10 0v3.7a4.8 4.8 0 0 1-4.8 4.8h-.4A4.8 4.8 0 0 1 7 12.2V8.5Z"/><path d="M9 21h6M12 17v4"/></svg>
              <svg v-else-if="section.key === 'broadcast'" viewBox="0 0 24 24"><path d="M3 11 21 3l-7 18-3-7-8-3Zm8 3L21 3"/></svg>
              <svg v-else-if="section.key === 'shipping'" viewBox="0 0 24 24"><path d="M4 7.5 12 3l8 4.5v9L12 21l-8-4.5zM4 7.5l8 4.5 8-4.5M12 12v9M8 5.3l8 4.5"/></svg>
              <svg v-else-if="section.key === 'refund'" viewBox="0 0 24 24"><path d="M8 5 4 9l4 4M4 9h10a5 5 0 0 1 0 10h-2"/></svg>
              <svg v-else-if="section.key === 'reviews'" viewBox="0 0 24 24"><path d="M12 3l2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-2.9-5.6 2.9 1.1-6.2L3 9.6l6.2-.9L12 3z"/></svg>
              <svg v-else-if="section.key === 'servers'" viewBox="0 0 24 24"><rect x="4" y="3" width="16" height="7" rx="2"/><rect x="4" y="14" width="16" height="7" rx="2"/><path d="M8 6.5h.01M8 17.5h.01"/></svg>
              <svg v-else-if="section.key === 'order-gap'" viewBox="0 0 24 24"><path d="M5 4h14v16H5Z"/><path d="M8 8h8M8 12h5M8 16h3"/><path d="m15 15 1.8 1.8L20 13.5"/></svg>
              <svg v-else viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/><path d="M9 8v8"/></svg>
            </span>
            <span class="ledger-copy"><strong>{{ section.label }}</strong><small>{{ section.note }}</small></span>
            <svg class="ledger-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
          </button>
        </nav>
      </aside>

      <main class="management-main">
        <p v-if="message" class="management-message management-toast" :class="{ error: messageType === 'error' }" role="status">{{ message }}</p>

        <section v-show="managementSection === 'agents'" class="directory-layout" aria-label="代理账号与详情">
          <article class="card manager-list">
            <ManagementSectionHeader eyebrow="Administrator directory" title="代理账号与层级">
              <template #actions>
                <button v-if="managementCanEdit" class="btn primary add-agent-button" type="button" @click="openInviteDrawer($event.currentTarget)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
                  新增代理
                </button>
              </template>
            </ManagementSectionHeader>
            <div class="manager-list-toolbar">
              <label class="admin-search">
                <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg>
                <input v-model.trim="query" type="search" placeholder="搜索代理、邮箱或邀请码" aria-label="搜索代理">
              </label>
            </div>

            <div class="manager-list-body">
              <button
                v-for="user in filteredUsers"
                :key="user.id"
                class="manager-row"
                :class="{ active: String(selectedUserId) === String(user.id) }"
                type="button"
                @click="selectUser(user)"
              >
                <span class="identity manager-identity">
                  <i :style="{ background: avatarColor(user) }">{{ user.username.slice(0, 1).toUpperCase() }}</i>
                  <span><b>{{ user.username }}</b><small>{{ user.email }}</small></span>
                </span>
                <span><mark class="role-chip" :class="roleClass(user)">{{ roleText(user) }}</mark></span>
                <span class="manager-metric"><small>账号状态</small><b>{{ user.active ? '正常' : '已停用' }}</b></span>
                <span class="manager-metric manager-code-metric">
                  <small>用户授权码</small>
                  <code v-if="user.authorization_code">{{ user.authorization_code }}</code>
                  <b v-else>{{ user.authorization_code_configured ? '旧码不可读取' : '未设置' }}</b>
                </span>
                <svg class="manager-row-arrow" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 18 6-6-6-6"/></svg>
              </button>
            </div>
            <p v-if="!loading && !filteredUsers.length" class="empty">没有匹配的代理账号。</p>
          </article>

          <aside v-if="selectedUser" class="card manager-detail">
            <div class="detail-profile">
              <div class="detail-profile-head">
                <div class="detail-profile-identity">
                  <h2>{{ selectedUser.username }}</h2>
                  <p>{{ selectedUser.email }}</p>
                </div>
                <mark class="role-chip" :class="roleClass(selectedUser)">{{ roleText(selectedUser) }}</mark>
              </div>
              <div class="detail-meta">
                <div><small>归属账号</small><strong>{{ userAccountCount(selectedUser.id) }} 个</strong></div>
                <div><small>下级代理</small><strong>{{ directReportCount(selectedUser.id) }} 个</strong></div>
                <div><small>直属一级代理</small><strong>{{ selectedUser.parent_admin_name || '—' }}</strong></div>
                <div class="detail-presence">
                  <small>在线情况</small>
                  <strong v-if="selectedUser.online" class="presence-live"><i aria-hidden="true"></i>在线</strong>
                  <strong v-else class="presence-recent"><span>最近在线</span>{{ selectedUser.last_online_at ? formatTime(selectedUser.last_online_at) : '暂无记录' }}</strong>
                </div>
              </div>
            </div>

            <section class="detail-section">
              <div class="detail-section-head">
                <h3 id="authorization-code-field-label">完整授权码</h3>
                <mark class="code-chip" :class="{ enabled: selectedUser.authorization_code_enabled }">{{ codeStatus(selectedUser) }}</mark>
              </div>
              <div v-if="managementCanEdit" class="inline-code-editor">
                <div class="inline-code-control">
                  <input v-model.trim="codeDraft" type="text" minlength="6" maxlength="32" autocomplete="new-password" placeholder="6–32 位字母、数字、- 或 _" aria-labelledby="authorization-code-field-label">
                  <button
                    v-if="selectedUser.authorization_code"
                    class="detail-icon-button code-icon-button"
                    type="button"
                    title="复制授权码"
                    :aria-label="`复制 ${selectedUser.username} 的授权码`"
                    @click="copyCode(selectedUser)"
                  >
                    <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
                  </button>
                  <button
                    class="detail-icon-button code-icon-button save"
                    type="button"
                    title="保存授权码"
                    :aria-label="savingId === selectedUser.id ? '正在保存授权码' : `保存 ${selectedUser.username} 的授权码`"
                    :disabled="savingId === selectedUser.id || codeDraft.length < 6 || !codeChanged"
                    @click="saveCode(selectedUser)"
                  >
                    <svg v-if="savingId === selectedUser.id" class="spinning" viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v6h-6"/></svg>
                    <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h12l2 2v14H5Z"/><path d="M8 4v6h8V4M8 20v-6h8v6"/></svg>
                  </button>
                  <button
                    v-if="selectedUser.authorization_code_configured"
                    class="detail-icon-button code-icon-button code-state-button"
                    :class="selectedUser.authorization_code_enabled ? 'danger' : 'enable'"
                    type="button"
                    :title="selectedUser.authorization_code_enabled ? '禁用授权码' : '启用授权码'"
                    :aria-label="selectedUser.authorization_code_enabled ? `禁用 ${selectedUser.username} 的授权码` : `启用 ${selectedUser.username} 的授权码`"
                    :disabled="savingId === selectedUser.id"
                    @click="toggleCode(selectedUser)"
                  >
                    <svg v-if="selectedUser.authorization_code_enabled" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8.5 8.5 7 7"/></svg>
                    <svg v-else viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9"/><path d="M7.05 6.05a8 8 0 1 0 9.9 0"/></svg>
                  </button>
                </div>
                <small v-if="selectedUser.authorization_code_configured && !selectedUser.authorization_code">旧授权码不可读取，请直接输入新授权码。</small>
              </div>
              <div v-else class="detail-code-line">
                <code v-if="selectedUser.authorization_code">{{ selectedUser.authorization_code }}</code>
                <span v-else>{{ selectedUser.authorization_code_configured ? '旧授权码不可读取，请重新设置' : '未设置授权码' }}</span>
                <button v-if="selectedUser.authorization_code" class="detail-icon-button" type="button" :aria-label="`复制 ${selectedUser.username} 的授权码`" @click="copyCode(selectedUser)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
                </button>
              </div>
              <p v-if="codeError" class="inline-field-error" role="alert">{{ codeError }}</p>
              <p v-else-if="!managementCanEdit" class="detail-readonly">当前视角仅可查看授权信息</p>
            </section>

            <section class="detail-section">
              <div class="detail-section-head"><h3>管理邀请码</h3></div>
              <div class="detail-code-line">
                <code>{{ selectedUser.invitation_code || '尚未生成' }}</code>
                <button v-if="selectedUser.invitation_code" class="detail-icon-button" type="button" :aria-label="`复制 ${selectedUser.username} 的邀请码`" @click="copyInvitationCode(selectedUser.invitation_code, selectedUser.username)">
                  <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/></svg>
                </button>
              </div>
            </section>

            <section v-if="managementCanEdit && selectedUser.id !== auth.state.user?.id" class="detail-section inline-role-section">
              <div class="detail-section-head"><h3 id="agent-role-field-label">代理层级</h3></div>
              <label class="inline-role-field">
                <UiSelect v-model="roleDraft" :options="roleSelectOptions" aria-labelledby="agent-role-field-label" search-placeholder="搜索一级代理" />
              </label>
              <button class="btn primary inline-role-save" type="button" :disabled="savingId === selectedUser.id || !roleChanged" @click="saveRole(selectedUser)">{{ savingId === selectedUser.id ? '保存中...' : '保存层级' }}</button>
            </section>

            <section v-if="managementCanEdit && selectedUser.id !== auth.state.user?.id" class="detail-section detail-action-section">
              <div class="detail-actions">
                <button class="btn danger" type="button" :disabled="savingId === selectedUser.id" @click="toggleActive(selectedUser)">{{ selectedUser.active ? '停用账号' : '恢复账号' }}</button>
                <button class="btn danger detail-delete" type="button" :disabled="savingId === selectedUser.id" @click="deleteUser(selectedUser)">删除管理员</button>
              </div>
            </section>
            <p v-else class="detail-footer-note">{{ selectedUser.id === auth.state.user?.id ? '当前登录账号' : '代理账号为只读视图' }}</p>
          </aside>
        </section>

        <article class="card xianyu-card" v-show="managementSection === 'xianyu'">
          <ManagementSectionHeader eyebrow="Xianyu accounts" title="闲鱼账号">
            <template #actions>
              <mark class="xianyu-directory-summary">
                <strong>{{ visibleXianyuAccounts.filter(item => xianyuSessionState(item.session) === 'valid').length }}</strong>
                <span>/ {{ visibleXianyuAccounts.length }} 已连接</span>
              </mark>
            </template>
          </ManagementSectionHeader>
          <p class="management-section-note" role="status">{{ xianyuVerifying ? '正在验证闲鱼登录状态…' : '扫码登录并验证有效后，可自动核对收益订单。失效账号请重新扫码。' }}</p>

          <div class="xianyu-directory">
            <article v-for="item in visibleXianyuAccounts" :key="item.user.id" class="xianyu-account">
              <span class="xianyu-logo" aria-hidden="true">
                <svg viewBox="0 0 24 24"><path d="M7 8.5a5 5 0 0 1 10 0v3.7a4.8 4.8 0 0 1-4.8 4.8h-.4A4.8 4.8 0 0 1 7 12.2V8.5Z"/><path d="M9 21h6M12 17v4"/><path d="M9.5 10.5h.01M14.5 10.5h.01"/></svg>
              </span>
              <div class="xianyu-account-copy">
                <div class="xianyu-account-title">
                  <strong>{{ item.user.username }}</strong>
                  <span>{{ hasXianyuSession(item.session) ? (item.session.account_name || '闲鱼账号') : '未绑定闲鱼账号' }}</span>
                </div>
                <p>{{ roleText(item.user) }}<template v-if="item.user.parent_admin_name"> · 直属 {{ item.user.parent_admin_name }}</template></p>
              </div>
              <div class="xianyu-account-state">
                <mark class="xianyu-status" :class="xianyuSessionState(item.session)" :title="item.session.verification_error || ''">{{ xianyuSessionLabel(item.session) }}</mark>
                <small>{{ xianyuSessionDetail(item.session) }}</small>
              </div>
              <div v-if="canManageOwnXianyu(item.user)" class="xianyu-actions">
                <button class="btn primary" type="button" :disabled="xianyuLoading" @click="startXianyuQr($event.currentTarget)">{{ xianyuLoading ? '生成中...' : (hasXianyuSession(item.session) ? '重新扫码' : '扫码登录') }}</button>
                <button v-if="hasXianyuSession(item.session)" class="btn xianyu-remove" type="button" :disabled="xianyuLoading" @click="removeXianyuSession">移除登录</button>
              </div>
            </article>
          </div>
          <p v-if="xianyuMessage" class="management-message xianyu-message" :class="{ error: xianyuMessageType === 'error' }" role="status">{{ xianyuMessage }}</p>
        </article>

        <XianyuBroadcast v-if="managementSection === 'broadcast'" :key="auth.state.user?.id" ref="broadcastPanel" />
        <XianyuShipping v-if="managementSection === 'shipping'" :key="`${auth.state.user?.id}:${business}`"
          :business="business" ref="shippingPanel" />
        <XianyuRefund v-if="managementSection === 'refund'" :key="`${auth.state.user?.id}:${business}`"
          :business="business" ref="refundPanel" />
        <XianyuReviews v-if="managementSection === 'reviews'" :key="auth.state.user?.id" ref="reviewsPanel" />
        <CloudServerSettings v-if="managementCanEdit && managementSection === 'servers'" ref="cloudSettingsPanel" />

        <XianyuOrderGap
          v-show="managementSection === 'order-gap'"
          :active="managementSection === 'order-gap'"
          :key="`${auth.state.user?.id}:${auth.perspective.value}`"
          :users="perspectiveUsers"
          :business="business"
        />

    <Transition name="management-drawer">
      <aside v-if="managementCanEdit && inviteModalOpen" class="management-utility-drawer invite-agent-drawer" role="complementary" :class="`side-${inviteDrawerSide}`" ref="inviteDrawer" aria-labelledby="invite-agent-title">
        <header class="management-drawer-head">
          <div><p class="eyebrow">New administrator</p><h2 id="invite-agent-title">新增代理</h2><span>把当前邀请码发给新代理，对方完成注册后会自动同步到代理列表。</span></div>
          <button ref="inviteDrawerCloseButton" class="drawer-close" type="button" aria-label="关闭新增代理" @click="closeInviteDrawer"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="management-drawer-body">
          <div class="invite-agent-code"><small>当前管理端邀请码</small><code>{{ ownInvitationCode || '读取中' }}</code></div>
          <ol class="invite-agent-steps"><li>新代理打开管理端注册页。</li><li>填写此邀请码并完成邮箱验证。</li><li>注册完成后返回本页刷新，即可设置层级和授权码。</li></ol>
        </div>
        <footer class="management-drawer-actions"><button class="btn" type="button" @click="closeInviteDrawer">取消</button><button class="btn primary" type="button" :disabled="!ownInvitationCode" @click="copyInvitationCode(ownInvitationCode, '我的')">复制邀请码</button></footer>
      </aside>
    </Transition>

    <Transition name="management-drawer">
      <aside v-if="xianyuQr" class="management-utility-drawer xianyu-qr-drawer" role="complementary" :class="`side-${xianyuDrawerSide}`" ref="xianyuDrawer" aria-labelledby="xianyu-qr-title">
        <header class="management-drawer-head">
          <div><p class="eyebrow">Xianyu login</p><h2 id="xianyu-qr-title">扫码登录闲鱼</h2><span>{{ xianyuQrState === 'verification_required' ? '账号触发了安全验证，请继续扫码并按手机提示完成。' : '使用闲鱼 App 首页左上角“扫一扫”，并在手机上确认登录。' }}</span></div>
          <button ref="xianyuDrawerCloseButton" class="drawer-close" type="button" aria-label="关闭闲鱼扫码登录" @click="closeXianyuQr"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
        </header>
        <div class="management-drawer-body xianyu-qr-body">
          <div class="xianyu-qr-box"><img :src="xianyuQr.qr_data_url" alt="闲鱼扫码登录二维码" width="224" height="224"></div>
          <p class="xianyu-qr-state" :class="{ success: xianyuQrState === 'confirmed', error: ['expired', 'cancelled', 'error'].includes(xianyuQrState) }" role="status"><span class="xianyu-qr-dot" aria-hidden="true"></span>{{ xianyuQrMessage }}</p>
        </div>
        <footer class="management-drawer-actions"><button class="btn" type="button" @click="closeXianyuQr">取消</button><button v-if="['expired', 'cancelled', 'error'].includes(xianyuQrState)" class="btn primary" type="button" :disabled="xianyuLoading" @click="startXianyuQr">重新生成</button></footer>
      </aside>
    </Transition>

        <article class="card ticket-catalog-card" v-show="managementSection === 'catalog'">
      <ManagementSectionHeader eyebrow="Public tickets" title="公开票务">
        <template #actions><mark class="catalog-count">{{ catalogTickets.length }} 个票务</mark></template>
      </ManagementSectionHeader>
      <p class="management-section-note">添加后会立即出现在用户端；用户点击名称后即可选择场次和票档。</p>

      <div v-if="managementCanEdit" class="catalog-workflow">
        <section class="catalog-step">
          <div class="catalog-step-head">
            <span class="catalog-step-number">1</span>
            <div>
              <h3>查询票务</h3>
              <p>输入 {{ isCppBusiness ? 'CPP 活动 ID' : 'B站票务项目 ID' }}，确认对应的官方票名。</p>
            </div>
          </div>
          <div class="catalog-query-line">
            <label>
              <span>{{ isCppBusiness ? 'CPP 活动 ID' : '票务项目 ID' }}</span>
              <input
                v-model.trim="catalogForm.project_id"
                type="text"
                inputmode="numeric"
                pattern="[0-9]+"
                :placeholder="isCppBusiness ? '例如：7073' : '例如：1004021'"
                :disabled="catalogLookupLoading"
                :aria-invalid="Boolean(catalogLookupError)"
                :aria-describedby="catalogLookupError ? 'catalog-lookup-error' : undefined"
                @input="invalidateCatalogLookup"
                @keyup.enter="queryCatalogProject"
              >
            </label>
            <button class="btn catalog-query" type="button" :disabled="catalogLookupLoading || !catalogForm.project_id" @click="queryCatalogProject">
              {{ catalogLookupLoading ? '查询中...' : '查询票名' }}
            </button>
          </div>
          <p v-if="catalogLookupError" id="catalog-lookup-error" class="catalog-inline-error" role="alert">{{ catalogLookupError }}</p>
          <div v-if="catalogLookupResult" class="catalog-lookup-result" role="status" aria-live="polite">
            <span class="catalog-ticket-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/><path d="M9 8v8"/></svg>
            </span>
            <div>
              <small>{{ isCppBusiness ? 'CPP 官方活动名' : 'B站官方票名' }}</small>
              <strong>{{ catalogLookupResult.name }}</strong>
              <p>{{ catalogLookupMeta }}</p>
            </div>
            <mark>查询成功</mark>
          </div>
        </section>

        <section class="catalog-step" :class="{ pending: !catalogLookupResult }">
          <div class="catalog-step-head">
            <span class="catalog-step-number">2</span>
            <div>
              <h3>设置用户端名称</h3>
              <p>{{ catalogLookupResult ? '填写用户在选择票务时看到的名称。' : '查询成功后即可填写。' }}</p>
            </div>
          </div>
          <form class="catalog-display-line" @submit.prevent="createCatalogItem">
            <label>
              <span>用户端显示名称</span>
              <input
                ref="catalogDisplayNameInput"
                v-model.trim="catalogForm.display_name"
                type="text"
                maxlength="80"
                :placeholder="isCppBusiness ? '例如：CPG08' : '例如：上海站周末场'"
                :disabled="!catalogLookupResult || catalogSaving"
                required
              >
            </label>
            <button class="btn primary catalog-add" type="submit" :disabled="catalogSaving || !catalogLookupResult || !catalogForm.display_name">
              {{ catalogSaving ? '添加中...' : '添加到用户端' }}
            </button>
          </form>
        </section>
      </div>

      <p v-if="catalogMessage" class="management-message catalog-message" :class="{ error: catalogMessageType === 'error' }" role="status" aria-live="polite">
        {{ catalogMessage }}
      </p>

      <div v-if="catalogLoading" class="catalog-empty" role="status">正在读取票务目录...</div>
      <div v-else-if="catalogTickets.length" class="catalog-list">
        <article v-for="ticket in catalogTickets" :key="ticket.project_id" class="catalog-row">
          <div class="catalog-identity">
            <i aria-hidden="true">
              <svg viewBox="0 0 24 24"><path d="M4 7.5A2.5 2.5 0 0 1 6.5 5h11A2.5 2.5 0 0 1 20 7.5V9a2 2 0 0 0 0 4v3.5a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 16.5V13a2 2 0 0 0 0-4Z"/><path d="M9 8v8"/></svg>
            </i>
            <div v-if="editingProjectId !== ticket.project_id">
              <h3>{{ ticket.display_name }}</h3>
              <p>{{ isCppBusiness ? '活动 ID' : '项目 ID' }}：{{ ticket.project_id }} · 添加于 {{ formatTime(ticket.created_at) }}</p>
            </div>
            <label v-else class="catalog-rename-field">
              <span>新的用户端显示名称</span>
              <input v-model.trim="renameDraft" type="text" maxlength="80" required @keyup.esc="cancelRename">
            </label>
          </div>
          <div v-if="managementCanEdit" class="catalog-actions">
            <template v-if="editingProjectId === ticket.project_id">
              <button class="btn small" type="button" :disabled="catalogSaving" @click="cancelRename">取消</button>
              <button class="btn small primary" type="button" :disabled="catalogSaving || !renameDraft" @click="saveRename(ticket)">
                {{ catalogSaving ? '保存中...' : '保存名称' }}
              </button>
            </template>
            <template v-else>
              <button class="btn small" type="button" :disabled="catalogSaving" @click="startRename(ticket)">重命名</button>
              <button class="btn small catalog-delete" type="button" :disabled="catalogSaving" @click="deleteCatalogItem(ticket)">移除</button>
            </template>
          </div>
        </article>
      </div>
      <div v-else class="catalog-empty">
        <b>暂未添加票务</b>
        <p>填写上方名称和{{ isCppBusiness ? '活动 ID' : '项目 ID' }}后，用户端即可看到并选择。</p>
      </div>
        </article>
      </main>
    </div>
  </section>
</template>

<script setup>
import PageHeader from './PageHeader.vue'
import { computed, nextTick, onBeforeUnmount, onMounted, onActivated, onDeactivated, reactive, ref, watch } from 'vue'
import { hasXianyuSession, xianyuSessionState, xianyuSessionLabel } from '../xianyuSession.js'
import CloudServerSettings from './CloudServerSettings.vue'
import ManagementSectionHeader from './ManagementSectionHeader.vue'
import { api } from '../api'
import { useAdminAuth } from '../auth'
import { useBusinessMode } from '../businessMode.js'
import {
  filterManagementUsersByPerspective,
  MANAGEMENT_PERSPECTIVE,
} from '../managementPerspective.js'
import { selectManagementUser, sortManagementUsers } from '../managementUserSelection'
import { confirmAction } from '../uiDialog.js'
import { useSchedulerStore } from '../stores/scheduler'
import UiSelect from './UiSelect.vue'
import XianyuBroadcast from './XianyuBroadcast.vue'
import XianyuShipping from './XianyuShipping.vue'
import XianyuRefund from './XianyuRefund.vue'
import XianyuReviews from './XianyuReviews.vue'
import XianyuOrderGap from './XianyuOrderGap.vue'
import { drawerSideFromTrigger, pointerIsOutsideDrawer } from '../drawerInteraction.js'

const auth = useAdminAuth()
const store = useSchedulerStore()
const { business } = useBusinessMode()
const isCppBusiness = computed(() => business.value === 'cpp')
const pageSyncState = computed(() => store.pageSyncState(['management'], [
  ...(isCppBusiness.value ? ['cppCatalog'] : []),
  ...(managementSection.value === 'servers' ? ['cloudSettings'] : []),
]))
const cachedManagementUsers = store.managementUsersLoaded
  ? store.managementUsers
  : store.adminUsers
const users = ref(Array.isArray(cachedManagementUsers) ? [...cachedManagementUsers] : [])
const initialSelectedUser = selectManagementUser(users.value)
const ownInvitationCode = ref(store.managementInvitationCode || '')
const query = ref('')
const loading = ref(false)
const savingId = ref(null)
const message = ref('')
const messageType = ref('info')
const codeDraft = ref(initialSelectedUser?.authorization_code || '')
const codeError = ref('')
const selectedUserId = ref(initialSelectedUser?.id ?? null)
const inviteModalOpen = ref(false)
const inviteDrawer = ref(null)
const inviteDrawerCloseButton = ref(null)
const inviteDrawerSide = ref('right')
const xianyuDrawer = ref(null)
const xianyuDrawerCloseButton = ref(null)
const xianyuDrawerSide = ref('right')
let inviteDrawerReturnFocus = null
let xianyuDrawerReturnFocus = null
const roleDraft = ref(initialSelectedUser ? roleValueFor(initialSelectedUser) : '')
const catalogTickets = ref(isCppBusiness.value ? [] : (Array.isArray(store.ticketCatalog) ? [...store.ticketCatalog] : []))
const catalogLoading = ref(false)
const catalogSaving = ref(false)
const catalogMessage = ref('')
const catalogMessageType = ref('info')
const catalogForm = reactive({ display_name: '', project_id: '' })
const catalogLookupLoading = ref(false)
const catalogLookupResult = ref(null)
const catalogLookupError = ref('')
const catalogVerifiedProjectId = ref('')
const catalogDisplayNameInput = ref(null)
const editingProjectId = ref(null)
const renameDraft = ref('')
const xianyuSession = ref(store.revenueSession || { connected: false, account_name: '', verified_at: 0 })
const xianyuSessions = ref(Array.isArray(store.managementXianyuSessions) ? [...store.managementXianyuSessions] : [])
const xianyuLoading = ref(false)
const xianyuVerifying = ref(false)
let xianyuVerifyPromise = null
let managementActive = true
const xianyuMessage = ref('')
const xianyuMessageType = ref('info')
const xianyuQr = ref(null)
const xianyuQrState = ref('new')
const xianyuQrMessage = ref('等待闲鱼 App 扫码')
let xianyuPollTimer = null
let messageTimer = null
let managementRefreshPromise = null
const managementSection = ref('agents')
const broadcastPanel = ref(null)
const shippingPanel = ref(null)
const refundPanel = ref(null)
const reviewsPanel = ref(null)
const cloudSettingsPanel = ref(null)

const refreshPending = computed(() => (
  loading.value || catalogLoading.value || xianyuLoading.value || cloudSettingsPanel.value?.busy
))
const isSuperAdminPerspective = computed(() => (
  auth.isSuperAdmin.value
))
const managementCanEdit = computed(() => (
  auth.isSuperAdmin.value
))
const perspectiveUsers = computed(() => filterManagementUsersByPerspective(
  users.value,
  auth.state.user?.id,
  auth.perspective.value,
))
const managementSections = computed(() => [
  { key: 'agents', label: '代理账号', note: `${perspectiveUsers.value.length} 个可见账号` },
  { key: 'xianyu', label: '闲鱼账号', note: `${visibleXianyuAccounts.value.filter(item => xianyuSessionState(item.session) === 'valid').length} 个已连接` },
  { key: 'order-gap', label: '上号详情', note: '核对控制台缺失订单' },
  { key: 'catalog', label: '公开票务', note: `${catalogTickets.value.length} 个票务` },
  ...(managementCanEdit.value ? [{ key: 'servers', label: '服务器配置', note: '账号与实例规格' }] : []),
  { key: 'broadcast', label: '群发消息', note: '按规格通知买家' },
  { key: 'shipping', label: '一键发货', note: '核对订单后发货' },
  { key: 'refund', label: '一键退款', note: '未抢到票的订单' },
  { key: 'reviews', label: '一键评价', note: '评价已收货订单' },
])
watch(managementCanEdit, editable => {
  if (!editable && managementSection.value === 'servers') managementSection.value = 'agents'
})
const sortedUsers = computed(() => sortManagementUsers(users.value, auth.state.user))
const selectedUser = computed(() => (
  selectManagementUser(perspectiveUsers.value, selectedUserId.value, auth.state.user)
))
const roleSelectOptions = computed(() => [
  { value: 'super_admin', label: '超级管理员' },
  { value: 'level_one', label: '一级代理' },
  ...levelOneParents(selectedUser.value || {}).map(parent => ({
    value: `parent:${parent.id}`,
    label: `二级代理 · 隶属 ${parent.username}`,
  })),
])
const accountList = computed(() => (
  Array.isArray(store.accounts) ? store.accounts : Object.values(store.accounts || {})
))
const visibleXianyuAccounts = computed(() => {
  const sessions = new Map(xianyuSessions.value.map(item => [String(item.owner_admin_id), item]))
  const sourceUsers = isSuperAdminPerspective.value
    ? sortedUsers.value
    : sortManagementUsers(perspectiveUsers.value, auth.state.user)
  return sourceUsers.map(user => ({
    user,
    session: sessions.get(String(user.id)) || {
      connected: false,
      account_name: '',
      account_id: '',
      updated_at: 0,
      verified_at: 0,
    },
  }))
})
const catalogLookupMeta = computed(() => {
  if (!catalogLookupResult.value) return ''
  return [
    `${isCppBusiness.value ? '活动 ID' : '项目 ID'}：${catalogVerifiedProjectId.value}`,
    catalogLookupResult.value.city_name,
    catalogLookupResult.value.venue_name,
  ].filter(Boolean).join(' · ')
})
const filteredUsers = computed(() => {
  const needle = query.value.toLowerCase()
  const visibleUsers = sortManagementUsers(perspectiveUsers.value, auth.state.user)
  if (!needle) return visibleUsers
  return visibleUsers.filter(user => `${user.username} ${user.email} ${user.invitation_code || ''} ${user.authorization_code || ''} ${user.parent_admin_name || ''}`.toLowerCase().includes(needle))
})
const codeChanged = computed(() => Boolean(
  selectedUser.value
  && codeDraft.value !== (selectedUser.value.authorization_code || '')
))
const roleChanged = computed(() => Boolean(
  selectedUser.value
  && roleDraft.value !== roleValueFor(selectedUser.value)
))

function roleText(user) {
  if (
    !isSuperAdminPerspective.value
    && String(user?.id ?? '') === String(auth.state.user?.id ?? '')
  ) return '一级代理视角'
  if (user?.role === 'super_admin') return '超级管理员'
  return Number(user?.agent_level || 1) === 2 ? '二级代理' : '一级代理'
}

function roleClass(user) {
  if (
    !isSuperAdminPerspective.value
    && String(user?.id ?? '') === String(auth.state.user?.id ?? '')
  ) return ['admin', 'level-1']
  return [user?.role, `level-${user?.agent_level}`]
}

function canManageOwnXianyu(user) {
  return Boolean(
    auth.authenticated.value
    && String(user?.id ?? '') === String(auth.state.user?.id ?? ''),
  )
}

function setGlobalPerspective(perspective) {
  if (!auth.isActualSuperAdmin.value || !auth.setPerspective(perspective)) return
  query.value = ''
  inviteModalOpen.value = false
  codeError.value = ''
  ensureSelectedUser()
  if (selectedUser.value) selectUser(selectedUser.value)
  setMessage(`已切换为${isSuperAdminPerspective.value ? '超级管理员' : '一级代理'}视角`)
}

function openInviteDrawer(trigger) {
  inviteDrawerReturnFocus = trigger || null
  inviteDrawerSide.value = drawerSideFromTrigger(inviteDrawerReturnFocus)
  if (xianyuQr.value) closeXianyuQr(false)
  inviteModalOpen.value = true
  nextTick(() => inviteDrawerCloseButton.value?.focus())
}

function closeInviteDrawer(restoreFocus = true) {
  const returnFocus = inviteDrawerReturnFocus
  inviteModalOpen.value = false
  inviteDrawerReturnFocus = null
  if (restoreFocus) nextTick(() => returnFocus?.focus())
}

function avatarColor(user) {
  const palette = ['#7057e8', '#4776c4', '#0f8f89', '#617197', '#a26068', '#8b6ab3']
  return palette[Math.abs(Number(user?.id || 0)) % palette.length]
}

function userAccountCount(userId) {
  const liveCount = accountList.value.filter(account => (
    String(account?.owner_admin_id ?? '') === String(userId)
  )).length
  if (store.coreLoaded || liveCount) return liveCount
  return Number(store.managementAccountCounts?.[String(userId)] || 0)
}

function directReportCount(userId) {
  return perspectiveUsers.value.filter(user => (
    String(user.parent_admin_id ?? '') === String(userId)
  )).length
}

function ensureSelectedUser() {
  selectedUserId.value = selectManagementUser(
    perspectiveUsers.value,
    selectedUserId.value,
    auth.state.user,
  )?.id ?? null
}

function hydrateManagementCache({ silent = false } = {}) {
  const selectedIdBeforeRefresh = selectedUser.value?.id ?? null
  const preserveCodeDraft = silent && codeChanged.value
  const preserveRoleDraft = silent && roleChanged.value
  if (store.managementUsersLoaded) users.value = [...store.managementUsers]
  ownInvitationCode.value = store.managementInvitationCode || ''
  xianyuSession.value = store.revenueSession || { connected: false, account_name: '', verified_at: 0 }
  xianyuSessions.value = Array.isArray(store.managementXianyuSessions) ? [...store.managementXianyuSessions] : []
  if (!isCppBusiness.value) catalogTickets.value = Array.isArray(store.ticketCatalog) ? [...store.ticketCatalog] : []
  ensureSelectedUser()
  if (selectedUser.value) {
    const sameSelection = String(selectedUser.value.id) === String(selectedIdBeforeRefresh)
    if (!sameSelection || !preserveCodeDraft) codeDraft.value = selectedUser.value.authorization_code || ''
    if (!sameSelection || !preserveRoleDraft) roleDraft.value = roleValueFor(selectedUser.value)
  }
}

watch(() => [store.managementUsers, store.managementXianyuSessions, store.revenueSession, store.ticketCatalog], () => {
  if (store.managementLoaded) hydrateManagementCache({ silent: true })
})
watch(() => [business.value, store.cppTicketCatalog, store.ticketCatalog], () => {
  catalogTickets.value = [...(isCppBusiness.value ? store.cppTicketCatalog : store.ticketCatalog)]
}, { immediate: true })

function updateCatalogCache() {
  if (isCppBusiness.value) store.cppTicketCatalog = [...catalogTickets.value]
  else store.ticketCatalog = [...catalogTickets.value]
  store.invalidateNavigationParts(['management', isCppBusiness.value ? 'cppCatalog' : 'ticketCatalog', 'cpp'])
  store.persistBusinessSnapshot()
}

function levelOneParents(target) {
  return users.value.filter(user => (
    user.role === 'admin'
    && Number(user.agent_level || 1) === 1
    && user.active
    && user.id !== target.id
  ))
}

function roleValueFor(user) {
  if (user?.role === 'super_admin') return 'super_admin'
  return user?.parent_admin_id ? `parent:${user.parent_admin_id}` : 'level_one'
}

function selectUser(user) {
  selectedUserId.value = user.id
  codeDraft.value = user.authorization_code || ''
  codeError.value = ''
  roleDraft.value = roleValueFor(user)
}

async function copyInvitationCode(code, ownerName) {
  if (!code) return
  await copyText(code, `已复制 ${ownerName}的邀请码`)
}

async function copyText(value, successMessage) {
  try {
    if (!navigator.clipboard?.writeText) throw new Error('clipboard unavailable')
    await navigator.clipboard.writeText(value)
  } catch {
    const field = document.createElement('textarea')
    field.value = value
    field.setAttribute('readonly', '')
    field.style.position = 'fixed'
    field.style.opacity = '0'
    document.body.appendChild(field)
    field.select()
    const copied = document.execCommand('copy')
    field.remove()
    if (!copied) {
      setMessage('复制失败，请手动选择邀请码', 'error')
      return
    }
  }
  setMessage(successMessage)
}

function codeStatus(user) {
  if (!user.authorization_code_configured) return '未设置'
  return user.authorization_code_enabled ? '已启用' : '已禁用'
}

async function copyCode(user) {
  const code = user.authorization_code
  if (!code) return
  await copyText(code, `已复制 ${user.username} 的用户授权码`)
}

async function saveCode(target = selectedUser.value) {
  if (!managementCanEdit.value || !target || codeDraft.value.length < 6 || !codeChanged.value) return
  savingId.value = target.id
  codeError.value = ''
  try {
    await api.adminAuthorizationCodeSet(target.id, codeDraft.value)
    await loadUsers()
    setMessage(`已更新并启用 ${target.username} 的客户授权码`)
  } catch (error) {
    codeError.value = error.message || String(error)
  } finally {
    savingId.value = null
  }
}

async function toggleCode(user) {
  if (!managementCanEdit.value) return
  const enabled = !user.authorization_code_enabled
  if (!enabled && !await confirmAction(`禁用 ${user.username} 的授权码？尚未开始登录的客户将无法继续。`, { title: '禁用授权码', confirmText: '确认禁用' })) return
  savingId.value = user.id
  try {
    await api.adminAuthorizationCodeToggle(user.id, enabled)
    await loadUsers()
    setMessage(`已${enabled ? '启用' : '禁用'} ${user.username} 的客户授权码`)
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    savingId.value = null
  }
}

function formatTime(timestamp) {
  if (!timestamp) return '从未登录'
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(timestamp * 1000))
}

function setMessage(text, type = 'info') {
  if (messageTimer) clearTimeout(messageTimer)
  messageTimer = null
  message.value = text
  messageType.value = type
  if (text) {
    messageTimer = setTimeout(() => {
      message.value = ''
      messageTimer = null
    }, type === 'error' ? 4200 : 2600)
  }
}

async function loadUsers({ force = true, silent = false } = {}) {
  if (!silent) loading.value = true
  try {
    void force
    const selectedIdBeforeRefresh = selectedUser.value?.id ?? null
    const preserveCodeDraft = silent && codeChanged.value
    const preserveRoleDraft = silent && roleChanged.value
    users.value = await api.adminManagementUsers()
    store.managementUsers = [...users.value]
    store.managementUsersLoaded = true
    store.invalidateNavigationParts(['management', 'adminUsers', 'cpp'])
    store.persistBusinessSnapshot()
    ensureSelectedUser()
    if (selectedUser.value) {
      const sameSelection = String(selectedUser.value.id) === String(selectedIdBeforeRefresh)
      if (!sameSelection || !preserveCodeDraft) codeDraft.value = selectedUser.value.authorization_code || ''
      if (!sameSelection || !preserveRoleDraft) roleDraft.value = roleValueFor(selectedUser.value)
    }
    setMessage('')
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    if (!silent) loading.value = false
  }
}

function setCatalogMessage(text, type = 'info') {
  catalogMessage.value = text
  catalogMessageType.value = type
}

async function runManagementRefresh({ force = true, silent = false } = {}) {
  void force
  if (!silent) {
    loading.value = true
    catalogLoading.value = true
    xianyuLoading.value = true
  }
  const selectedIdBeforeRefresh = selectedUser.value?.id ?? null
  const preserveCodeDraft = silent && codeChanged.value
  const preserveRoleDraft = silent && roleChanged.value
  try {
    await store.ensureNavigationParts(['management', ...(isCppBusiness.value ? ['cppCatalog'] : [])], { force: true })
    users.value = [...store.managementUsers]
    ownInvitationCode.value = store.managementInvitationCode || ''
    xianyuSession.value = store.revenueSession || { connected: false, account_name: '', verified_at: 0 }
    xianyuSessions.value = [...store.managementXianyuSessions]
    catalogTickets.value = isCppBusiness.value
      ? [...store.cppTicketCatalog]
      : [...store.ticketCatalog]
    ensureSelectedUser()
    if (selectedUser.value) {
      const sameSelection = String(selectedUser.value.id) === String(selectedIdBeforeRefresh)
      if (!sameSelection || !preserveCodeDraft) codeDraft.value = selectedUser.value.authorization_code || ''
      if (!sameSelection || !preserveRoleDraft) roleDraft.value = roleValueFor(selectedUser.value)
    }
    if (!silent && managementSection.value === 'broadcast') await broadcastPanel.value?.reload()
    if (!silent && managementSection.value === 'shipping') await shippingPanel.value?.reload()
    if (!silent && managementSection.value === 'refund') await refundPanel.value?.reload()
    if (!silent && managementSection.value === 'reviews') await reviewsPanel.value?.reload()
    if (managementSection.value === 'servers') await cloudSettingsPanel.value?.reload()
    if (managementSection.value === 'xianyu') await verifyXianyuSessions(force)
    setMessage('')
  } catch (error) {
    setMessage(error.message || String(error), 'error')
    throw error
  } finally {
    if (!silent) {
      loading.value = false
      catalogLoading.value = false
      xianyuLoading.value = false
    }
  }
}

function refreshAll(options = {}) {
  if (managementRefreshPromise) return managementRefreshPromise
  const request = runManagementRefresh(options)
  managementRefreshPromise = request.finally(() => {
    if (managementRefreshPromise === finalizedRequest) managementRefreshPromise = null
  })
  const finalizedRequest = managementRefreshPromise
  return finalizedRequest
}

async function loadXianyuSessions() {
  try {
    xianyuSessions.value = await api.xianyuSessions()
    store.managementXianyuSessions = [...xianyuSessions.value]
    store.persistBusinessSnapshot()
  } catch (error) {
    xianyuMessage.value = error.message || String(error)
    xianyuMessageType.value = 'error'
  }
}

function xianyuSessionDetail(session) {
  const state = xianyuSessionState(session)
  if (state === 'missing') return '尚未保存闲鱼登录状态'
  if (state === 'expired') return '登录已失效，请重新扫码'
  if (state === 'pending') return session.verification_error || '已保存凭据，等待验证'
  return `最近验证：${formatTime(session.verified_at)}`
}

function verifyXianyuSessions(force = false) {
  if (xianyuVerifyPromise) return xianyuVerifyPromise
  xianyuVerifying.value = true
  const scope = store.dataSync
  xianyuVerifyPromise = api.xianyuSessionsVerify(force).then(result => {
    if (store.dataSync !== scope) return
    store.managementXianyuSessions = Array.isArray(result.sessions) ? result.sessions : []
    store.revenueSession = result.session || store.revenueSession
    hydrateManagementCache({ silent: true })
    store.persistBusinessSnapshot()
  }).catch(error => {
    xianyuMessage.value = error.message || '登录状态验证失败，请稍后重试'
    xianyuMessageType.value = 'error'
  }).finally(() => {
    xianyuVerifying.value = false
    xianyuVerifyPromise = null
  })
  return xianyuVerifyPromise
}

watch(managementSection, section => {
  if (section === 'xianyu') void verifyXianyuSessions()
})

watch(() => store.managementXianyuSessions, sessions => {
  if (!managementActive || managementSection.value !== 'xianyu') return
  if (sessions.some(session => hasXianyuSession(session) && xianyuSessionState(session) !== 'valid'
    && Date.now() / 1000 - Number(session.verification_checked_at || 0) >= 60)) void verifyXianyuSessions()
})

function clearXianyuPoll() {
  if (xianyuPollTimer) clearTimeout(xianyuPollTimer)
  xianyuPollTimer = null
}

function closeXianyuQr(restoreFocus = true) {
  const returnFocus = xianyuDrawerReturnFocus
  clearXianyuPoll()
  xianyuQr.value = null
  xianyuQrState.value = 'new'
  xianyuQrMessage.value = '等待闲鱼 App 扫码'
  xianyuDrawerReturnFocus = null
  if (restoreFocus) nextTick(() => returnFocus?.focus())
}

async function pollXianyuQr() {
  const sessionId = xianyuQr.value?.session_id
  if (!sessionId) return
  try {
    const result = await api.xianyuQrPoll(sessionId)
    if (xianyuQr.value?.session_id !== sessionId) return
    xianyuQrState.value = result.status || 'new'
    xianyuQrMessage.value = result.message || '等待闲鱼 App 扫码'
    if (result.qr_data_url) {
      xianyuQr.value = { ...xianyuQr.value, qr_data_url: result.qr_data_url }
    }
    if (result.status === 'confirmed') {
      xianyuSession.value = result.session || await api.xianyuSession()
      await loadXianyuSessions()
      store.revenueSession = xianyuSession.value
      const ownerId = String(auth.state.user?.id || '')
      store.revenuePrices = store.revenuePrices.map(price => price.error
        && (!price.owner_admin_id || String(price.owner_admin_id) === ownerId)
        ? { ...price, query_checked_at: 0 } : price)
      store.revenueUpdatedAt = 0
      store.invalidateNavigationParts(['revenue'])
      store.persistBusinessSnapshot()
      xianyuMessage.value = xianyuSessionState(xianyuSession.value) === 'valid'
        ? `已登录闲鱼账号 ${xianyuSession.value.account_name || ''}`.trim()
        : '扫码已完成，等待平台验证登录状态'
      xianyuMessageType.value = 'info'
      clearXianyuPoll()
      setTimeout(() => {
        if (xianyuQr.value?.session_id === sessionId) closeXianyuQr()
      }, 900)
      return
    }
    if (['expired', 'cancelled', 'error'].includes(result.status)) {
      clearXianyuPoll()
      return
    }
    xianyuPollTimer = setTimeout(pollXianyuQr, 1200)
  } catch (error) {
    xianyuQrState.value = 'error'
    xianyuQrMessage.value = error.message || '扫码状态查询失败，请重新生成'
    clearXianyuPoll()
  }
}

async function startXianyuQr(trigger) {
  if (!canManageOwnXianyu(auth.state.user) || xianyuLoading.value) return
  if (trigger && !xianyuQr.value) {
    xianyuDrawerReturnFocus = trigger
    xianyuDrawerSide.value = drawerSideFromTrigger(xianyuDrawerReturnFocus)
  }
  if (inviteModalOpen.value) closeInviteDrawer(false)
  clearXianyuPoll()
  xianyuLoading.value = true
  xianyuMessage.value = ''
  try {
    xianyuQr.value = await api.xianyuQrGenerate()
    xianyuQrState.value = 'new'
    xianyuQrMessage.value = '等待闲鱼 App 扫码'
    xianyuPollTimer = setTimeout(pollXianyuQr, 600)
    nextTick(() => xianyuDrawerCloseButton.value?.focus())
  } catch (error) {
    xianyuMessage.value = error.message || String(error)
    xianyuMessageType.value = 'error'
  } finally {
    xianyuLoading.value = false
  }
}

function onManagementKeydown(event) {
  if (event.key !== 'Escape') return
  if (xianyuQr.value) closeXianyuQr()
  else if (inviteModalOpen.value) closeInviteDrawer()
}

function onManagementPointerdown(event) {
  if (xianyuQr.value && pointerIsOutsideDrawer(event, xianyuDrawer.value, xianyuDrawerReturnFocus)) {
    closeXianyuQr()
    return
  }
  if (inviteModalOpen.value && pointerIsOutsideDrawer(event, inviteDrawer.value, inviteDrawerReturnFocus)) {
    closeInviteDrawer()
  }
}

async function removeXianyuSession() {
  if (!canManageOwnXianyu(auth.state.user)) return
  if (!await confirmAction('移除当前代理的闲鱼登录状态？收益中心将停止刷新本人订单金额，已核对缓存会保留。', { title: '移除闲鱼登录', confirmText: '确认移除' })) return
  xianyuLoading.value = true
  try {
    await api.xianyuSessionDelete()
    xianyuSession.value = { connected: false, account_name: '', verified_at: 0 }
    await loadXianyuSessions()
    store.revenueSession = xianyuSession.value
    store.revenueUpdatedAt = 0
    store.invalidateNavigationParts(['revenue'])
    store.persistBusinessSnapshot()
    xianyuMessage.value = '已移除当前代理的闲鱼登录状态'
    xianyuMessageType.value = 'info'
  } catch (error) {
    xianyuMessage.value = error.message || String(error)
    xianyuMessageType.value = 'error'
  } finally {
    xianyuLoading.value = false
  }
}

function invalidateCatalogLookup() {
  catalogLookupResult.value = null
  catalogLookupError.value = ''
  catalogVerifiedProjectId.value = ''
  catalogForm.display_name = ''
}

async function queryCatalogProject() {
  const projectId = String(catalogForm.project_id || '').trim()
  if (catalogLookupLoading.value) return
  if (!/^\d+$/.test(projectId) || Number(projectId) <= 0) {
    catalogLookupError.value = isCppBusiness.value ? '请输入有效的 CPP 活动 ID' : '请输入有效的数字项目 ID'
    return
  }
  catalogLookupLoading.value = true
  catalogLookupResult.value = null
  catalogLookupError.value = ''
  catalogVerifiedProjectId.value = ''
  catalogForm.display_name = ''
  setCatalogMessage('')
  try {
    const result = business.value === 'cpp'
      ? await api.cppEventInfo(projectId)
      : await api.bilibiliEventInfo(Number(projectId))
    if (result.error) throw new Error(result.error)
    if (!String(result.name || '').trim()) throw new Error(`没有读取到对应${isCppBusiness.value ? '活动名' : '票名'}，请检查${isCppBusiness.value ? '活动 ID' : '项目 ID'}`)
    catalogLookupResult.value = result
    catalogVerifiedProjectId.value = projectId
    await nextTick()
    catalogDisplayNameInput.value?.focus()
  } catch (error) {
    catalogLookupError.value = error.message || `票务查询失败，请检查${isCppBusiness.value ? '活动 ID' : '项目 ID'}后重试`
  } finally {
    catalogLookupLoading.value = false
  }
}

async function createCatalogItem() {
  if (
    !managementCanEdit.value
    || !catalogForm.display_name
    || !catalogLookupResult.value
    || catalogVerifiedProjectId.value !== String(catalogForm.project_id)
    || catalogSaving.value
  ) return
  catalogSaving.value = true
  setCatalogMessage('')
  try {
    const create = isCppBusiness.value ? api.cppTicketCatalogCreate : api.adminTicketCatalogCreate
    const created = await create({
      display_name: catalogForm.display_name,
      project_id: isCppBusiness.value
        ? String(catalogForm.project_id)
        : Number(catalogForm.project_id),
    })
    catalogTickets.value.push(created)
    updateCatalogCache()
    catalogForm.display_name = ''
    catalogForm.project_id = ''
    catalogLookupResult.value = null
    catalogVerifiedProjectId.value = ''
    setCatalogMessage(`已将“${created.display_name}”添加到用户端`)
  } catch (error) {
    setCatalogMessage(error.message || String(error), 'error')
  } finally {
    catalogSaving.value = false
  }
}

function startRename(ticket) {
  editingProjectId.value = ticket.project_id
  renameDraft.value = ticket.display_name
  setCatalogMessage('')
}

function cancelRename() {
  editingProjectId.value = null
  renameDraft.value = ''
}

async function saveRename(ticket) {
  if (!managementCanEdit.value || !renameDraft.value || catalogSaving.value) return
  catalogSaving.value = true
  try {
    const rename = isCppBusiness.value ? api.cppTicketCatalogRename : api.adminTicketCatalogRename
    const renamed = await rename(ticket.project_id, renameDraft.value)
    catalogTickets.value = catalogTickets.value.map(item => item.project_id === renamed.project_id ? renamed : item)
    updateCatalogCache()
    cancelRename()
    setCatalogMessage(`已更新票务名称为“${renamed.display_name}”`)
  } catch (error) {
    setCatalogMessage(error.message || String(error), 'error')
  } finally {
    catalogSaving.value = false
  }
}

async function deleteCatalogItem(ticket) {
  if (!managementCanEdit.value) return
  if (!await confirmAction(`从用户端移除票务“${ticket.display_name}”？已提交的抢票申请不会受影响。`, { title: '移除票务', confirmText: '确认移除' })) return
  catalogSaving.value = true
  try {
    const remove = isCppBusiness.value ? api.cppTicketCatalogDelete : api.adminTicketCatalogDelete
    await remove(ticket.project_id)
    catalogTickets.value = catalogTickets.value.filter(item => item.project_id !== ticket.project_id)
    updateCatalogCache()
    if (editingProjectId.value === ticket.project_id) cancelRename()
    setCatalogMessage(`已从用户端移除“${ticket.display_name}”`)
  } catch (error) {
    setCatalogMessage(error.message || String(error), 'error')
  } finally {
    catalogSaving.value = false
  }
}

async function updateUser(user, changes, success) {
  if (!managementCanEdit.value) return false
  savingId.value = user.id
  try {
    await api.adminUserUpdate(user.id, changes)
    // PATCH 只返回目标账号本身；重新读取列表才能同步直属上级、邀请人和邀请码等关联字段。
    await loadUsers()
    setMessage(success)
    return true
  } catch (error) {
    setMessage(error.message, 'error')
    return false
  } finally {
    savingId.value = null
  }
}

async function saveRole(target = selectedUser.value) {
  if (!target || !roleDraft.value || !roleChanged.value) return
  let role = 'admin'
  let parentAdminId = null
  let label = '一级代理'
  if (roleDraft.value === 'super_admin') {
    role = 'super_admin'
    label = '超级管理员'
  } else if (roleDraft.value.startsWith('parent:')) {
    parentAdminId = Number(roleDraft.value.slice('parent:'.length))
    const parent = users.value.find(user => user.id === parentAdminId)
    label = `二级代理（直属 ${parent?.username || '指定一级代理'}）`
  }
  await updateUser(
    target,
    { role, parent_admin_id: parentAdminId },
    `已将 ${target.username} 调整为${label}`,
  )
}

async function toggleActive(user) {
  const nextActive = !user.active
  const action = nextActive ? '恢复' : '停用'
  if (!nextActive && !await confirmAction(`确定停用代理“${user.username}”吗？该账号的全部登录会话会立即失效。`, { title: '停用代理', confirmText: '确认停用' })) return
  await updateUser(user, { active: nextActive }, `已${action} ${user.username}`)
}

async function deleteUser(user) {
  if (!managementCanEdit.value) return
  if (!await confirmAction(`确定永久删除代理“${user.username}”吗？该操作无法撤销，账号的全部登录会话也会立即失效。`, { title: '永久删除代理', confirmText: '永久删除' })) return
  savingId.value = user.id
  try {
    await api.adminUserDelete(user.id)
    users.value = users.value.filter(item => item.id !== user.id)
    store.managementUsers = [...users.value]
    store.adminUsers = store.adminUsers.filter(item => String(item.id) !== String(user.id))
    store.invalidateNavigationParts(['management', 'adminUsers', 'cpp'])
    store.persistBusinessSnapshot()
    ensureSelectedUser()
    if (selectedUser.value) selectUser(selectedUser.value)
    setMessage(`已删除 ${user.username}`)
  } catch (error) {
    setMessage(error.message, 'error')
  } finally {
    savingId.value = null
  }
}

onMounted(async () => {
  if (store.managementLoaded) hydrateManagementCache()
  if (!store.managementLoaded) {
    try {
      await store.ensureNavigationParts(['management'])
    } catch {
      // 合并首屏失败时继续使用原有分步降级路径。
    }
    if (store.managementLoaded) hydrateManagementCache()
    else await refreshAll({ force: false })
  }

})
onActivated(() => {
  managementActive = true
  if (managementSection.value === 'xianyu') void verifyXianyuSessions()
  document.addEventListener('keydown', onManagementKeydown)
  document.addEventListener('pointerdown', onManagementPointerdown, true)
})
onDeactivated(() => {
  managementActive = false
  document.removeEventListener('keydown', onManagementKeydown)
  document.removeEventListener('pointerdown', onManagementPointerdown, true)
  clearXianyuPoll()
})
onBeforeUnmount(() => {
  managementActive = false
  document.removeEventListener('keydown', onManagementKeydown)
  document.removeEventListener('pointerdown', onManagementPointerdown, true)
  clearXianyuPoll()
  if (messageTimer) clearTimeout(messageTimer)
})
</script>

<style scoped>
.summary-card { display: grid; gap: 3px; padding: 17px 19px; }
.summary-card span, .summary-card small { color: var(--muted); font-size: 12px; }
.summary-card strong { color: var(--blue); font-size: 29px; line-height: 1.15; }
.summary-card.violet strong { color: var(--violet); }
.summary-card.teal strong { color: var(--teal); }
.admin-search {
  width: min(300px, 100%);
  min-height: 40px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 8px 0 12px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: #fff;
}
.admin-search svg { flex: 0 0 auto; width: 18px; height: 18px; fill: none; stroke: var(--subtle); stroke-width: 1.8; }
.admin-search input { min-width: 0; width: 100%; height: 38px; padding: 0; border: 0; outline: 0; font-size: 12px; }
.identity { display: flex; align-items: center; gap: 10px; }
.identity > i {
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  border-radius: 10px;
  background: var(--soft-blue);
  color: var(--blue);
  font-style: normal;
  font-weight: 800;
}
.identity b, .identity small { display: block; }
.identity small { color: var(--subtle); font-size: 11px; }
.role-chip {
  display: inline-flex;
  padding: 4px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 800;
}
.role-chip.admin { color: var(--blue); background: rgba(36, 87, 214, .1); }
.role-chip.level-2 { color: var(--teal); background: rgba(15, 159, 154, .1); }
.role-chip.super_admin { color: var(--violet); background: rgba(112, 87, 232, .12); }
.code-chip {
  display: inline-flex;
  padding: 4px 8px;
  border-radius: 999px;
  color: var(--muted);
  background: rgba(107,114,128,.1);
  font-size: 11px;
  font-weight: 800;
  white-space: nowrap;
}
.code-chip.enabled { color: var(--teal); background: rgba(15,159,154,.1); }
.management-message {
  margin-bottom: 12px;
  padding: 8px 10px;
  border-radius: 9px;
  background: var(--soft-blue);
  color: var(--blue);
  font-size: 12px;
}
.management-message.error { background: rgba(169, 70, 117, .08); color: var(--danger); }
.xianyu-card { padding: 20px; }
.xianyu-status {
  min-height: 28px;
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  color: #a56609;
  background: rgba(210,138,19,.1);
  font-size: 11px;
  font-weight: 800;
}
.xianyu-status.valid { color: var(--teal); background: rgba(15,159,154,.1); }
.xianyu-status.expired { color: var(--danger); background: rgba(169,70,117,.1); }
.xianyu-account {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr) auto;
  align-items: center;
  gap: 13px;
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: 15px;
  background: rgba(238,245,255,.46);
}
.xianyu-logo {
  width: 52px;
  height: 52px;
  display: grid;
  place-items: center;
  border-radius: 15px;
  color: var(--blue);
  background: var(--soft-blue);
}
.xianyu-logo svg { width: 27px; }
.xianyu-account-copy strong { color: var(--ink); font-size: 15px; }
.xianyu-account-copy p { margin-top: 2px; color: var(--muted); font-size: 12px; }
.xianyu-account-copy small { display: block; margin-top: 4px; color: var(--subtle); font-size: 11px; }
.xianyu-actions { display: flex; gap: 8px; }
.xianyu-remove { color: var(--danger); }
.xianyu-message { margin: 11px 0 0; }
.management-utility-drawer { position: fixed; top: 76px; right: 12px; bottom: 12px; z-index: 72; width: min(460px,calc(100vw - 24px)); min-height: 0; display: grid; grid-template-rows: auto minmax(0,1fr) auto; overflow: hidden; border: 1px solid rgba(191,205,231,.86); border-radius: 20px; background: rgba(255,255,255,.98); box-shadow: 0 24px 64px rgba(17,26,43,.22),0 4px 18px rgba(36,87,214,.08); }
.management-utility-drawer.side-left { right: auto; left: 12px; }
.management-drawer-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding: 19px 20px 16px; border-bottom: 1px solid var(--line-soft); background: linear-gradient(135deg,rgba(255,255,255,.99),rgba(238,245,255,.94)); }
.management-drawer-head h2 { margin: 2px 0 0; color: var(--ink); font-size: 20px; line-height: 1.3; }
.management-drawer-head > div > span { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; line-height: 1.5; }
.management-drawer-body { min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 20px 22px; scrollbar-gutter: stable; }
.management-drawer-actions { display: flex; justify-content: flex-end; gap: 8px; padding: 14px 20px; border-top: 1px solid var(--line-soft); background: rgba(255,255,255,.98); }
.management-drawer-actions .btn { min-height: 44px; }
.drawer-close { display: grid; flex: 0 0 auto; place-items: center; width: 44px; height: 44px; padding: 0; border: 1px solid var(--border); border-radius: 12px; color: var(--muted); background: #fff; cursor: pointer; transition: color .18s ease,border-color .18s ease,background .18s ease; }
.drawer-close:hover:not(:disabled) { border-color: rgba(36,87,214,.3); color: var(--blue); background: var(--soft-blue); }
.drawer-close:focus-visible { outline: 3px solid rgba(36,87,214,.22); outline-offset: 2px; }
.drawer-close:disabled { opacity: .45; cursor: wait; }
.drawer-close svg { width: 19px; height: 19px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.management-drawer-enter-active,.management-drawer-leave-active { transition: transform .22s ease,opacity .18s ease; }
.management-drawer-enter-from,.management-drawer-leave-to { transform: translateX(28px); opacity: 0; }
.management-utility-drawer.side-left.management-drawer-enter-from,.management-utility-drawer.side-left.management-drawer-leave-to { transform: translateX(-28px); }
.xianyu-qr-body { display: grid; align-content: center; }
.xianyu-qr-box {
  width: 250px;
  height: 250px;
  display: grid;
  place-items: center;
  margin: 0 auto;
  border: 1px solid var(--border);
  border-radius: 18px;
  background: #fff;
}
.xianyu-qr-box img { display: block; max-width: 224px; }
.xianyu-qr-state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 42px;
  margin: 12px 0;
  border-radius: 10px;
  color: var(--blue);
  background: var(--soft-blue);
  font-size: 12px;
  font-weight: 700;
}
.xianyu-qr-state.success { color: var(--teal); background: rgba(15,159,154,.1); }
.xianyu-qr-state.error { color: var(--danger); background: rgba(169,70,117,.08); }
.xianyu-qr-dot { width: 7px; height: 7px; border-radius: 50%; background: currentColor; box-shadow: 0 0 8px currentColor; }
.ticket-catalog-card { padding: 20px; }
.catalog-count {
  min-height: 28px;
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  color: var(--violet);
  background: rgba(112, 87, 232, .12);
  font-size: 12px;
  font-weight: 800;
  white-space: nowrap;
}
.catalog-workflow {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.catalog-step {
  min-width: 0;
  padding: 15px;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: rgba(238, 245, 255, .52);
  transition: opacity var(--transition), border-color var(--transition), background var(--transition);
}
.catalog-step.pending { opacity: .62; background: rgba(247, 249, 252, .72); }
.catalog-step-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin-bottom: 13px;
}
.catalog-step-number {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  border-radius: 9px;
  color: #fff;
  background: linear-gradient(135deg, var(--blue), var(--violet));
  font-size: 12px;
  font-weight: 850;
}
.catalog-step-head h3 { color: var(--ink); font-size: 15px; }
.catalog-step-head p { margin-top: 2px; color: var(--muted); font-size: 12px; }
.catalog-query-line,
.catalog-display-line {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: end;
  gap: 9px;
}
.catalog-query-line label,
.catalog-display-line label,
.catalog-rename-field {
  min-width: 0;
  display: grid;
  gap: 6px;
}
.catalog-query-line label > span,
.catalog-display-line label > span,
.catalog-rename-field > span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 760;
}
.catalog-query-line input,
.catalog-display-line input,
.catalog-rename-field input {
  width: 100%;
  min-height: 44px;
  padding: 8px 11px;
}
.catalog-query,
.catalog-add { min-height: 44px; white-space: nowrap; }
.catalog-inline-error {
  margin: 8px 0 0;
  color: var(--danger);
  font-size: 12px;
  font-weight: 650;
}
.catalog-lookup-result {
  min-width: 0;
  display: grid;
  grid-template-columns: 40px minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  margin-top: 11px;
  padding: 11px;
  border: 1px solid rgba(15, 159, 154, .2);
  border-radius: 13px;
  background: rgba(234, 249, 248, .74);
}
.catalog-ticket-icon {
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  border-radius: 12px;
  color: var(--teal);
  background: rgba(15, 159, 154, .1);
}
.catalog-ticket-icon svg {
  width: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}
.catalog-lookup-result small,
.catalog-lookup-result strong,
.catalog-lookup-result p { display: block; overflow-wrap: anywhere; }
.catalog-lookup-result small { color: var(--muted); font-size: 11px; font-weight: 700; }
.catalog-lookup-result strong { margin-top: 1px; color: var(--ink); font-size: 14px; }
.catalog-lookup-result p { margin-top: 2px; color: var(--muted); font-size: 11px; }
.catalog-lookup-result mark {
  padding: 4px 8px;
  border-radius: 999px;
  color: var(--teal);
  background: rgba(15, 159, 154, .11);
  font-size: 11px;
  font-weight: 800;
  white-space: nowrap;
}
.catalog-message { margin: 12px 0 0; }
.catalog-list {
  display: grid;
  gap: 9px;
  margin-top: 14px;
}
.catalog-row {
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  padding: 12px 14px;
  border: 1px solid var(--line-soft);
  border-radius: 13px;
  background: rgba(255, 255, 255, .72);
}
.catalog-identity {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 11px;
}
.catalog-identity > i {
  width: 40px;
  height: 40px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  border-radius: 12px;
  color: var(--violet);
  background: var(--soft-violet);
}
.catalog-identity svg {
  width: 22px;
  fill: none;
  stroke: currentColor;
  stroke-width: 1.8;
}
.catalog-identity h3 {
  overflow-wrap: anywhere;
  color: var(--ink);
  font-size: 15px;
}
.catalog-identity p {
  margin-top: 2px;
  color: var(--muted);
  font-size: 12px;
}
.catalog-rename-field { width: min(440px, 54vw); }
.catalog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 7px;
  flex: 0 0 auto;
}
.catalog-actions .btn { min-height: 44px; touch-action: manipulation; }
.catalog-delete {
  color: var(--danger);
  border-color: rgba(169, 70, 117, .24);
  background: rgba(169, 70, 117, .05);
}
.catalog-empty {
  padding: 28px 16px 10px;
  color: var(--muted);
  text-align: center;
  font-size: 13px;
}
.catalog-empty b { display: block; margin-bottom: 3px; color: var(--ink); font-size: 14px; }
.catalog-empty p { color: var(--muted); }
@media (max-width: 760px) {
  .admin-search { width: 100%; }
  .xianyu-account { grid-template-columns: 44px minmax(0, 1fr); }
  .xianyu-logo { width: 44px; height: 44px; }
  .xianyu-actions { grid-column: 1 / -1; flex-wrap: wrap; }
  .xianyu-actions .btn { flex: 1 1 130px; min-height: 44px; }
  .xianyu-qr-box { width: min(250px, 100%); height: auto; aspect-ratio: 1; }
  .catalog-workflow { grid-template-columns: 1fr; }
  .catalog-query-line, .catalog-display-line { grid-template-columns: 1fr; }
  .catalog-query, .catalog-add { width: 100%; }
  .catalog-row { align-items: stretch; flex-direction: column; }
  .catalog-actions { justify-content: flex-start; }
  .catalog-rename-field { width: 100%; }
}
</style>

<style scoped>
/* 方案 A：左侧分区、中间代理目录、右侧代理详情。 */
.directory-layout {
  min-width: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 320px;
  align-items: start;
  gap: 14px;
}

.manager-list,
.manager-detail {
  min-width: 0;
  margin: 0;
  overflow: hidden;
  border-color: rgba(36, 87, 214, .1);
  box-shadow: 0 12px 32px rgba(33, 68, 135, .06);
}

.manager-list { padding: 0; }
.manager-list-toolbar {
  padding: 12px 20px;
  border-bottom: 1px solid var(--line-soft);
}
.manager-list-toolbar .admin-search { width: 100%; min-width: 0; }
.add-agent-button { min-width: 104px; min-height: 40px; }
.add-agent-button svg { width: 16px; fill: none; stroke: currentColor; stroke-linecap: round; stroke-width: 1.9; }

.manager-list-body { display: grid; }
.manager-row {
  width: 100%;
  min-width: 0;
  min-height: 77px;
  display: grid;
  grid-template-columns: minmax(165px, 1.12fr) minmax(92px, .62fr) 76px minmax(150px, .9fr) 16px;
  align-items: center;
  gap: 10px;
  padding: 10px 14px 10px 17px;
  border: 0;
  border-bottom: 1px solid var(--line-soft);
  color: var(--ink);
  background: #fff;
  text-align: left;
  transition: background .16s ease, box-shadow .16s ease;
}

.manager-row:last-child { border-bottom: 0; }
.manager-row:hover { background: #f8faff; }
.manager-row.active { background: #f4f8ff; box-shadow: inset 3px 0 0 var(--blue); }
.manager-identity { min-width: 0; }
.manager-identity > i {
  width: 38px;
  height: 38px;
  color: #fff;
  box-shadow: none;
}
.manager-identity > span { min-width: 0; }
.manager-identity b,
.manager-identity small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.manager-identity b { font-size: 13px; }
.manager-identity small { font-size: 12px; }
.manager-metric { min-width: 0; display: grid; gap: 3px; }
.manager-metric small { color: var(--subtle); font-size: 12px; }
.manager-metric b { overflow: hidden; font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }
.manager-code-metric code {
  min-width: 0;
  display: block;
  padding: 6px 8px;
  overflow: hidden;
  border: 1px solid rgba(36, 87, 214, .16);
  border-radius: 7px;
  color: var(--ink);
  background: var(--soft-blue);
  font-family: inherit;
  font-size: 12px;
  font-weight: 750;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.manager-row-arrow { width: 16px; fill: none; stroke: var(--subtle); stroke-linecap: round; stroke-linejoin: round; stroke-width: 1.8; }

.manager-detail {
  position: sticky;
  top: 74px;
}

.detail-profile {
  padding: 14px 16px;
  border-bottom: 1px solid var(--line-soft);
  background: linear-gradient(145deg, #f2f7ff 0%, #fff 84%);
}

.detail-profile-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; }
.detail-profile-identity { min-width: 0; }
.detail-profile h2 { margin: 0 0 2px; font-size: 18px; line-height: 1.3; }
.detail-profile-identity p { margin: 0; overflow-wrap: anywhere; color: var(--muted); font-size: 12px; line-height: 1.5; }
.detail-profile-head .role-chip { flex: 0 0 auto; }
.detail-meta { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 10px; }
.detail-meta > div { min-width: 0; min-height: 48px; padding: 7px 8px; border: 1px solid var(--border); border-radius: 9px; background: rgba(255, 255, 255, .82); }
.detail-meta small { display: block; color: var(--subtle); font-size: 12px; }
.detail-meta strong { display: block; margin-top: 2px; overflow-wrap: anywhere; font-size: 12px; line-height: 1.35; }
.detail-presence .presence-live { display: flex; align-items: center; gap: 5px; color: var(--teal); }
.presence-live i { width: 7px; height: 7px; flex: 0 0 auto; border-radius: 50%; background: currentColor; box-shadow: 0 0 0 3px rgba(15, 159, 154, .1); }
.detail-presence .presence-recent { display: flex; flex-wrap: wrap; gap: 3px 5px; }
.presence-recent span { color: var(--muted); font-weight: 650; }

.detail-section { padding: 11px 14px; border-bottom: 1px solid var(--line-soft); }
.detail-section-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 6px; }
.detail-section-head h3 { margin: 0; font-size: 13px; }
.detail-code-line { min-width: 0; display: flex; align-items: center; gap: 7px; }
.detail-code-line > code,
.detail-code-line > span {
  min-width: 0;
  min-height: 36px;
  display: flex;
  align-items: center;
  flex: 1;
  padding: 7px 9px;
  overflow-wrap: anywhere;
  border: 1px solid rgba(36, 87, 214, .17);
  border-radius: 8px;
  color: var(--ink);
  background: var(--soft-blue);
  font-family: inherit;
  font-size: 12px;
  font-weight: 750;
}
.detail-icon-button {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  padding: 0;
  border: 1px solid var(--border);
  border-radius: 9px;
  color: var(--muted);
  background: #fff;
}
.detail-icon-button:hover:where(:not(:disabled)) { color: var(--blue); background: var(--soft-blue); }
.detail-icon-button svg { width: 17px; fill: none; stroke: currentColor; stroke-linecap: round; stroke-linejoin: round; stroke-width: 1.8; }
.detail-readonly { margin: 9px 0 0; color: var(--muted); font-size: 12px; }
.detail-actions { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.detail-actions .btn { min-height: 36px; font-size: 12px; }
.detail-actions .detail-delete { grid-column: 1 / -1; }
.detail-footer-note { margin: 0; padding: 10px 16px; color: var(--muted); background: #fafcff; font-size: 12px; text-align: center; }

.invite-agent-code { display: grid; gap: 6px; margin-top: 17px; padding: 14px; border: 1px solid rgba(36, 87, 214, .16); border-radius: 12px; background: var(--soft-blue); }
.invite-agent-code small { color: var(--muted); font-size: 12px; }
.invite-agent-code code { color: var(--blue); font-family: inherit; font-size: 24px; font-weight: 850; letter-spacing: .12em; }
.invite-agent-steps { display: grid; gap: 7px; margin: 15px 0 0; padding-left: 21px; color: var(--muted); font-size: 13px; line-height: 1.55; }

@media (max-width: 1180px) {
  .directory-layout { grid-template-columns: minmax(0, 1fr) 300px; }
  .manager-row { grid-template-columns: minmax(150px, 1fr) minmax(86px, .55fr) 70px minmax(130px, .8fr) 16px; gap: 8px; padding-inline: 13px; }
}

@media (max-width: 980px) {
  .ledger-list { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .directory-layout { grid-template-columns: minmax(0, 1fr) 300px; }
  .manager-row { grid-template-columns: minmax(145px, 1fr) 90px minmax(125px, .8fr) 16px; }
  .manager-row > :nth-child(3) { display: none; }
}

@media (max-width: 760px) {
  .ledger-list { grid-template-columns: 1fr; }
  .directory-layout { grid-template-columns: 1fr; }
  .manager-detail { position: static; }
  .manager-list-toolbar { padding-inline: 16px; }
  .add-agent-button { width: 100%; }
  .manager-row { grid-template-columns: minmax(0, 1fr) 92px 16px; min-height: 72px; }
  .manager-row > :nth-child(2),
  .manager-row > :nth-child(3) { display: none; }
  .manager-row .manager-code-metric { display: grid; }
  .detail-icon-button { width: 44px; height: 44px; }
  .detail-code-line > code,
  .detail-code-line > span { min-height: 44px; }
}

@media (max-width: 430px) {
  .manager-row { grid-template-columns: minmax(0, 1fr) 16px; }
  .manager-row .manager-code-metric { display: none; }
  .detail-meta { grid-template-columns: 1fr; }
  .detail-code-line { align-items: stretch; flex-wrap: wrap; }
  .detail-code-line > code,
  .detail-code-line > span { flex-basis: calc(100% - 51px); }
}
</style>

<style scoped>
.management-page {
  min-width: 0;
  color: var(--ink);
  font-size: 14px;
}

.management-page button { cursor: pointer; touch-action: manipulation; }
.management-page button:disabled { cursor: not-allowed; }
.management-page button:focus-visible,
.management-page input:focus-visible,
.management-page .ui-select:focus-within {
  outline: 3px solid rgba(36, 87, 214, .2);
  outline-offset: 2px;
}









.perspective-switcher {
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 3px;
  border: 1px solid rgba(36, 87, 214, .14);
  border-radius: 12px;
  background: rgba(255, 255, 255, .84);
  box-shadow: 0 8px 22px rgba(32, 54, 86, .06);
}

.perspective-switcher > span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 750;
  white-space: nowrap;
}

.perspective-switcher > div {
  display: flex;
  align-items: center;
  gap: 3px;
  padding: 0;
  border-radius: 9px;
  background: var(--soft-blue);
}

.perspective-switcher button {
  min-height: 36px;
  padding: 0 10px;
  border: 0;
  border-radius: 7px;
  color: var(--muted);
  background: transparent;
  font: inherit;
  font-size: 12px;
  font-weight: 750;
  transition: color var(--transition), background var(--transition), box-shadow var(--transition);
}

.perspective-switcher button:active { background: rgba(255, 255, 255, .72); }

.perspective-switcher button.active {
  color: var(--blue);
  background: #fff;
  box-shadow: 0 4px 12px rgba(36, 87, 214, .12);
}




.spinning { animation: management-spin .8s linear infinite; }

@keyframes management-spin { to { transform: rotate(360deg); } }

.management-workspace > .card,
.management-main > .card {
  margin: 0;
}

.management-workspace {
  display: grid;
  grid-template-columns: 238px minmax(0, 1fr);
  align-items: start;
  gap: 14px;
}

.management-ledger {
  position: sticky;
  top: 74px;
  padding: 10px;
  border-color: rgba(36, 87, 214, .1);
  box-shadow: 0 12px 32px rgba(33, 68, 135, .06);
}

.ledger-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 9px 12px;
}

.ledger-head h2 { margin: 0; font-size: 14px; }
.ledger-head span {
  min-width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  border-radius: 8px;
  color: var(--blue);
  background: var(--soft-blue);
  font-size: 12px;
  font-weight: 800;
}

.ledger-list { display: grid; gap: 5px; }
.ledger-list button {
  width: 100%;
  min-height: 67px;
  display: grid;
  grid-template-columns: 36px minmax(0, 1fr) 15px;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border: 1px solid transparent;
  border-radius: 12px;
  color: var(--ink);
  background: transparent;
  text-align: left;
  transition: background .16s ease, border-color .16s ease, transform .16s ease;
}

.ledger-list button:hover { border-color: rgba(36, 87, 214, .13); background: rgba(238, 245, 255, .6); }
.ledger-list button.active { border-color: rgba(36, 87, 214, .13); background: var(--soft-blue); }
.ledger-list button:active { transform: translateY(1px); }
.ledger-icon {
  width: 36px;
  height: 36px;
  display: grid;
  place-items: center;
  border-radius: 10px;
  color: var(--blue);
  background: #fff;
  box-shadow: 0 4px 12px rgba(36, 87, 214, .08);
}
.ledger-icon svg,
.ledger-arrow {
  width: 18px;
  fill: none;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.8;
}
.ledger-arrow { width: 15px; color: var(--subtle); }
.ledger-copy { min-width: 0; display: grid; gap: 3px; }
.ledger-copy strong { font-size: 13px; }
.ledger-copy small { overflow: hidden; color: var(--muted); font-size: 12px; text-overflow: ellipsis; white-space: nowrap; }

.management-main { min-width: 0; display: grid; gap: 14px; }
.management-main > .management-message { margin: 0; }

.summary-card {
  min-width: 0;
  min-height: 115px;
  align-content: center;
  gap: 4px;
  padding: 17px 18px;
  border: 1px solid rgba(36, 87, 214, .1);
  border-radius: 15px;
  background: #fff;
  box-shadow: 0 9px 26px rgba(33, 68, 135, .055);
}
.summary-card span,
.summary-card small { font-size: 12px; line-height: 1.45; }
.summary-card strong { font-size: 28px; line-height: 1.1; letter-spacing: -.025em; }

.xianyu-card,
.ticket-catalog-card {
  min-width: 0;
  padding: 0;
  overflow: hidden;
  border-color: rgba(36, 87, 214, .1);
  box-shadow: 0 12px 32px rgba(33, 68, 135, .06);
}
.admin-search { flex: 0 1 300px; min-width: 210px; }
.admin-search input { min-width: 0; font-size: 12px; }

.identity { min-width: 0; }
.identity > span { min-width: 0; }
.identity b,
.identity small { overflow-wrap: anywhere; }
.identity b { font-size: 13px; line-height: 1.45; }
.identity small { font-size: 12px; line-height: 1.45; }
.role-chip,
.code-chip,
.xianyu-status { font-size: 12px; font-weight: var(--font-medium); }


.xianyu-directory-summary {
  min-width: 104px;
  display: inline-flex;
  align-items: baseline;
  justify-content: center;
  gap: 3px;
  padding: 7px 11px;
  border-radius: 10px;
  color: var(--teal);
  background: rgba(15, 159, 154, .08);
  white-space: nowrap;
}
.xianyu-directory-summary strong { font-size: 18px; line-height: 1; }
.xianyu-directory-summary span { font-size: 12px; font-weight: 750; }
.xianyu-directory { display: grid; gap: 0; padding: 0; }
.xianyu-account {
  min-height: 68px;
  /* 操作列统一预留宽度，避免只有本人行有按钮时验证信息错位。 */
  grid-template-columns: 36px minmax(0, 1fr) minmax(205px, .72fr) 184px;
  gap: 12px;
  padding: 10px 16px;
  border: 0;
  border-bottom: 1px solid var(--line-soft);
  border-radius: 0;
  background: #fff;
}
.xianyu-account:last-child { border-bottom: 0; }
.xianyu-account:hover { background: rgba(238, 245, 255, .34); }
.xianyu-logo { width: 36px; height: 36px; border-radius: 10px; }
.xianyu-logo svg { width: 20px; fill: none; stroke: currentColor; stroke-linecap: round; stroke-linejoin: round; stroke-width: 1.7; }
.xianyu-account-copy { min-width: 0; display: grid; gap: 3px; }
.xianyu-account-title { min-width: 0; display: flex; align-items: baseline; gap: 7px; }
.xianyu-account-title strong,
.xianyu-account-title span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.xianyu-account-title strong { flex: 0 1 auto; color: var(--ink); font-size: 14px; }
.xianyu-account-title span { min-width: 0; color: var(--muted); font-size: 12px; font-weight: 650; }
.xianyu-account-copy p { margin: 0; font-size: 12px; line-height: 1.45; }
.xianyu-account-state { min-width: 0; display: flex; align-items: center; gap: 9px; }
.xianyu-account-state small { overflow: hidden; color: var(--subtle); font-size: 12px; line-height: 1.45; text-overflow: ellipsis; white-space: nowrap; }
.xianyu-actions { flex-wrap: wrap; justify-content: flex-end; }
.xianyu-actions .btn { min-height: 44px; padding-inline: 14px; font-size: 12px; }
.xianyu-message { margin: 0 20px 18px; }

.ticket-catalog-card > .catalog-workflow,
.ticket-catalog-card > .catalog-message,
.ticket-catalog-card > .catalog-list,
.ticket-catalog-card > .catalog-empty { margin-inline: 20px; }
.catalog-count { font-size: 12px; }
.catalog-workflow { gap: 12px; }
.catalog-step { padding: 16px; }
.catalog-step-head h3,
.catalog-identity h3 { font-size: 14px; }
.catalog-step-head p,
.catalog-identity p,
.catalog-empty,
.catalog-empty p { font-size: 12px; line-height: 1.55; }
.catalog-query-line label > span,
.catalog-display-line label > span,
.catalog-rename-field > span { font-size: 12px; }
.catalog-query-line input,
.catalog-display-line input,
.catalog-rename-field input { min-height: 40px; font-size: 13px; }
.catalog-query,
.catalog-add { min-height: 40px; font-size: 13px; }
.catalog-lookup-result small,
.catalog-lookup-result p,
.catalog-inline-error { font-size: 12px; }
.catalog-lookup-result strong { font-size: 14px; }
.catalog-list { margin-bottom: 20px; }
.catalog-row { min-height: 74px; padding: 13px 14px; }
.catalog-actions { flex-wrap: wrap; }
.catalog-actions .btn { min-height: 34px; font-size: 12px; }

.management-message { font-size: 13px; line-height: 1.5; }
.empty { margin: 0; padding: 24px 20px; color: var(--muted); font-size: 13px; text-align: center; }

.xianyu-qr-state { font-size: 13px; }

@media (max-width: 1180px) {
  .management-workspace { grid-template-columns: 210px minmax(0, 1fr); }
}

@media (max-width: 920px) {
  .management-workspace { grid-template-columns: 1fr; }
  .management-ledger { position: static; }
  .ledger-list { grid-template-columns: repeat(3, minmax(0, 1fr)); }
  .ledger-list button { min-height: 76px; grid-template-columns: 32px minmax(0, 1fr); }
  .ledger-icon { width: 32px; height: 32px; }
  .ledger-arrow { display: none; }
}

@media (max-width: 720px) {
  .perspective-switcher { min-height: 52px; justify-content: space-between; }
  .perspective-switcher > div { flex: 1; }
  .perspective-switcher button { min-height: 44px; flex: 1; }
  .management-workspace,
  .management-main { gap: 10px; }
  .management-ledger { padding: 8px; }
  .ledger-head { display: none; }
  .ledger-list { grid-template-columns: 1fr; }
  .ledger-list button { min-height: 64px; }
  .ledger-copy small { white-space: normal; }
  .summary-card { min-height: 100px; padding: 14px; }
  .summary-card strong { font-size: 24px; }
  .admin-search { width: 100%; min-width: 0; flex-basis: auto; }
  .xianyu-directory-summary { align-self: flex-start; }
  .xianyu-directory { padding: 0; }
  .xianyu-account { min-height: 0; grid-template-columns: 36px minmax(0, 1fr); gap: 8px 11px; padding: 12px 14px; align-items: start; }
  .xianyu-account .xianyu-logo { width: 36px; height: 36px; }
  .xianyu-account-state { grid-column: 2; flex-wrap: wrap; gap: 7px; }
  .xianyu-account .xianyu-actions { grid-column: 2; justify-self: start; }
  .xianyu-account .xianyu-actions { width: 100%; justify-content: flex-start; }
  .ticket-catalog-card > .catalog-workflow,
  .ticket-catalog-card > .catalog-message,
  .ticket-catalog-card > .catalog-list,
  .ticket-catalog-card > .catalog-empty { margin-inline: 14px; }
  .catalog-workflow { grid-template-columns: 1fr; }
  .catalog-query-line,
  .catalog-display-line { grid-template-columns: 1fr; }
  .catalog-row { align-items: stretch; flex-direction: column; gap: 12px; }
  .catalog-actions { justify-content: flex-start; }
  .xianyu-actions .btn,
.catalog-query,
.catalog-add,
.catalog-actions .btn { min-height: 44px; }
  .xianyu-qr-box { width: min(250px, 100%); height: auto; aspect-ratio: 1; }
  .xianyu-qr-box img { width: 90%; height: auto; }
}

@media (max-width: 420px) {
  .ledger-list { gap: 4px; }
  .ledger-list button { min-height: 60px; padding: 8px; }
  .ledger-icon { display: none; }
  .ledger-list button { grid-template-columns: 1fr; }
  .xianyu-account-title { align-items: flex-start; flex-direction: column; gap: 1px; }
  .xianyu-account-state,
  .xianyu-account .xianyu-actions { grid-column: 2; justify-self: start; }
}

@media (max-width: 720px) {
  .management-utility-drawer,.management-utility-drawer.side-left { top: auto; right: 0; left: 0; bottom: 0; width: 100%; max-height: min(78dvh,620px); border-radius: 20px 20px 0 0; }
  .management-drawer-head,.management-drawer-body,.management-drawer-actions { padding-inline: 16px; }
  .management-drawer-enter-from,.management-drawer-leave-to,.management-utility-drawer.side-left.management-drawer-enter-from,.management-utility-drawer.side-left.management-drawer-leave-to { transform: translateY(28px); opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .drawer-close,.management-drawer-enter-active,.management-drawer-leave-active { transition: none; }
}

.management-toast {
  position: fixed;
  top: 78px;
  right: 22px;
  z-index: 95;
  width: min(360px, calc(100vw - 28px));
  margin: 0;
  padding: 11px 14px;
  border: 1px solid rgba(36, 87, 214, .16);
  box-shadow: 0 16px 38px rgba(28, 48, 80, .18);
  pointer-events: none;
  animation: management-toast-in .18s ease-out;
}

@keyframes management-toast-in {
  from { opacity: 0; transform: translateY(-7px); }
}

.inline-code-editor,
.inline-role-field {
  display: grid;
  gap: 7px;
}

.inline-role-field > span {
  color: var(--muted);
  font-size: 12px;
  font-weight: 700;
}

.inline-code-editor > small { color: var(--subtle); font-size: 12px; line-height: 1.45; }

.inline-code-control {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.inline-code-control input,
.inline-role-field .ui-select {
  width: 100%;
  min-width: 0;
  min-height: 38px;
  border: 1px solid rgba(36, 87, 214, .18);
  border-radius: 9px;
  color: var(--ink);
  background: var(--soft-blue);
  font-family: inherit;
  font-size: 13px;
  font-weight: 700;
}
.inline-code-control input { padding: 0 10px; }

.code-icon-button {
  width: 38px;
  height: 38px;
  flex: 0 0 38px;
}
.code-icon-button svg { width: 15px; height: 15px; }
.code-icon-button.save { color: #fff; border-color: transparent; background: linear-gradient(135deg, var(--blue), var(--violet)); }
.code-icon-button.danger { color: var(--danger); border-color: rgba(169, 70, 117, .2); background: rgba(169, 70, 117, .06); }
.code-icon-button.enable { color: var(--teal); border-color: rgba(15, 159, 154, .2); background: rgba(15, 159, 154, .07); }
.code-icon-button.save:hover:not(:disabled) { box-shadow: 0 4px 12px rgba(36, 87, 214, .2); }
.code-icon-button.danger:hover:not(:disabled) { border-color: rgba(169, 70, 117, .4); background: rgba(169, 70, 117, .13); }
.code-icon-button.enable:hover:not(:disabled) { border-color: rgba(15, 159, 154, .4); background: rgba(15, 159, 154, .14); }
.code-icon-button:disabled { opacity: .42; }
.inline-role-save { min-height: 36px; font-size: 12px; }
.inline-field-error { margin: 7px 0 0; color: var(--danger); font-size: 12px; line-height: 1.45; }
.inline-role-save { width: 100%; margin-top: 6px; }
.detail-action-section .detail-actions { grid-template-columns: 1fr 1fr; }
.detail-action-section .detail-delete { grid-column: auto; }

@media (max-width: 720px) {
  .management-toast { top: 66px; right: 14px; }
  .inline-code-control input,
  .inline-role-field .ui-select,
  .inline-role-save { min-height: 44px; }
  .code-icon-button { width: 44px; height: 44px; flex-basis: 44px; }
}

@media (prefers-reduced-motion: reduce) {
  .ledger-list button { transition: none; }
  .spinning { animation-duration: 1.5s; }
  .management-toast { animation: none; }
}
.admin-search input::placeholder { font-size: 12px; }
</style>

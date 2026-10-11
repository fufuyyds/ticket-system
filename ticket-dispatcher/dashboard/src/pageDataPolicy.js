// 按业务变化速度设置有效期；切页和后台轮询共用，手动刷新跳过有效期。
export const PAGE_DATA_POLICIES = Object.freeze({
  core: { maxAgeMs: 10_000, poll: true },
  instances: { maxAgeMs: 10_000, poll: true },
  accountDetails: { maxAgeMs: 30_000, poll: true },
  audit: { maxAgeMs: 30_000, poll: true },
  revenue: { maxAgeMs: 60_000, poll: true },
  management: { maxAgeMs: 60_000, poll: true },
  adminUsers: { maxAgeMs: 300_000, poll: true },
  ticketCatalog: { maxAgeMs: 300_000, poll: true },
  cppCatalog: { maxAgeMs: 300_000, poll: true },
  settings: { maxAgeMs: 300_000, poll: false },
})

export function pageDataPolicy(part) {
  return PAGE_DATA_POLICIES[part] || { maxAgeMs: 60_000, poll: true }
}

export function isPageDataFresh(state, policy, now = Date.now()) {
  return Boolean(state?.hasData && !state.cached && !state.error
    && Number(state.updatedAt) > 0 && now >= state.updatedAt
    && now - state.updatedAt < policy.maxAgeMs)
}

// CPP 接口返回共享快照，按当前页面所需数据确定整包的刷新间隔。
export function cppPageDataPolicy(routeName) {
  if (routeName === 'accounts') return pageDataPolicy('accountDetails')
  if (routeName === 'audit') return pageDataPolicy('audit')
  if (routeName === 'revenue') return pageDataPolicy('revenue')
  return pageDataPolicy('core')
}

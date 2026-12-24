import { computed, ref, watch } from 'vue'
import { useAdminAuth } from './auth.js'

export const productKey = row => row.item_id ? `item:${row.item_id}` : `title:${row.title || ''}`

export function useXianyuOrderFilters(section, getRows) {
  // 管理员切换时管理分区会重新挂载。只保存筛选开关，不保存订单勾选或商品。
  const adminId = useAdminAuth().state.user?.id
  const key = adminId && `ticket-dispatcher:xianyu-filter:${adminId}:${section}`
  const filter = ref(true)
  if (key) {
    try {
      filter.value = globalThis.localStorage.getItem(key) !== 'false'
    } catch { /* 浏览器禁用本地存储时保留默认值 */ }
    watch(filter, value => {
      try {
        globalThis.localStorage.setItem(key, String(value))
      } catch { /* 存储受限时仍可正常筛选 */ }
    }, { flush: 'sync' })
  }

  // null 表示还未选择，空字符串是评价页手动选择的“全部商品”。
  const product = ref(null)
  const products = computed(() => {
    const items = new Map()
    for (const row of getRows()) {
      const value = productKey(row)
      if (!items.has(value)) {
        const label = [row.title || '未命名商品', row.item_id].filter(Boolean).join(' · ')
        items.set(value, { value, label })
      }
    }
    return [...items.values()]
  })
  const productOptions = computed(() => section === 'reviews'
    ? [{ value: '', label: '全部商品' }, ...products.value]
    : products.value)

  function selectProduct() {
    if (!productOptions.value.some(option => option.value === product.value)) {
      product.value = products.value[0]?.value ?? null
    }
  }

  return { product, productOptions, filter, selectProduct }
}

export function useRefundReason(getOptions) {
  const adminId = useAdminAuth().state.user?.id
  const key = adminId && `ticket-dispatcher:refund-reason:${adminId}:live`
  const lastChoice = ref('')
  if (key) {
    try {
      lastChoice.value = globalThis.localStorage.getItem(key) || ''
    } catch { /* 存储不可用时仍可在本页记住选择。 */ }
  }

  return computed({
    get() {
      return getOptions().includes(lastChoice.value) ? lastChoice.value : ''
    },
    set(value) {
      if (!value || !getOptions().includes(value)) return
      lastChoice.value = value
      if (key) {
        try { globalThis.localStorage.setItem(key, value) } catch { /* 保留本页选择。 */ }
      }
    },
  })
}

export function useXianyuReviewFeedback() {
  const feedback = ref('不错的买家')
  const adminId = useAdminAuth().state.user?.id
  if (!adminId) return feedback

  const key = `ticket-dispatcher:xianyu-review-feedback:${adminId}`
  try {
    const saved = globalThis.localStorage.getItem(key)
    if (saved?.trim()) feedback.value = saved
  } catch { /* 存储不可用时保留默认内容。 */ }
  watch(feedback, value => {
    if (!value.trim()) return
    try { globalThis.localStorage.setItem(key, value) } catch { /* 保留本页内容。 */ }
  }, { flush: 'sync' })
  return feedback
}

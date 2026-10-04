import { readonly, ref } from 'vue'

const STORAGE_KEY = 'ticket-dispatcher-business'
const initial = typeof localStorage === 'undefined' ? 'bilibili' : localStorage.getItem(STORAGE_KEY)
const business = ref(initial === 'cpp' ? 'cpp' : 'bilibili')

export function setBusiness(value) {
  business.value = value === 'cpp' ? 'cpp' : 'bilibili'
  if (typeof localStorage !== 'undefined') localStorage.setItem(STORAGE_KEY, business.value)
}

export function useBusinessMode() {
  return { business: readonly(business), setBusiness }
}

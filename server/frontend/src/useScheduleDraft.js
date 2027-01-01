import { onBeforeUnmount, watch } from 'vue'
import { store } from './store'

// 同一時間只會開一張排班或請假表單。草稿留在元件裡，不跨帳號保存。
export function useScheduleDraft(form, name) {
  const initial = JSON.stringify(form)
  function warn(event) {
    event.preventDefault()
    event.returnValue = true
  }
  function clear() {
    store.scheduleDraft = ''
    removeEventListener('beforeunload', warn)
  }
  watch(form, () => {
    if (JSON.stringify(form) === initial) return clear()
    store.scheduleDraft = name
    addEventListener('beforeunload', warn)
  })
  onBeforeUnmount(clear)
  return clear
}

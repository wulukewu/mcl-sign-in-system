import { computed, ref } from 'vue'
import { change, store } from './store'

// 沒動過的欄位跟著輪詢更新；有草稿的欄位要比對開始編輯時的值。
export function useSettings() {
  const edits = ref({})
  const expected = ref({})
  const dirty = computed(() => Object.keys(edits.value).length > 0)
  function edit(values) {
    // 計畫規則和名稱必須一起比對、一起儲存。
    const keys = Object.keys(values)
    const changed = keys.some(key => values[key] !== store.me[key])
    for (const key of keys) {
      if (changed) {
        if (!(key in expected.value)) expected.value[key] = store.me[key]
        edits.value[key] = values[key]
      } else {
        delete edits.value[key]
        delete expected.value[key]
      }
    }
  }
  function field(key) {
    return computed({
      get: () => key in edits.value ? edits.value[key] : store.me[key],
      set: value => edit({ [key]: value }),
    })
  }
  async function saveSettings(message) {
    if (!dirty.value) return
    await change('PUT', '/settings', { ...edits.value, expected: expected.value }, message)
    if (store.me && !store.offline) {
      edits.value = {}
      expected.value = {}
    }
  }
  return { dirty, edits, edit, field, saveSettings }
}

import { ref } from 'vue'

// Keep request errors next to their form, including inside a modal.
export function useTask() {
  const error = ref('')
  const busy = ref(false)
  async function run(task) {
    if (busy.value) return
    error.value = ''
    busy.value = true
    try {
      await task()
    } catch (err) {
      error.value = err.message
    } finally {
      busy.value = false
    }
  }
  return { busy, error, run }
}

<script setup>
import { computed, ref, watch } from 'vue'
import { api, change, confirmAction, refresh, store } from '../store'
import { useSettings } from '../useSettings'
import { useTask } from '../useTask'

const props = defineProps({ setup: Boolean })
const emit = defineEmits(['done'])
const me = computed(() => store.me)
const url = ref('')
const hookField = ref(null)
const code = ref('')
const expires = ref(0)
const tested = ref(false)
const hookSaved = ref(false)
const { dirty, field, saveSettings } = useSettings()
const lead = field('lead_minutes')
const success = field('notify_success')
const { busy, error, run } = useTask()
watch(url, value => {
  error.value = ''
  tested.value = false
  if (value) hookSaved.value = false
})
watch([() => me.value?.has_discord, () => me.value?.has_webhook], () => {
  if (me.value?.has_discord) code.value = ''
  tested.value = false
})
function bind() {
  run(async () => {
    code.value = (await api('POST', '/discord/code')).code
    expires.value = store.now + 600
  })
}
function saveHook() {
  run(async () => {
    await api('PUT', '/webhook', { url: url.value })
    url.value = ''
    tested.value = false
    await refresh()
    hookSaved.value = true
  })
}
async function remove(bot) {
  const name = bot ? '解除私訊綁定' : '移除 Webhook'
  if (await confirmAction(`${name}？`, '這個管道將不再收到打卡通知。', name, true)) {
    run(() => change('DELETE', bot ? '/discord' : '/webhook', {}, `已${name}`))
  }
}
function sendTest() {
  if (url.value) return
  run(async () => {
    hookSaved.value = false
    tested.value = false
    try {
      await api('POST', '/notify/test')
      tested.value = true
    } finally {
      await refresh()
    }
  })
}
function save() {
  if (props.setup && url.value) {
    hookField.value.focus()
    return
  }
  run(async () => {
    await saveSettings()
    if (props.setup && store.me && !store.offline) emit('done')
  })
}
</script>

<template>
  <section class="stack">
    <h2>Discord 通知</h2>
    <p v-if="me.notify_error" class="notice warn" role="alert">通知未送達：{{ me.notify_error }}。請檢查設定後再測試。</p>
    <div class="stack tight">
      <h3>私訊</h3>
      <div v-if="me.has_discord" class="spread">
        <span>已綁定 {{ me.discord_name }}</span><button class="compact" :disabled="busy" @click="remove(true)">解除綁定</button>
      </div>
      <p v-else-if="!me.bot_enabled" class="hint">管理員尚未啟用機器人，可用頻道通知。</p>
      <template v-else>
        <p class="hint">私訊提醒可直接跳過這次打卡。</p>
        <p v-if="code && expires > store.now" role="status">10 分鐘內在 Discord 輸入 <code>/bind {{ code }}</code></p>
        <p v-else-if="code" class="warn">綁定碼已過期。</p>
        <div class="actions"><button :disabled="busy" @click="bind">{{ code ? '重新產生綁定碼' : '產生綁定碼' }}</button></div>
      </template>
    </div>
    <form class="rule stack tight" @submit.prevent="saveHook">
      <div class="spread">
        <h3>頻道通知</h3>
        <span v-if="me.has_webhook" class="status muted"><Icon name="lock" :size="15" />已設定</span>
      </div>
      <label>Webhook 網址<input ref="hookField" v-model.trim="url" type="password" :disabled="busy" required maxlength="300" autocomplete="off"
        :aria-describedby="url ? 'save-hook-first' : undefined" :placeholder="me.has_webhook ? '貼上新網址' : '貼上網址'" /></label>
      <small v-if="url" id="save-hook-first" role="status">{{ setup ? '請先儲存或清空網址，再完成設定。' : '請先儲存新網址，再送出測試通知。' }}</small>
      <small v-else-if="hookSaved && me.has_webhook" class="good" role="status">已儲存 Webhook</small>
      <div class="actions">
        <button :disabled="busy">{{ me.has_webhook ? '更新' : '儲存' }} Webhook</button>
        <button v-if="me.has_webhook" type="button" class="bare bad" :disabled="busy" @click="remove(false)">移除</button>
      </div>
    </form>
    <div v-if="me.has_webhook || me.has_discord" class="actions">
      <button :disabled="busy || !!url" :aria-describedby="url ? 'save-hook-first' : undefined" @click="sendTest"><Icon name="notify" />送出測試通知</button>
      <span v-if="tested && !me.notify_error" class="status good" role="status"><Icon name="check" />測試通知已送出</span>
    </div>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <form class="rule stack tight" @submit.prevent="save">
      <label>提前通知（分鐘）
        <input v-model.number="lead" type="number" min="0" max="120" required :disabled="busy" aria-describedby="lead-hint" />
        <small id="lead-hint">填 0 不提前通知。未跳過就照常打卡。</small>
      </label>
      <label class="check"><input v-model="success" type="checkbox" :disabled="busy" />打卡成功也通知我</label>
      <button v-if="setup" class="primary finish" :disabled="busy">
        {{ dirty ? '儲存偏好並完成設定' : me.has_webhook || me.has_discord ? '完成設定，前往總覽' : '暫不設定通知，前往總覽' }}<Icon name="right" />
      </button>
      <div v-else class="actions" aria-live="polite">
        <button class="primary" :disabled="busy || !dirty">{{ dirty ? '儲存通知偏好' : '通知偏好已儲存' }}</button>
      </div>
    </form>
  </section>
</template>

<style scoped>
.finish { white-space: normal; text-wrap: balance; }
</style>

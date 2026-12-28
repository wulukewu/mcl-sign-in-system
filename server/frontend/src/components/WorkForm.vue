<script setup>
import { reactive } from 'vue'
import { change, store } from '../store'
import { useTask } from '../useTask'

const { busy, error, run } = useTask()
const { project, content, monthly_cap } = store.me
const work = reactive({ project, content, monthly_cap })
function save() {
  run(async () => {
    const { lead_minutes, notify_success } = store.me
    await change('PUT', '/settings', {
      ...work, monthly_cap: work.monthly_cap === '' ? null : work.monthly_cap,
      lead_minutes, notify_success: Boolean(notify_success),
    }, '已儲存打卡設定')
    store.test = null
  })
}
</script>

<template>
  <form class="stack" @submit.prevent="save">
    <label>計畫名稱
      <input v-model.trim="work.project" maxlength="100" required aria-describedby="project-hint" />
      <small id="project-hint">可以只填一部分，但要能對應到唯一的計畫。</small>
    </label>
    <label>工作內容<input v-model.trim="work.content" maxlength="200" required /></label>
    <label>每月時數上限（選填）
      <input v-model.number="work.monthly_cap" type="number" min="1" max="300" placeholder="不設上限" aria-describedby="cap-hint" />
      <small id="cap-hint">以小時計。加上下一班會超過上限，就不自動簽到。</small>
    </label>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="actions"><button class="primary" :disabled="busy">儲存打卡設定</button></div>
  </form>
</template>

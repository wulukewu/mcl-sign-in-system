<script setup>
import { computed, onMounted, ref } from 'vue'
import { ACTIONS, STATUS, api, attempt, clock, day } from '../store'

const jobs = ref([])
const loaded = ref(false)
const problems = ref(false)
const shown = computed(() => jobs.value.filter((j) => !problems.value || ['bad', 'warn'].includes(STATUS[j.status][1])))
onMounted(() => attempt(async () => {
  jobs.value = (await api('GET', '/jobs')).history
  loaded.value = true
}))
</script>

<template>
  <div class="title">
    <h1>紀錄</h1>
    <div class="seg">
      <button :aria-pressed="!problems" @click="problems = false">全部</button>
      <button :aria-pressed="problems" @click="problems = true">只看有問題的</button>
    </div>
  </div>
  <section class="card">
    <p v-if="loaded && !shown.length" class="hint">{{ problems ? '沒有出問題的紀錄。' : '還沒有紀錄。' }}</p>
    <ul class="rows log">
      <li v-for="j in shown" :key="j.id">
        <span class="when">{{ day(j.due_at) }} <span class="time">{{ clock(j.due_at) }}</span></span>
        <span class="what">{{ ACTIONS[j.action] }}{{ j.shift_id || j.action === 'check' ? '' : '（手動）' }}</span>
        <span class="tag" :class="STATUS[j.status][1]">{{ STATUS[j.status][0] }}</span>
        <span class="grow msg">{{ j.message }}<template v-if="j.screenshot"> <a :href="`/api/jobs/${j.id}/screenshot`" target="_blank" rel="noopener">看截圖</a></template></span>
      </li>
    </ul>
    <p class="hint">最多顯示 3 個月內的 300 筆。失敗截圖會自動清除。</p>
  </section>
</template>

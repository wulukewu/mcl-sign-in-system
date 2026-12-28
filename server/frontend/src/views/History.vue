<script setup>
import { computed, ref, watch } from 'vue'
import { ACTIONS, clock, dayOf, store } from '../store'
import { result } from '../jobs'
import JobNote from '../components/JobNote.vue'
import Status from '../components/Status.vue'

defineProps({ section: String })
const filter = ref('全部')
const limit = ref(30)
const shown = computed(() => store.jobs.history.filter(j => {
  if (filter.value === '需處理') return result(j).problem
  return filter.value !== '測試登入' || j.action === 'check'
}))
const grouped = computed(() => {
  const groups = {}
  for (const j of shown.value.slice(0, limit.value)) (groups[j.date] ??= []).push(j)
  return Object.entries(groups)
})
watch(filter, () => (limit.value = 30))
</script>

<template>
  <div class="page-title">
    <h1>打卡紀錄</h1>
    <div class="seg" role="group" aria-label="篩選紀錄">
      <button v-for="name in ['全部', '需處理', '測試登入']" :key="name" :aria-pressed="filter === name" @click="filter = name">{{ name }}</button>
    </div>
  </div>
  <div class="surface pad log">
    <div v-if="!grouped.length" class="empty" role="status">
      <Icon name="history" :size="32" />{{ filter === '需處理' ? '沒有需要處理的紀錄' : filter === '全部' ? '還沒有打卡紀錄' : '還沒有測試紀錄' }}
      <a v-if="filter === '測試登入'" href="#settings/portal">前往測試登入</a>
    </div>
    <section v-for="[date, jobs] in grouped" :key="date" class="log-day">
      <h2>{{ dayOf(date) }}</h2>
      <ul>
        <li v-for="job in jobs" :key="job.id">
          <div class="event">
            <span class="time">{{ clock(job.due_at) }}</span>
            <span>{{ ACTIONS[job.action] }} <small v-if="!job.shift_id && job.action !== 'check'">手動</small></span>
            <Status :job="job" />
          </div>
          <JobNote :job="job" detail />
        </li>
      </ul>
    </section>
    <button v-if="limit < shown.length" @click="limit += 30">更多紀錄（還有 {{ shown.length - limit }} 筆）</button>
  </div>
  <p class="hint">依排定時間排序，最多顯示近 3 個月的 300 筆。失敗截圖會定期清除。</p>
</template>

<style>
.log-day { display: grid; grid-template-columns: 138px minmax(0, 1fr); padding-block: 8px; }
.log-day + .log-day { border-top: 1px solid var(--hair); }
.log-day h2 { padding-top: 17px; font-size: 1rem; }
.log-day li { display: grid; align-items: baseline; gap: 24px; grid-template-columns: 290px minmax(0, 1fr); padding-block: 16px; }
.log-day li + li { border-top: 1px dashed var(--hair); }
.event { display: grid; align-items: center; grid-template-columns: 74px 100px auto; gap: 6px; font-size: .9375rem; }
.event .time { font-size: 1rem; font-weight: 600; }
@media (max-width: 950px) {
  .log-day { grid-template-columns: minmax(0, 1fr); }
  .log-day h2 { color: var(--muted); padding-top: 6px; }
  .log-day li { gap: 10px; }
}
@media (max-width: 700px) {
  .log-day li { grid-template-columns: minmax(0, 1fr); gap: 6px; }
  .event { grid-template-columns: 60px 1fr auto; }
}
</style>

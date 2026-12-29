<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { ACTIONS, clock, dayOf, durationLabel, isPunch, store } from '../store'
import { projectName, result } from '../jobs'
import { projectKey, projectLabels } from '../projects'
import JobNote from '../components/JobNote.vue'
import Status from '../components/Status.vue'

defineProps({ section: String })
const me = computed(() => store.me)
const filter = ref('全部')
const project = ref(null)
const projectField = ref(null)
const log = ref(null)
const limit = ref(30)
const hours = computed(() => {
  const { worked_by_project, worked_seconds } = me.value
  const totals = worked_by_project ?? (worked_seconds ? { '': worked_seconds } : {})
  return Object.entries(totals).sort((a, b) => b[1] - a[1])
})
const projects = computed(() => {
  // Use the same identity as the hours ledger, even if HumanSys reformats a name.
  const names = new Map()
  for (const job of store.jobs.history) {
    const name = projectName(job)
    if (!names.has(projectKey(name))) names.set(projectKey(name), name)
  }
  for (const [name] of hours.value) names.set(projectKey(name), name)
  return [...names.values()]
})
const labels = computed(() => projectLabels(projects.value))
// 背景更新後，清單和工時可能改用同一計畫的另一種空白格式。
watch(projects, names => {
  if (project.value === null) return
  const key = projectKey(project.value)
  project.value = names.find(name => projectKey(name) === key) ?? null
})
const shown = computed(() => store.jobs.history.filter(j => {
  if (project.value !== null && projectKey(projectName(j)) !== projectKey(project.value)) return false
  if (filter.value === '需處理') return result(j).problem
  return filter.value === '全部' || ACTIONS[j.action] === filter.value
}))
const grouped = computed(() => {
  const groups = {}
  for (const j of shown.value.slice(0, limit.value)) (groups[j.date] ??= []).push(j)
  return Object.entries(groups)
})
watch([filter, project], () => (limit.value = 30))
async function showMore() {
  const first = limit.value
  limit.value += 30
  await nextTick()
  log.value.querySelectorAll('.log-day li')[first]?.focus()
}
</script>

<template>
  <div class="page-title log-heading">
    <h1>打卡紀錄</h1>
    <label class="select-field">
      <span class="sr-only">依計畫篩選</span>
      <select ref="projectField" v-model="project">
        <option :value="null">全部計畫</option>
        <option v-for="name in projects" :key="name" :value="name">{{ labels.get(name) || name || '未記錄或未確認計畫' }}</option>
      </select>
    </label>
    <div class="seg" role="group" aria-label="篩選紀錄">
      <button v-for="name in ['全部', '需處理', '唯讀查詢', '測試登入']" :key="name" :aria-pressed="filter === name" @click="filter = name">{{ name }}</button>
    </div>
  </div>
  <details class="surface breakdown" :open="section === 'hours'">
    <summary>
      <Icon class="chevron" name="chevron" :size="16" />本月各計畫
      <span>已配對 <b>{{ durationLabel(me.worked_seconds) }}</b></span>
    </summary>
    <div class="stack tight">
      <p class="hint">僅計面板已配對的簽到與簽退。{{ me.monthly_cap ? `所有計畫共用 ${me.monthly_cap} 小時上限。` : '未設每月上限。' }}</p>
      <ul v-if="hours.length" aria-label="按計畫篩選紀錄">
        <li v-for="[name, seconds] in hours" :key="name">
          <button class="bare" :aria-pressed="project === name" @click="project = project === name ? null : name">
            <span>{{ name || '舊紀錄（未記錄計畫）' }}</span>
            <b class="nowrap">{{ durationLabel(seconds) }}</b>
          </button>
        </li>
      </ul>
      <p v-else class="hint">本月還沒有配對工時。</p>
    </div>
  </details>
  <div ref="log" class="surface pad log">
    <div v-if="project !== null" class="spread selected-plan">
      <p class="grow">{{ project || '未記錄或未確認計畫' }}</p>
      <button class="bare compact accent" @click="project = null; projectField.focus()">全部計畫<Icon name="cross" :size="16" /></button>
    </div>
    <div v-if="!grouped.length" class="empty" role="status">
      <Icon name="history" :size="32" />
      <p v-if="project !== null">沒有符合篩選的紀錄</p>
      <p v-else-if="filter === '需處理'">沒有需要處理的紀錄</p>
      <p v-else>還沒有{{ filter === '全部' ? '打卡' : filter }}紀錄</p>
      <a v-if="filter === '測試登入'" href="#settings/portal">前往測試登入</a>
      <a v-else-if="filter === '唯讀查詢'" href="#home">前往總覽查詢</a>
    </div>
    <section v-for="[date, jobs] in grouped" :key="date" class="log-day">
      <h2>{{ dayOf(date) }}</h2>
      <ul>
        <li v-for="job in jobs" :key="job.id" tabindex="-1">
          <div class="event">
            <span class="time">{{ clock(job.due_at) }}</span>
            <span>{{ ACTIONS[job.action] }} <small v-if="!job.shift_id && isPunch(job.action)">手動</small></span>
            <Status :job="job" />
          </div>
          <JobNote :job="job" detail />
        </li>
      </ul>
    </section>
    <button v-if="limit < shown.length" @click="showMore">更多紀錄（還有 {{ shown.length - limit }} 筆）</button>
  </div>
  <p class="hint">唯讀查詢和測試登入不會打卡或計時。依排定時間排序，最多顯示近 3 個月的 300 筆。失敗截圖會定期清除。</p>
</template>

<style scoped>
.log-heading, .log, .breakdown { container-type: inline-size; }
.log-heading label { margin-left: auto; width: min(16rem, 56%); }
.breakdown { padding-inline: var(--pad); }
.breakdown summary { min-height: 58px; font-weight: 600; flex-wrap: wrap; gap: 2px 8px; padding-block: 8px; }
.breakdown summary span { margin-left: auto; color: var(--muted); font-weight: 400; }
.breakdown summary b { color: var(--ink); font-variant-numeric: tabular-nums; }
.breakdown > div { padding-bottom: 14px; }
.breakdown li { border-top: 1px dashed var(--hair); }
.breakdown button { width: 100%; justify-content: space-between; text-align: left; white-space: normal; gap: 14px; }
.breakdown button b { font-size: .875rem; font-weight: 400; color: var(--muted); }
.breakdown button[aria-pressed="true"] { background: var(--lavender); color: var(--violet); }
.selected-plan { border-bottom: 1px solid var(--hair); padding-bottom: 6px; font-size: .9375rem; }
.selected-plan .grow { flex-basis: 9rem; }
.log-day { display: grid; grid-template-columns: 8.625rem minmax(0, 1fr); padding-block: 8px; }
.log-day + .log-day { border-top: 1px solid var(--hair); }
.log-day h2 { padding-top: 17px; font-size: 1rem; }
.log-day li { display: grid; align-items: baseline; gap: 24px; grid-template-columns: 18rem minmax(0, 1fr); padding-block: 16px; }
.log-day li + li { border-top: 1px dashed var(--hair); }
.event { display: grid; align-items: center; grid-template-columns: 4.5rem 6.25rem auto; gap: 6px; font-size: .9375rem; }
.event .time { font-size: 1rem; font-weight: 600; white-space: nowrap; }
@container (max-width: 52rem) {
  .log-heading label { width: min(12rem, 56%); }
  .log-day { grid-template-columns: minmax(0, 1fr); }
  .log-day h2 { color: var(--muted); padding-top: 6px; }
  .log-day li { gap: 10px; }
}
@container (max-width: 44rem) {
  .log-heading .seg { width: 100%; }
  .log-heading .seg button { padding-inline: 5px; }
  .breakdown summary { font-size: .875rem; }
}
@container (max-width: 38rem) {
  .log-day li { grid-template-columns: minmax(0, 1fr); gap: 6px; }
  .event { grid-template-columns: 3.75rem 1fr auto; }
}
@container (max-width: 18rem) {
  .log-heading label { width: 100%; }
  .log-heading .seg { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .log-heading .seg::before { display: none; }
  .log-heading .seg [aria-pressed="true"] { background: var(--lavender); border-color: var(--arc); }
}
@container (max-width: 13rem) {
  .event { display: flex; flex-wrap: wrap; gap: 6px 12px; }
}
</style>

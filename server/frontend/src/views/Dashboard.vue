<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ACTIONS, STATUS, api, attempt, clock, dayOf, loadMe, store, toast } from '../store'

const jobs = ref({ upcoming: [], history: [] })
const schedule = ref({ shifts: [], days_off: [] })
const loaded = ref(false)
const now = ref(Date.now() / 1000)
const running = ref(null)
let poll

const me = computed(() => store.me)
const next = computed(() => jobs.value.upcoming.find((j) => j.status === 'pending'))
const today = computed(() =>
  [...jobs.value.history, ...jobs.value.upcoming]
    .filter((j) => j.date === me.value.today && j.action !== 'check')
    .sort((a, b) => a.due_at - b.due_at),
)
const days = computed(() => {
  const groups = {}
  for (const job of jobs.value.upcoming) (groups[job.date] ??= []).push(job)
  return Object.entries(groups)
})
const steps = computed(() => [
  ['填 Portal 登入資料', Boolean(me.value.cred_mode), '#settings'],
  ['排第一個班', schedule.value.shifts.length > 0, '#schedule'],
  ['設定 Discord 通知', me.value.has_webhook || me.value.has_discord, '#settings'],
])
const minutes = (epoch) => clock(epoch).split(':').reduce((h, m) => Number(h) * 60 + Number(m))
const at = (epoch) => `${(minutes(epoch) / 1440) * 100}%`
const spans = computed(() => {
  const ins = today.value.filter((j) => j.action === 'signin' && j.shift_id)
  return ins.flatMap((a) => {
    const b = today.value.find((j) => j.action === 'signout' && j.shift_id === a.shift_id)
    if (!b) return []
    const left = (minutes(a.due_at) / 1440) * 100
    return [{ id: a.id, off: a.status === 'skipped', style: { left: `${left}%`, width: `${(minutes(b.due_at) / 1440) * 100 - left}%` } }]
  })
})
const countdown = computed(() => {
  if (!next.value) return ''
  const left = Math.max(0, Math.round((next.value.due_at - now.value) / 60))
  if (left < 60) return `${left} 分鐘後`
  if (left < 1440) return `${Math.floor(left / 60)} 小時 ${left % 60} 分後`
  return `${Math.floor(left / 1440)} 天後`
})

async function load() {
  now.value = Date.now() / 1000
  await attempt(async () => {
    ;[jobs.value, schedule.value] = await Promise.all([api('GET', '/jobs'), api('GET', '/schedule')])
    loaded.value = true
  })
}
onMounted(() => {
  load()
  loadMe()
  poll = setInterval(load, 20000)
})
onUnmounted(() => clearInterval(poll))

async function setEnabled(enabled) {
  if (!enabled && !confirm('暫停後不會自動簽到，也不會自動簽退。確定暫停？')) return
  if (await attempt(() => api('PUT', '/enabled', { enabled }), enabled ? '已恢復自動打卡' : '已暫停')) {
    await Promise.all([loadMe(), load()])
  }
}
async function toggleSkip(job) {
  const action = job.status === 'skipped' ? 'unskip' : 'skip'
  if (await attempt(() => api('POST', `/jobs/${job.id}/${action}`), action === 'skip' ? '已跳過' : '已恢復')) load()
}
async function punch(action) {
  if (!confirm(`現在就到人事系統${ACTIONS[action]}？這會留下真實的工時紀錄。`)) return
  running.value = action
  await attempt(async () => {
    const { id } = await api('POST', '/punch', { action })
    let job
    do {
      await new Promise((done) => setTimeout(done, 1500))
      job = await api('GET', `/jobs/${id}`)
    } while (job.status === 'running')
    toast(job.message, !['success', 'already'].includes(job.status))
  })
  running.value = null
  await Promise.all([load(), loadMe()])
}
</script>

<template>
  <p v-if="me.cred_error" class="banner bad">{{ me.cred_error }}。更新之前不會再嘗試打卡。<a href="#settings">去更新</a></p>
  <p v-if="me.notify_error" class="banner">通知送不出去：{{ me.notify_error }}。<a href="#settings">檢查通知設定</a></p>

  <section class="card hero">
    <div class="hero-head">
      <div>
        <p class="eyebrow">{{ me.enabled ? '下一次打卡' : '自動打卡已暫停' }}</p>
        <template v-if="next">
          <h1><span class="time">{{ clock(next.due_at) }}</span> {{ ACTIONS[next.action] }}</h1>
          <p class="hint">{{ dayOf(next.date) }}，{{ countdown }}</p>
        </template>
        <template v-else-if="loaded">
          <h1>{{ me.enabled ? '沒有排定的打卡' : '暫停中' }}</h1>
          <p class="hint">{{ me.enabled ? '未來 7 天沒有班。' : '排班都還在，恢復後就會繼續。' }}</p>
        </template>
      </div>
      <button :class="me.enabled ? '' : 'primary'" @click="setEnabled(!me.enabled)">{{ me.enabled ? '暫停自動打卡' : '恢復自動打卡' }}</button>
    </div>
    <div class="line" role="img" :aria-label="`今天有 ${spans.length} 個班`">
      <i v-for="h in [0, 6, 12, 18, 24]" :key="h" class="tick" :style="{ left: `${(h / 24) * 100}%` }"><b>{{ h }}</b></i>
      <span v-for="s in spans" :key="s.id" class="span" :class="{ off: s.off }" :style="s.style" />
      <span v-for="j in today" :key="j.id" class="dot" :class="STATUS[j.status][1]" :style="{ left: at(j.due_at) }" :title="`${clock(j.due_at)} ${ACTIONS[j.action]}：${STATUS[j.status][0]}`" />
      <span class="now" :style="{ left: at(now) }" />
    </div>
  </section>

  <section v-if="loaded && steps.some((s) => !s[1])" class="card">
    <h2>開始使用</h2>
    <ol class="steps">
      <li v-for="[name, done, link] in steps" :key="name" :class="{ done }"><a :href="link">{{ name }}</a><span class="tag" :class="done ? 'good' : 'wait'">{{ done ? '完成' : '還沒做' }}</span></li>
    </ol>
  </section>

  <div class="grid">
    <section class="card">
      <h2>接下來 7 天</h2>
      <p v-if="loaded && !days.length" class="hint">沒有排定的打卡。<a href="#schedule">去排班</a></p>
      <div v-for="[date, list] in days" :key="date" class="day">
        <h3>{{ dayOf(date) }}</h3>
        <ul class="rows">
          <li v-for="job in list" :key="job.id">
            <span class="time">{{ clock(job.due_at) }}</span>
            <span class="grow">{{ ACTIONS[job.action] }}</span>
            <span v-if="job.status !== 'pending'" class="tag" :class="STATUS[job.status][1]">{{ STATUS[job.status][0] }}</span>
            <button v-if="job.status !== 'running'" class="small" @click="toggleSkip(job)">{{ job.status === 'skipped' ? '恢復' : '跳過' }}</button>
          </li>
        </ul>
      </div>
    </section>

    <div class="stack">
      <section class="card">
        <h2>立即打卡</h2>
        <p class="hint">臨時上下班時使用，通常十幾秒完成。</p>
        <div class="actions">
          <button class="primary" :disabled="Boolean(running)" @click="punch('signin')">{{ running === 'signin' ? '簽到中…' : '簽到' }}</button>
          <button class="violet" :disabled="Boolean(running)" @click="punch('signout')">{{ running === 'signout' ? '簽退中…' : '簽退' }}</button>
        </div>
      </section>
      <section class="card">
        <h2>本月時數</h2>
        <p class="big"><span class="time">{{ me.worked_hours }}</span> <small>{{ me.monthly_cap ? `／ ${me.monthly_cap} 小時` : '小時' }}</small></p>
        <progress v-if="me.monthly_cap" :value="me.worked_hours" :max="me.monthly_cap" aria-label="本月時數" />
        <p class="hint">只計算這個系統打的卡，實際時數以人事系統為準。</p>
      </section>
    </div>
  </div>
</template>

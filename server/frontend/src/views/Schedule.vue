<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { WEEKDAYS, api, attempt, dayOf, store } from '../store'

const data = ref({ shifts: [], days_off: [] })
const loaded = ref(false)
const shift = reactive({ id: null, kind: 'weekly', days: [], date: store.me.today, start: '09:00', end: '17:00' })
const off = reactive({ start: store.me.today, end: store.me.today, note: '' })
const weekly = computed(() => data.value.shifts.filter((s) => s.weekday !== null))
const single = computed(() => data.value.shifts.filter((s) => s.date))

const load = () => attempt(async () => {
  data.value = await api('GET', '/schedule')
  loaded.value = true
})
onMounted(load)

function edit(s) {
  Object.assign(shift, { id: s.id, kind: s.date ? 'once' : 'weekly', days: s.date ? [] : [s.weekday], date: s.date || store.me.today, start: s.start, end: s.end })
  document.getElementById('shift-form').scrollIntoView({ behavior: 'smooth', block: 'center' })
}
function reset() {
  Object.assign(shift, { id: null, days: [] })
}
function pickDay(index) {
  if (shift.id) shift.days = [index]
  else shift.days = shift.days.includes(index) ? shift.days.filter((d) => d !== index) : [...shift.days, index]
}
async function save() {
  const time = { start: shift.start, end: shift.end }
  const bodies = shift.kind === 'once' ? [{ date: shift.date, ...time }] : [...shift.days].sort().map((weekday) => ({ weekday, ...time }))
  const ok = await attempt(async () => {
    if (!bodies.length) throw new Error('請至少選一天')
    if (shift.id) return api('PUT', `/shifts/${shift.id}`, bodies[0])
    for (const body of bodies) await api('POST', '/shifts', body)
  }, '排班已儲存')
  await load()
  if (ok) reset()
}
async function remove(path, text) {
  if (confirm(text) && (await attempt(() => api('DELETE', path), '已刪除'))) load()
}
async function addOff() {
  if (await attempt(() => api('POST', '/days-off', off), '請假日已加入')) {
    off.note = ''
    load()
  }
}
</script>

<template>
  <h1>排班</h1>
  <div class="grid">
    <section class="card">
      <h2>每週固定</h2>
      <div class="week">
        <div v-for="(name, i) in WEEKDAYS" :key="i" class="col">
          <h3>{{ name }}</h3>
          <div v-for="s in weekly.filter((w) => w.weekday === i)" :key="s.id" class="slot">
            <span class="time">{{ s.start }}<br />{{ s.end }}</span>
            <button class="link" @click="edit(s)">修改</button>
            <button class="link" @click="remove(`/shifts/${s.id}`, `刪除${name} ${s.start}–${s.end}？`)">刪除</button>
          </div>
        </div>
      </div>
      <template v-if="single.length">
        <h2>單次</h2>
        <ul class="rows">
          <li v-for="s in single" :key="s.id">
            <span class="grow">{{ dayOf(s.date) }}</span><span class="time">{{ s.start }}–{{ s.end }}</span>
            <button class="small" @click="edit(s)">修改</button>
            <button class="small" @click="remove(`/shifts/${s.id}`, '刪除這個班？')">刪除</button>
          </li>
        </ul>
      </template>
      <p v-if="loaded && !data.shifts.length" class="hint">還沒有排班，用旁邊的表單加入。</p>
    </section>

    <div class="stack">
      <form id="shift-form" class="card" @submit.prevent="save">
        <h2>{{ shift.id ? '修改時段' : '新增時段' }}</h2>
        <div class="seg">
          <button type="button" :aria-pressed="shift.kind === 'weekly'" @click="shift.kind = 'weekly'">每週固定</button>
          <button type="button" :aria-pressed="shift.kind === 'once'" @click="shift.kind = 'once'">只有一次</button>
        </div>
        <div v-if="shift.kind === 'weekly'" class="days" role="group" aria-label="星期">
          <button v-for="(name, i) in WEEKDAYS" :key="i" type="button" :aria-label="name" :aria-pressed="shift.days.includes(i)" @click="pickDay(i)">{{ name[1] }}</button>
        </div>
        <label v-else>日期<input v-model="shift.date" type="date" :min="store.me.today" required /></label>
        <div class="pair">
          <label>簽到<input v-model="shift.start" type="time" required /></label>
          <label>簽退<input v-model="shift.end" type="time" required /></label>
        </div>
        <div class="actions">
          <button class="primary">{{ shift.id ? '儲存修改' : '加入排班' }}</button>
          <button v-if="shift.id" type="button" @click="reset">取消</button>
        </div>
      </form>

      <section class="card">
        <h2>請假與放假</h2>
        <p class="hint">這幾天不會自動打卡。國定假日不會自動排除，請自己加入。</p>
        <ul class="rows">
          <li v-for="d in data.days_off" :key="d.id">
            <span class="grow">{{ dayOf(d.start) }}<template v-if="d.end !== d.start"> 到 {{ dayOf(d.end) }}</template> <small>{{ d.note }}</small></span>
            <button class="small" @click="remove(`/days-off/${d.id}`, '刪除這段請假？')">刪除</button>
          </li>
        </ul>
        <form @submit.prevent="addOff">
          <div class="pair">
            <label>從<input v-model="off.start" type="date" :min="store.me.today" required @change="off.end < off.start && (off.end = off.start)" /></label>
            <label>到<input v-model="off.end" type="date" :min="off.start" required /></label>
          </div>
          <label>備註（可不填）<input v-model="off.note" maxlength="50" /></label>
          <button>加入請假日</button>
        </form>
      </section>
    </div>
  </div>
</template>

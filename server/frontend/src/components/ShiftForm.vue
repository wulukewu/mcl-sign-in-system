<script setup>
import { computed, reactive, ref } from 'vue'
import { api, dayOf, minutes, refresh, store, toast, WEEKDAYS, weekday } from '../store'
import { useTask } from '../useTask'

const props = defineProps({ shift: Object, bulk: Boolean, setup: Boolean })
const emit = defineEmits(['saved', 'cancel', 'busy'])
const { busy, error, run } = useTask()
const weekly = computed(() => store.schedule.shifts.filter(s => s.weekday !== null))
const initial = props.shift || (props.bulk && weekly.value[0])
const form = reactive({
  kind: initial?.date ? 'once' : 'weekly',
  days: props.shift && !props.shift.date ? [props.shift.weekday] : [],
  date: initial?.date || store.me.today,
  start: initial?.start || '09:00', end: initial?.end || '17:00',
  ids: props.bulk ? weekly.value.filter(s => s.start === initial.start && s.end === initial.end).map(s => s.id) : [],
})
const processed = ref(0)
const selected = computed(() => weekly.value.filter(s => form.ids.includes(s.id)))
const duration = computed(() => minutes(form.end) - minutes(form.start))
const label = shift => shift.date ? dayOf(shift.date) : WEEKDAYS[shift.weekday]
const asClock = n => `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`

function preset(hours) {
  const end = minutes(form.start) + hours * 60
  if (!form.start || end >= 1440) {
    error.value = '請選較早的簽到時間，班次不能跨日。'
    return
  }
  error.value = ''
  form.end = asClock(end)
}
function pick(day) {
  if (props.shift) form.days = [day]
  else form.days = form.days.includes(day) ? form.days.filter(d => d !== day) : [...form.days, day]
}
function conflicts(a, b) {
  if (a.date && b.date && a.date !== b.date) return false
  const day = s => s.weekday ?? weekday(s.date)
  return day(a) === day(b) && a.start < b.end && b.start < a.end
}
function plan() {
  if (form.start >= form.end) throw new Error('簽退時間必須晚於簽到，同一班不能跨日。')
  const { start, end } = form
  let rows
  if (props.bulk) {
    rows = selected.value.map(s => ({ id: s.id, weekday: s.weekday, start, end }))
  } else {
    rows = form.kind === 'once'
      ? [{ id: props.shift?.id, date: form.date, start, end }]
      : [...form.days].sort().map(weekday => ({ id: props.shift?.id, weekday, start, end }))
  }
  if (!rows.length) throw new Error(props.bulk ? '請勾選要調整的班次。' : '請至少選一天。')
  const others = store.schedule.shifts.filter(s => !rows.some(row => row.id === s.id))
  for (const row of rows) {
    const conflict = others.find(s => conflicts(row, s))
    if (conflict) {
      if (props.bulk && rows.includes(conflict)) throw new Error(`${label(row)} 選了多個班次。每週同一天只能套用一班。`)
      throw new Error(`與${label(conflict)} ${conflict.start}–${conflict.end} 重疊，請調整時段。`)
    }
    others.push(row)
  }
  if (!props.bulk) return rows
  return rows.filter(r => selected.value.some(s => s.id === r.id && (s.start !== start || s.end !== end)))
}

function save() {
  run(async () => {
    const rows = plan()
    if (!rows.length) throw new Error('選取的班次已是這個時段。')
    processed.value = 0
    emit('busy', true)
    try {
      for (const { id, ...body } of rows) {
        await api(id ? 'PUT' : 'POST', id ? `/shifts/${id}` : '/shifts', body)
        processed.value++
      }
      await refresh()
      toast(`已儲存 ${rows.length} 個班次`)
      emit('saved')
    } catch (err) {
      const synced = await refresh()
      if (!store.me) return
      const completed = rows.slice(0, processed.value)
      if (!props.shift) {
        form.ids = form.ids.filter(id => !completed.some(r => r.id === id))
        form.days = form.days.filter(day => !completed.some(r => r.weekday === day))
      }
      const count = `${processed.value} 班已確認，${rows.length - processed.value} 班待核對。`
      const stopped = rows[processed.value]
      throw new Error(`${count}${stopped ? `停止於${label(stopped)}。` : ''}${err.message}${synced ? '' : '請先重新整理班表。'}`)
    } finally {
      emit('busy', false)
    }
  })
}
</script>

<template>
  <form class="stack shift-form" :aria-busy="busy" @submit.prevent="save">
    <fieldset v-if="bulk" :disabled="busy">
      <div class="spread">
        <h3>已選 {{ selected.length }} 班</h3>
        <button type="button" class="bare accent" @click="form.ids = selected.length === weekly.length ? [] : weekly.map(s => s.id)">
          {{ selected.length === weekly.length ? '全部取消' : '全選' }}
        </button>
      </div>
      <div class="batch-list">
        <label v-for="s in weekly" :key="s.id" class="check">
          <input v-model="form.ids" type="checkbox" :value="s.id" />
          {{ WEEKDAYS[s.weekday] }} <span class="time">{{ s.start }}–{{ s.end }}</span>
        </label>
      </div>
    </fieldset>
    <template v-else>
      <div class="seg" role="group" aria-label="班次類型">
        <button type="button" :aria-pressed="form.kind === 'weekly'" @click="form.kind = 'weekly'">每週固定</button>
        <button type="button" :aria-pressed="form.kind === 'once'" @click="form.kind = 'once'">單次</button>
      </div>
      <fieldset v-if="form.kind === 'weekly'">
        <legend>{{ shift ? '星期' : '星期（可複選）' }}</legend>
        <div class="days">
          <button v-for="(name, i) in WEEKDAYS" :key="i" type="button" class="pick"
            :aria-label="name" :aria-pressed="form.days.includes(i)" @click="pick(i)">
            {{ name[1] }}<Icon v-if="form.days.includes(i)" name="check" :size="12" />
          </button>
        </div>
      </fieldset>
      <label v-else>日期<input v-model="form.date" required type="date" :min="store.me.today" /></label>
    </template>
    <div class="pair">
      <label>簽到時間<input v-model="form.start" type="time" required /></label>
      <label>簽退時間<input v-model="form.end" type="time" required /></label>
    </div>
    <div class="actions" role="group" aria-label="從簽到時間起算">
      <button v-for="h in [5, 8]" :key="h" type="button" class="pick compact"
        :aria-pressed="duration === h * 60" @click="preset(h)">{{ h }} 小時</button>
      <small v-if="duration > 0">每班 {{ Math.floor(duration / 60) }} 小時{{ duration % 60 ? ` ${duration % 60} 分` : '' }}</small>
    </div>
    <p v-if="bulk || shift" class="hint">打卡會留下真實工時。改班後請核對今天的簽退，已跳過的時間不會變。</p>
    <p v-else class="hint">打卡會留下真實工時。未上班請跳過或請假。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div class="actions end">
      <button v-if="!setup" type="button" :disabled="busy" @click="emit('cancel')">取消</button>
      <button class="primary" :disabled="busy">
        {{ busy ? `已儲存 ${processed} 班…` : bulk ? `套用至 ${selected.length} 班` : shift ? '儲存修改' : '加入排班' }}
      </button>
    </div>
  </form>
</template>

<style>
.days { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; }
.days button { min-width: 44px; padding-inline: 0; position: relative; }
.days .icon { position: absolute; right: 1px; top: 1px; }
.batch-list { max-height: 224px; overflow-y: auto; padding-inline: 8px; background: var(--well); border-radius: 10px; }
.batch-list label { padding: 4px 6px; }
.batch-list label + label { border-top: 1px solid var(--hair); }
.batch-list .time { margin-left: auto; }
@media (max-width: 430px) {
  .days { grid-template-columns: repeat(4, 1fr); }
  .shift-form .pair { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .shift-form input[type="time"] { padding-inline: 5px; }
}
@media (max-height: 720px) {
  .batch-list { max-height: 179px; }
}
@media (max-height: 620px) {
  .batch-list { max-height: 134px; }
}
</style>

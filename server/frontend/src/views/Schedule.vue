<script setup>
import { computed, nextTick, ref } from 'vue'
import { change, confirmAction, dayOf, durationLabel, minutes, refresh, store, WEEKDAYS, weekday } from '../store'
import { previewRule, projectRows, ruleLabel, savedRule } from '../projects'
import { useTask } from '../useTask'
import Modal from '../components/Modal.vue'
import ShiftForm from '../components/ShiftForm.vue'
import ShiftRail from '../components/ShiftRail.vue'
import LeaveDialog from '../components/LeaveDialog.vue'

defineProps({ section: String })
const shifts = computed(() => {
  const { me, schedule } = store
  const choices = projectRows(me.projects || [])
  const inherited = me.project_preview || ruleLabel(savedRule(me))
  return schedule.shifts.map(s => {
    const issue = s.project
      ? previewRule({ mode: 'exact', project: s.project }, choices, me.projects_at != null).error
      : me.project_error
    return { ...s, plan: s.project || inherited, issue }
  })
})
const needsReview = computed(() => shifts.value.filter(s => s.issue).length)
const weekly = computed(() => shifts.value.filter(s => s.weekday !== null))
const weeklyMinutes = computed(() => weekly.value.reduce((sum, s) => sum + minutes(s.end) - minutes(s.start), 0))
const singles = computed(() => shifts.value.filter(s => s.date))
const days = computed(() => WEEKDAYS.map((name, index) => ({ name, shifts: weekly.value.filter(s => s.weekday === index) })))
const title = { new: '新增班次', edit: '修改班次', bulk: '整批調整班次' }
const dialog = ref('')
const saving = ref(false)
const editing = ref(null)
const addButton = ref(null)
const leaveButton = ref(null)
const { run, busy, error } = useTask()
function open(type, shift = null) {
  editing.value = shift
  dialog.value = type
}
async function saved() {
  dialog.value = ''
  await nextTick()
  if (!addButton.value || document.activeElement !== document.body) return
  const target = editing.value && document.getElementById(`edit-shift-${editing.value.id}`)
  const button = target || addButton.value
  button.focus()
}
async function remove(row, off = false) {
  const label = off ? `取消 ${dayOf(row.start)} 起的請假？` : `刪除${row.date ? dayOf(row.date) : WEEKDAYS[row.weekday]} ${row.start}–${row.end}？`
  const msg = off ? '符合班表的未來場次將重新排程。' : `計畫：${row.plan}。刪除後會取消這個班的待執行打卡。`
  if (!await confirmAction(label, msg, off ? '取消請假' : '刪除班次', true)) return
  run(async () => {
    try {
      await change('DELETE', `/${off ? 'days-off' : 'shifts'}/${row.id}`, { expected: row }, off ? '已取消請假' : '已刪除班次')
      await nextTick()
      if (document.activeElement === document.body) (off ? leaveButton : addButton).value?.focus()
    } catch (err) {
      if ([404, 409].includes(err.status)) await refresh()
      throw err
    }
  })
}
</script>

<template>
  <div class="page-title">
    <h1>排班</h1>
    <div class="actions schedule-actions">
      <button ref="leaveButton" @click="open('off')"><Icon name="leave" />請假</button>
      <button v-if="shifts.length" @click="open('bulk')"><Icon name="batch" />整批調整</button>
      <button ref="addButton" class="primary" @click="open('new')"><Icon name="plus" />新增班次</button>
    </div>
  </div>
  <p v-if="error" class="error" role="alert">{{ error }}</p>
  <div v-if="!store.me.enabled" class="notice warn"><Icon name="pause" />自動打卡已暫停。<a href="#home">前往總覽</a></div>
  <div v-if="needsReview" class="notice warn" role="status">
    <Icon name="alert" />
    <div class="grow"><b>{{ needsReview }} 班的計畫需要確認</b><p>請核對計畫清單，再修改標示的班次。</p></div>
    <a href="#settings/work">檢查打卡設定</a>
  </div>
  <div class="cols">
    <section class="surface pad weekly">
      <div class="spread">
        <h2>每週固定</h2>
        <span v-if="weekly.length" class="weekly-total">{{ weekly.length }} 班 · {{ durationLabel(weeklyMinutes * 60) }}</span>
      </div>
      <template v-if="weekly.length">
        <div class="shift-line scale" aria-hidden="true">
          <div class="time">
            <span v-for="n in ['00','06','12','18','24']" :key="n">{{ n }}</span>
          </div>
        </div>
        <div v-for="(day, index) in days" :key="day.name" class="weekday">
          <h3 :class="{ good: index === weekday(store.me.today) }">{{ day.name }}</h3>
          <ul v-if="day.shifts.length">
            <li v-for="s in day.shifts" :key="s.id" class="shift-line">
              <ShiftRail :start="s.start" :end="s.end" />
              <span class="time">{{ s.start }}–{{ s.end }}</span>
              <div class="actions">
                <button :id="`edit-shift-${s.id}`" class="bare square" :aria-label="`修改${day.name} ${s.start}`" @click="open('edit', s)"><Icon name="edit" /></button>
                <button class="bare square muted" :disabled="busy" :aria-label="`刪除${day.name} ${s.start}`" @click="remove(s)"><Icon name="trash" /></button>
              </div>
              <div class="shift-work">
                <span class="tag" :class="{ fixed: s.project }">{{ s.project ? '指定' : '預設' }}</span>
                <div class="grow">
                  <b>{{ s.plan }}</b>
                  <p v-if="s.issue" class="warn">{{ s.issue }}</p>
                  <p v-if="s.content" class="hint">自訂工作：{{ s.content }}</p>
                </div>
              </div>
            </li>
          </ul>
          <span v-else class="hint">未排班</span>
        </div>
      </template>
      <div v-else class="empty"><Icon name="schedule" :size="32" /><p>還沒有固定班</p><button @click="open('new')">加入第一班</button></div>
    </section>
    <aside class="stack">
      <section class="surface pad stack tight">
        <div class="actions"><Icon name="leave" class="accent" /><h2>請假與放假</h2></div>
        <p class="hint">國定假日要自行加入。</p>
        <p v-if="!store.schedule.days_off.length" class="hint">目前沒有請假日。</p>
        <ul v-else class="special">
          <li v-for="d in store.schedule.days_off" :key="d.id">
            <div class="grow">
              <b>{{ dayOf(d.start) }}</b><template v-if="d.end !== d.start"> 至 {{ dayOf(d.end) }}</template>
              <p v-if="d.note" class="hint">{{ d.note }}</p>
            </div>
            <button class="bare accent compact" :aria-label="`取消請假：${dayOf(d.start)}`" :disabled="busy" @click="remove(d, true)">取消請假</button>
          </li>
        </ul>
      </section>
      <section class="surface pad stack tight">
        <div class="actions"><Icon name="clock" class="accent" /><h2>單次班</h2></div>
        <p v-if="!singles.length" class="hint">目前沒有單次班。</p>
        <ul v-else class="special singles">
          <li v-for="s in singles" :key="s.id">
            <div class="grow"><b>{{ dayOf(s.date) }}</b><p class="time">{{ s.start }}–{{ s.end }}</p></div>
            <button :id="`edit-shift-${s.id}`" class="bare square" :aria-label="`修改 ${s.date} ${s.start}`" @click="open('edit', s)"><Icon name="edit" /></button>
            <button class="bare square muted" :disabled="busy" :aria-label="`刪除 ${s.date} ${s.start}`" @click="remove(s)"><Icon name="trash" /></button>
            <div class="shift-work">
              <span class="tag" :class="{ fixed: s.project }">{{ s.project ? '指定' : '預設' }}</span>
              <div class="grow">
                <b>{{ s.plan }}</b>
                <p v-if="s.issue" class="warn">{{ s.issue }}</p>
                <p v-if="s.content" class="hint">自訂工作：{{ s.content }}</p>
              </div>
            </div>
          </li>
        </ul>
      </section>
      <p class="hint">依伺服器時區（{{ store.me.tz }}）排班。</p>
    </aside>
  </div>
  <LeaveDialog v-if="dialog === 'off'" @close="dialog = ''" />
  <Modal v-else-if="dialog" pinned :title="title[dialog]" :busy="saving" @close="dialog = ''">
    <ShiftForm :shift="editing" :bulk="dialog === 'bulk'" @busy="saving = $event" @saved="saved" @cancel="dialog = ''" />
  </Modal>
</template>

<style scoped>
.weekly { container-type: inline-size; }
.weekly > .spread { margin-bottom: 18px; }
.weekly-total { color: var(--violet); font-size: .875rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.weekday { display: grid; grid-template-columns: 3.625rem minmax(0, 1fr); align-items: center; padding: 12px 0; min-height: 68px; border-top: 1px solid var(--hair); }
.weekday:last-child { padding-bottom: 0; }
.weekday h3 { font-size: .9375rem; align-self: start; line-height: 44px; }
.shift-line { display: grid; grid-template-columns: minmax(0, 1fr) 7rem 92px; gap: 0 24px; align-items: center; }
.shift-line + .shift-line { border-top: 1px dashed var(--hair); margin-top: 12px; padding-top: 6px; }
.shift-line .actions { gap: 4px; }
.shift-line .time { white-space: nowrap; }
.shift-work { grid-column: 1 / -1; display: flex; gap: 8px; align-items: baseline; font-size: .875rem; }
.shift-work .tag { color: var(--muted); }
.shift-work .fixed { background: var(--lavender); color: var(--violet); }
.shift-work p { margin-top: 2px; }
.weekday:has(.good) .shift-rail { --start-color: var(--green); --end-color: color-mix(in srgb, var(--green) 70%, var(--surface)); }
.scale { margin-left: 3.625rem; margin-bottom: 9px; color: var(--muted); font-size: .8125rem; }
.scale div { display: flex; justify-content: space-between; margin-inline: -1ch; }
.special li { display: flex; gap: 6px; align-items: center; border-top: 1px solid var(--hair); padding-block: 14px; font-size: .9375rem; }
.special li:last-child { padding-bottom: 0; }
.singles li { display: grid; grid-template-columns: minmax(0, 1fr) 44px 44px; }
@container (max-width: 32rem) {
  .shift-line { grid-template-columns: minmax(0, 1fr) 92px; gap: 0 6px; font-size: .875rem; }
  .weekday { grid-template-columns: 2.875rem minmax(0, 1fr); min-height: 58px; padding-block: 6px 12px; }
  .scale { display: none; }
  .shift-rail { grid-area: 2 / 1 / 3 / -1; margin-block: 1px 9px; }
}
@container (max-width: 15rem) {
  .weekday { grid-template-columns: minmax(0, 1fr); }
}
@container (max-width: 11rem) {
  .shift-line { grid-template-columns: minmax(0, 1fr); }
  .shift-line .actions { justify-content: end; }
}
@media (max-width: 470px) {
  .schedule-actions { gap: 6px; }
  .schedule-actions button { padding-inline: 8px; gap: 4px; font-size: .875rem; }
}
</style>

<script setup>
import { computed, nextTick, reactive, ref, useId, watch } from 'vue'
import { api, clock, dayOf, minutes, onLeave, refresh, store, toast, WEEKDAYS, weekday } from '../store'
import { previewRule, projectRows, ruleLabel, savedRule } from '../projects'
import { useTask } from '../useTask'
import { useScheduleDraft } from '../useScheduleDraft'
import ShiftRail from './ShiftRail.vue'

const props = defineProps({ shift: Object, bulk: Boolean, setup: Boolean })
const emit = defineEmits(['saved', 'cancel', 'busy'])
const { busy, error, run } = useTask()
const errorBox = ref(null)
const field = ref('')
const id = useId()
// 保留開啟視窗時看到的班表，避免輪詢把其他分頁的新設定當成已核對的原值。
const initialShifts = store.schedule.shifts
const shifts = computed(() => props.bulk ? initialShifts : store.schedule.shifts)
const initial = props.shift || (props.bulk && shifts.value[0])
const sameSlot = s => Boolean(s.date) === Boolean(initial.date) && s.start === initial.start && s.end === initial.end
const form = reactive({
  kind: initial?.date ? 'once' : 'weekly',
  days: props.shift && !props.shift.date ? [props.shift.weekday] : [],
  date: initial?.date || store.me.today,
  changeTime: !props.bulk,
  start: initial?.start || '09:00', fixedEnd: initial?.end || '17:00', hours: null,
  ids: props.bulk ? shifts.value.filter(sameSlot).map(s => s.id) : [],
  projectMode: props.bulk ? 'keep' : props.shift?.project ? 'fixed' : 'inherit',
  project: props.shift?.project || '',
  contentMode: props.bulk ? 'keep' : props.shift?.content ? 'custom' : 'inherit',
  content: props.shift?.content || '',
})
const clearDraft = useScheduleDraft(form, '班次')
const selected = computed(() => shifts.value.filter(s => form.ids.includes(s.id)))
const inherited = computed(() => store.me.project_preview || ruleLabel(savedRule(store.me)))
const choices = computed(() => projectRows(store.me.projects || []))
const projectList = ref(null)
watch(projectList, async list => {
  if (!list) return
  await nextTick()
  const row = list.querySelector('input:checked')?.closest('label')
  if (row) list.scrollTop = row.offsetTop - Math.max(0, (list.clientHeight - row.offsetHeight) / 2)
})
const chosen = computed(() => form.project && previewRule(
  { mode: 'exact', project: form.project }, choices.value, store.me.projects_at != null,
))
const unchangedProject = computed(() => form.project && form.project === props.shift?.project)
const projectIssue = computed(() => {
  if (chosen.value?.error) return chosen.value.error
  if (!choices.value.some(row => !row.duplicate && !row.tooLong)) return '沒有可辨識的計畫，請更新清單。'
  return ''
})
const label = shift => shift.date ? dayOf(shift.date) : WEEKDAYS[shift.weekday]
const asClock = n => `${String(Math.floor(n / 60)).padStart(2, '0')}:${String(n % 60).padStart(2, '0')}`

// The last field edited stays fixed when the start moves. Keep manual times
// exact: e.g. 80 minutes displays as 1.33 hours, but saves as 80 minutes.
const duration = computed(() => {
  if (form.hours !== null) return Math.round(form.hours * 60)
  return form.start && form.fixedEnd ? minutes(form.fixedEnd) - minutes(form.start) : 0
})
const hours = computed({
  get: () => form.hours ?? (duration.value > 0 ? Number((duration.value / 60).toFixed(2)) : ''),
  set: value => { form.hours = value },
})
const end = computed({
  get() {
    if (form.hours === null) return form.fixedEnd
    if (!form.start || duration.value <= 0) return ''
    const finish = minutes(form.start) + duration.value
    return finish < 1440 ? asClock(finish) : ''
  },
  set(value) {
    form.fixedEnd = value
    form.hours = null
  },
})
const timeIssue = computed(() => {
  if (!form.changeTime) return ''
  if (form.hours !== null && duration.value <= 0) return '每班至少 1 分鐘，請填寫時數，例如 3.5。'
  if (!form.start) return ''
  if (form.hours !== null && !end.value) return '班次不能跨日，請縮短時數或提早簽到。'
  if (end.value && duration.value <= 0) return '簽退時間必須晚於簽到，同一班不能跨日。'
  if (!props.bulk && form.kind === 'once' && form.date === store.me.today && form.start <= clock(store.now)
    && (props.shift?.date !== form.date || props.shift.start !== form.start)) {
    return '今天的簽到時間已到，請改選未來的時間。已上班請先核對紀錄，再手動簽到。'
  }
  return ''
})

watch(error, message => {
  if (message) errorBox.value?.focus()
}, { flush: 'post' })
watch(form, () => { error.value = '' })

function invalid(key, message) {
  field.value = key
  throw new Error(message)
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

function changes() {
  const patch = {}
  if (form.changeTime) {
    if (timeIssue.value) invalid('time', timeIssue.value)
    Object.assign(patch, { start: form.start, end: end.value })
  }
  if (form.projectMode === 'inherit') patch.project = null
  if (form.projectMode === 'fixed' && !unchangedProject.value) {
    if (!chosen.value?.name || projectIssue.value) invalid('project', '請選擇清單中唯一的計畫，或改為沿用設定。')
    patch.project = chosen.value.name
  }
  if (form.contentMode === 'inherit') patch.content = null
  if (form.contentMode === 'custom') {
    if (!form.content.trim()) invalid('content', '請填寫工作內容，或改為沿用設定。')
    patch.content = form.content.trim()
  }
  return patch
}

function plan() {
  field.value = ''
  const patch = changes()
  let rows
  if (props.bulk) {
    if (selected.value.length !== form.ids.length) invalid('shifts', '有班次已移除，請重新選擇班次。')
    if (!selected.value.length) invalid('shifts', '請勾選要調整的班次。')
    if (selected.value.length > 100) invalid('shifts', '一次最多調整 100 班，請減少勾選的班次。')
    if (!Object.keys(patch).length) invalid('shifts', '請選擇要調整的時間、計畫或工作內容。')
    if (selected.value.every(s => Object.keys(patch).every(key => s[key] === patch[key]))) {
      invalid('shifts', '所選班次都已是這個設定。')
    }
    rows = selected.value.map(s => ({ id: s.id, expected: s, ...patch }))
  } else {
    rows = form.kind === 'once'
      ? [{ id: props.shift?.id, date: form.date, ...patch }]
      : [...form.days].sort().map(weekday => ({ id: props.shift?.id, weekday, ...patch }))
    if (!rows.length) invalid('days', '請至少選一天。')
  }
  const others = shifts.value.filter(s => (!s.date || s.date >= store.me.today) && !rows.some(r => r.id === s.id))
  const proposed = props.bulk ? selected.value.map(s => ({ ...s, ...patch })) : rows
  for (const row of proposed) {
    const conflict = others.find(s => conflicts(row, s))
    if (conflict) {
      const when = s => `${label(s)} ${s.start}–${s.end}`
      if (props.bulk && proposed.includes(conflict)) {
        const original = s => when(selected.value.find(item => item.id === s.id))
        invalid('time', `${original(row)} 和${original(conflict)} 統一時間後會重疊，請取消勾選其中一班。`)
      }
      invalid('time', `${when(row)} 與${when(conflict)} 重疊，請調整時段。`)
    }
    others.push(row)
  }
  return rows
}

function save() {
  run(async () => {
    const rows = plan()
    emit('busy', true)
    try {
      if (props.shift) rows[0].expected = props.shift
      await api('POST', '/shifts/batch', { shifts: rows })
      await refresh()
      if (!store.me) return
      clearDraft()
      toast(`已儲存 ${rows.length} 個班次`)
      emit('saved')
    } catch (err) {
      if (!store.me) return
      await refresh()
      if (!store.me) return
      if (!err.status || err.status >= 500) throw new Error('未取得儲存結果，請先核對班表再送出。')
      throw new Error(`${rows.length > 1 ? '整批未儲存。' : ''}${err.message}`)
    } finally {
      emit('busy', false)
    }
  })
}
</script>

<template>
  <form class="stack shift-form" :aria-busy="busy" @submit.prevent="save">
    <!-- 儲存時鎖住輸入，但保留表單和長清單的鍵盤捲動。 -->
    <fieldset class="stack" aria-label="班次設定" :tabindex="busy && !setup ? 0 : undefined">
      <template v-if="bulk">
        <fieldset :aria-describedby="error && field === 'shifts' ? id : undefined">
          <legend class="sr-only">要調整的班次</legend>
          <div class="spread">
            <b aria-live="polite">已選 {{ selected.length }} / {{ shifts.length }} 班</b>
            <button type="button" class="bare accent" :disabled="busy" @click="form.ids = selected.length === shifts.length ? [] : shifts.map(s => s.id)">
              {{ selected.length === shifts.length ? '全部取消' : '全選' }}
            </button>
          </div>
          <div class="shift-options" :tabindex="busy ? 0 : undefined">
            <label v-for="s in shifts" :key="s.id" class="check">
              <input v-model="form.ids" type="checkbox" :disabled="busy" :value="s.id" />
              <span class="grow">
                <span class="spread">{{ label(s) }} <span class="time">{{ s.start }}–{{ s.end }}</span></span>
                <small>{{ s.project || `沿用：${inherited}` }}</small>
                <small v-if="s.content">自訂：{{ s.content }}</small>
              </span>
            </label>
          </div>
        </fieldset>
        <div class="seg" role="group" aria-label="調整時間">
          <button type="button" :disabled="busy" :aria-pressed="!form.changeTime" @click="form.changeTime = false">保留各班時間</button>
          <button type="button" :disabled="busy" :aria-pressed="form.changeTime" @click="form.changeTime = true">統一時間</button>
        </div>
      </template>
      <template v-else>
        <div class="seg" role="group" aria-label="班次類型">
          <button type="button" :disabled="busy" :aria-pressed="form.kind === 'weekly'" @click="form.kind = 'weekly'">每週固定</button>
          <button type="button" :disabled="busy" :aria-pressed="form.kind === 'once'" @click="form.kind = 'once'">單次</button>
        </div>
        <fieldset v-if="form.kind === 'weekly'" :disabled="busy" :aria-describedby="error && field === 'days' ? id : undefined">
          <legend>{{ shift ? '星期' : '星期（可複選）' }}</legend>
          <div class="days">
            <button v-for="(name, i) in WEEKDAYS" :key="i" type="button" class="pick"
              :aria-label="name" :aria-pressed="form.days.includes(i)" @click="pick(i)">
              {{ name[1] }}<Icon v-if="form.days.includes(i)" name="check" :size="12" />
            </button>
          </div>
        </fieldset>
        <label v-else>日期<input v-model="form.date" :disabled="busy" required type="date" :min="store.me.today" /></label>
      </template>
      <fieldset v-if="form.changeTime" class="stack tight" :disabled="busy">
        <div class="pair">
          <label>簽到時間<input v-model="form.start" type="time" required
            :aria-invalid="!!timeIssue || (!!error && field === 'time')" :aria-describedby="timeIssue ? `${id}-time` : error && field === 'time' ? id : undefined" /></label>
          <label>簽退時間<input v-model="end" type="time" required
            :aria-invalid="!!timeIssue || (!!error && field === 'time')"
            :aria-describedby="timeIssue ? `${id}-time` : error && field === 'time' ? id : undefined" /></label>
        </div>
        <ShiftRail preview :start="form.start" :end="end" />
        <div class="spread">
          <label :for="`${id}-hours`">每班時數（小時）</label>
          <small :id="`${id}-span`" aria-live="polite">
            <template v-if="!timeIssue && end && duration % 60">
              <template v-if="duration >= 60">{{ Math.floor(duration / 60) }} 小時 </template>{{ duration % 60 }} 分鐘
            </template>
            <template v-else>可填小數，如 3.5</template>
            <span v-if="!timeIssue && end && form.hours !== null" class="sr-only">，簽退時間 {{ end }}</span>
          </small>
        </div>
        <div class="hour-row" role="group" aria-label="從簽到時間起算">
          <input :id="`${id}-hours`" v-model="hours" type="number" inputmode="decimal" step="any" placeholder="3.5"
            :aria-invalid="!!timeIssue && form.hours !== null" :aria-describedby="timeIssue ? `${id}-time` : `${id}-span`" />
          <button v-for="h in [2, 4, 5, 8]" :key="h" type="button" class="pick compact"
            :aria-label="`${h} 小時`" :aria-pressed="duration === h * 60" @click="hours = h">
            {{ h }}<span>小時</span>
          </button>
        </div>
        <p v-if="timeIssue" :id="`${id}-time`" class="error" role="alert">{{ timeIssue }}</p>
        <p v-else-if="!bulk && form.kind === 'once' && onLeave(form.date)" class="warn" role="status">這天已請假，取消請假後才會安排新的打卡。</p>
        <p v-else-if="!bulk && !shift && form.kind === 'weekly' && form.days.includes(weekday(store.me.today)) && form.start <= clock(store.now)" class="hint" role="status">今天的簽到時間已過，這個星期幾會從下週開始打卡。</p>
      </fieldset>
      <fieldset class="stack tight" :aria-describedby="error && field === 'project' ? id : undefined">
        <legend>計畫</legend>
        <div class="seg">
          <button v-if="bulk" type="button" :disabled="busy" :aria-pressed="form.projectMode === 'keep'" @click="form.projectMode = 'keep'">保留各班</button>
          <button type="button" :disabled="busy" :aria-pressed="form.projectMode === 'inherit'" @click="form.projectMode = 'inherit'">沿用設定</button>
          <button type="button" :disabled="busy" :aria-pressed="form.projectMode === 'fixed'" @click="form.projectMode = 'fixed'">固定計畫</button>
        </div>
        <template v-if="form.projectMode === 'inherit'">
          <p class="hint">{{ inherited }}</p>
          <div v-if="store.me.project_error" class="warn hint">
            {{ store.me.project_error }} <a href="#settings/work">檢查打卡設定</a>
          </div>
        </template>
        <template v-if="form.projectMode === 'fixed'">
          <div v-if="choices.length" ref="projectList" class="shift-options" role="radiogroup" aria-label="固定計畫全名" tabindex="0"
            :aria-invalid="!!error && field === 'project'" :aria-describedby="error && field === 'project' ? id : undefined">
            <label v-for="(option, index) in choices" :key="`${index}:${option.name}`" class="check">
              <input type="radio" :name="`${id}-project`" :checked="chosen?.name === option.name"
                :disabled="busy || option.duplicate || option.tooLong" @change="form.project = option.name" />
              <span class="grow">
                {{ option.name }}
                <small v-if="option.duplicate" class="warn">同名計畫，無法區分</small>
                <small v-else-if="option.tooLong" class="warn">名稱超過 500 字</small>
              </span>
            </label>
          </div>
          <div v-if="projectIssue" class="warn hint" role="status">
            <p v-if="form.project">{{ form.project }}</p>
            {{ projectIssue }}
            <template v-if="unchangedProject">保留原值可能無法打卡。</template>
            <a href="#settings/work">檢查打卡設定</a>
          </div>
        </template>
      </fieldset>
      <fieldset class="stack tight" :disabled="busy">
        <legend>工作內容</legend>
        <div class="seg">
          <button v-if="bulk" type="button" :aria-pressed="form.contentMode === 'keep'" @click="form.contentMode = 'keep'">保留各班</button>
          <button type="button" :aria-pressed="form.contentMode === 'inherit'" @click="form.contentMode = 'inherit'">沿用設定</button>
          <button type="button" :aria-pressed="form.contentMode === 'custom'" @click="form.contentMode = 'custom'">自訂內容</button>
        </div>
        <p v-if="form.contentMode === 'inherit'" class="hint">{{ store.me.content }}</p>
        <label v-if="form.contentMode === 'custom'">
          <span class="sr-only">自訂工作內容（最多 200 字）</span>
          <textarea v-model="form.content" required maxlength="200" rows="2" placeholder="工作內容，最多 200 字"
            :aria-invalid="!!error && field === 'content'" :aria-describedby="error && field === 'content' ? id : undefined"></textarea>
        </label>
      </fieldset>
      <p class="hint">
        打卡會留下真實工時。{{ bulk || shift ? '已簽到請保留簽到時間，本次仍用原計畫簽退。' : '未上班請跳過或請假。' }}
      </p>
      <p v-if="error" :id="id" ref="errorBox" tabindex="-1" class="error" role="alert">{{ error }}</p>
    </fieldset>
    <div class="actions end">
      <span v-if="form.changeTime && form.start && end && duration > 0" class="shift-range time">{{ form.start }}–{{ end }}</span>
      <button v-if="!setup" type="button" :disabled="busy" @click="emit('cancel')">取消</button>
      <button class="primary" :disabled="busy || !!timeIssue" :aria-describedby="timeIssue ? `${id}-time` : undefined">
        {{ busy ? '儲存中…' : bulk ? `套用至 ${selected.length} 班` : shift ? '儲存修改' : '加入排班' }}
      </button>
    </div>
  </form>
</template>

<style scoped>
.shift-form, .shift-form > fieldset { gap: 14px; }
.shift-form { container-type: inline-size; }
dialog .shift-form { display: flex; flex-direction: column; min-height: 0; }
dialog .shift-form > fieldset {
  position: relative;
  /* fieldset 要有明確高度，內層才會隨彈性配置縮小並捲動。 */
  height: 100dvh;
  max-height: max-content;
  min-height: 96px;
  overflow-y: auto;
  scroll-padding-block: 8px 24px;
  padding: 6px 6px 18px;
  scrollbar-width: thin;
  scrollbar-color: var(--control) transparent;
  /* 內容到底時，以跟著內容移動的底色蓋掉捲動陰影。 */
  background:
    linear-gradient(var(--surface), var(--surface)) bottom / 100% 18px no-repeat local,
    radial-gradient(ellipse at bottom, var(--lavender), transparent 70%) bottom / 100% 14px no-repeat scroll;
}
dialog .shift-form > .end { flex: none; padding-top: 10px; border-top: 1px solid var(--hair); }
.shift-range { margin-right: auto; color: var(--violet); font-size: .9375rem; font-weight: 700; white-space: nowrap; }
.days { display: grid; grid-template-columns: repeat(7, 1fr); gap: 6px; }
.days button { min-width: 44px; padding-inline: 0; position: relative; }
.days .icon { position: absolute; right: 1px; top: 1px; }
.hour-row { display: grid; grid-template-columns: minmax(0, 1.6fr) repeat(4, minmax(44px, 1fr)); gap: 6px; }
.hour-row button { padding-inline: 0; gap: 3px; }
.hour-row input { padding-inline: 6px; font-variant-numeric: tabular-nums; }
.shift-options {
  position: relative;
  max-height: clamp(154px, 28dvh, 244px);
  overflow-y: auto;
  padding-inline: 8px;
  background: var(--well);
  border: 1px solid var(--hair);
  border-radius: 10px;
}
.shift-options label { padding: 8px 6px; align-items: flex-start; }
.shift-options label + label { border-top: 1px solid var(--hair); }
.shift-options label:has(:checked) { background: var(--lavender); color: var(--violet); }
.shift-options label:has(:disabled) { cursor: not-allowed; color: var(--muted); }
.shift-options input[type="radio"] { width: 20px; height: 20px; min-height: 20px; flex: none; margin: 0; accent-color: var(--arc); }
.shift-options input:is([type="radio"], [type="checkbox"]) { margin-top: 2px; }
.shift-options small { display: block; }
.shift-options .spread { gap: 0 6px; }
.shift-options .time { white-space: nowrap; }
.shift-form .warn { color: var(--amber); }
.shift-form .seg button { padding-inline: 6px; white-space: normal; text-wrap: balance; }
.shift-form .pair { grid-template-columns: repeat(auto-fit, minmax(min(100%, 7.5rem), 1fr)); }
@media (max-width: 430px) {
  .days { grid-template-columns: repeat(4, 1fr); }
  .shift-form .pair { gap: 8px; }
  .shift-form input[type="time"] { padding-inline: 5px; }
}
@container (max-width: 20rem) {
  .hour-row { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .hour-row input { grid-column: 1 / -1; }
}
@container (max-width: 17rem) {
  .shift-range { font-size: .8125rem; flex-basis: 100%; }
  .hour-row button span { display: none; }
}
</style>

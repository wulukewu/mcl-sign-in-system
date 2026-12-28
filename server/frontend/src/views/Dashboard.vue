<script setup>
import { computed, ref } from 'vue'
import { ACTIONS, change, clock, confirmAction, dayOf, onLeave, punch, relativeDay, store, toast } from '../store'
import { advice, cause, matchesShift, overCap, result } from '../jobs'
import { useTask } from '../useTask'
import Dial from '../components/Dial.vue'
import JobNote from '../components/JobNote.vue'
import LeaveDialog from '../components/LeaveDialog.vue'
import Status from '../components/Status.vue'

defineProps({ section: String })
const me = computed(() => store.me)
const upcoming = computed(() => store.jobs.upcoming)
const last = computed(() => store.jobs.last_punch)
const recent = computed(() => store.jobs.history.slice(0, 5))
const leave = ref(false)
const expanded = ref(false)
const { busy, error, run } = useTask()
const manualIssue = ref(null)
const { error: manualError, run: runManual } = useTask()
const running = computed(() => store.running || upcoming.value.find(j => j.status === 'running')?.action)
const next = computed(() => upcoming.value.find(j => j.status === 'pending'))
const days = computed(() => {
  const groups = {}
  for (const job of upcoming.value) (groups[job.date] ??= []).push(job)
  return Object.entries(groups)
})
const spans = computed(() => {
  const today = [...store.jobs.history, ...upcoming.value].filter(j => j.date === me.value.today && j.shift_id)
  return today.filter(j => j.action === 'signin' && !['skipped', 'capped'].includes(j.status)).flatMap(job => {
    const end = today.find(j => j.shift_id === job.shift_id && j.action === 'signout')
    if (!end || job.due_at >= end.due_at) return []
    return [{ start: clock(job.due_at), end: clock(end.due_at) }]
  })
})
const attendance = computed(() => {
  const seen = store.jobs.attendance
  if (store.uncertain && store.uncertain !== 'check') return '待確認'
  if (running.value && running.value !== 'check') return `正在${ACTIONS[running.value]}`
  if (!seen) return next.value?.date === me.value.today && next.value.action === 'signin' ? '待簽到' : '尚無紀錄'
  if (seen.code === 'not_signed_in') return '未簽到'
  if (result(seen).problem) return '待確認'
  if (seen.action === 'signin') return seen.date === me.value.today ? '簽到中' : '簽退待確認'
  return seen.date === me.value.today ? '已簽退' : '未簽到'
})
const stalled = computed(() => store.now - me.value.last_tick >= 60)
const blocked = computed(() => store.offline || stalled.value || !me.value.cred_mode || me.value.cred_error)
const automation = computed(() => {
  if (store.offline) return '資料未同步'
  if (!me.value.enabled) return '自動打卡已暫停'
  if (stalled.value) return '排程未回應'
  if (!me.value.cred_mode) return '尚未設定登入'
  if (me.value.cred_error) return '登入資料失效'
  return '自動打卡已開啟'
})
const todayNote = computed(() => {
  if (onLeave(me.value.today)) return '今天請假'
  if (upcoming.value.some(j => j.date === me.value.today && j.status === 'skipped')) return '今天已跳過'
  return '今天沒有待執行的打卡'
})
const countdown = computed(() => {
  const left = Math.ceil((next.value.due_at - store.now) / 60)
  if (left <= 0) return '等待排程執行'
  const hours = Math.floor(left / 60)
  return `還有 ${[hours && `${hours} 小時`, left % 60 && `${left % 60} 分`].filter(Boolean).join(' ')}`
})
const nextNote = computed(() => {
  if (!me.value.enabled) return '暫停期間不會自動簽退。'
  if (!next.value) return todayNote.value
  if (blocked.value) return me.value.cred_error || !me.value.cred_mode ? '更新登入資料後才能打卡' : '請確認排程狀態'
  if (overCap(next.value)) return '預計超過上限，不會簽到'
  if (onLeave(me.value.today) && next.value.date === me.value.today && next.value.action === 'signout') return '今天請假，原班仍會簽退'
  return next.value.date !== me.value.today ? todayNote.value : countdown.value
})
const used = computed(() => Math.min(1, me.value.worked_seconds / (3600 * me.value.monthly_cap)))
const planMissing = computed(() => !me.value.cred_mode || !store.schedule.shifts.length)

async function toggleEnabled() {
  const enabled = !me.value.enabled
  if (!await confirmAction(enabled ? '恢復自動打卡？' : '暫停自動打卡？', enabled
    ? '依現有班表重新排程，不會補打已過的簽到。請核對接下來的簽退。'
    : '暫停後不會自動簽到或簽退。已簽到請自行簽退，執行中的打卡不會取消。',
  enabled ? '恢復自動打卡' : '確定暫停')) return
  run(() => change('PUT', '/enabled', { enabled }, enabled ? '已恢復自動打卡' : '已暫停自動打卡'))
}

function restoreIssue(job) {
  if (!me.value.enabled) return '請先恢復自動打卡'
  if (onLeave(job.date)) return '請先取消請假'
  const pair = upcoming.value.filter(j => j.date === job.date && j.shift_id === job.shift_id && j.status === 'skipped')
  if (!pair.every(matchesShift)) return '原班表已變更'
  return ''
}
async function toggleSkip(job) {
  const restore = job.status === 'skipped'
  const same = upcoming.value.filter(j => j.date === job.date && j.shift_id === job.shift_id && j.id !== job.id)
  const effect = restore
    ? same.some(j => j.status === 'skipped') ? '同一班尚未到期的簽到、簽退都會恢復。' : '這次打卡將依原定時間執行。'
    : job.action === 'signin' ? '同一班的簽退也會一起跳過。' : '簽到不受影響。已簽到請自行簽退。'
  const verb = restore ? '恢復' : '跳過'
  if (!await confirmAction(`${verb} ${dayOf(job.date)} ${clock(job.due_at)} 的${ACTIONS[job.action]}？`, effect, `確定${verb}`)) return
  run(() => change('POST', `/jobs/${job.id}/${restore ? 'unskip' : 'skip'}`, {}, `已${verb}這次打卡`))
}
async function manual(action) {
  const name = ACTIONS[action]
  const reminder = attendance.value.includes('確認') ? '上次狀態不明，請先查人事系統。' : ''
  if (!await confirmAction(`現在手動${name}？`, `${reminder}「${me.value.project}」會在人事系統留下真實工時紀錄，不會更動原排程。`, `確認${name}`)) return
  store.toast = null
  manualIssue.value = null
  runManual(async () => {
    const job = await punch(action)
    if (!job) return
    if (result(job).problem) manualIssue.value = job
    else toast(`${name}：${result(job).label}`)
  })
}
</script>

<template>
  <div class="page-title dash-title">
    <div class="actions"><h1>今日總覽</h1><span class="hint">{{ dayOf(me.today) }}</span></div>
    <div class="actions">
      <button @click="leave = true"><Icon name="leave" />請假</button>
      <button :class="{ primary: !me.enabled }" :aria-disabled="busy" @click="!busy && toggleEnabled()">
        <Icon :name="me.enabled ? 'pause' : 'play'" />{{ me.enabled ? '暫停' : '恢復' }}<span class="long">自動打卡</span>
      </button>
    </div>
  </div>
  <div v-if="error" class="notice bad" role="alert"><Icon name="alert" />{{ error }}</div>
  <div class="overview">
    <section class="surface instrument hero" aria-label="今日狀態">
      <Dial :spans="spans" />
      <div class="current" aria-live="polite">
        <span class="status" :class="!me.enabled || blocked ? 'warn' : 'good'">
          <Icon :name="!me.enabled ? 'pause' : blocked ? 'alert' : 'auto'" :size="16" />{{ automation }}
        </span>
        <h2 :class="{ warn: attendance.includes('確認') }">{{ attendance }}</h2>
        <div v-if="last" class="last">
          <span>{{ relativeDay(last.date) }} <span class="time">{{ clock(last.finished_at || last.due_at) }}</span> {{ last.status === 'already' ? '' : ACTIONS[last.action] }}</span>
          <Status :job="last" />
        </div>
        <p v-else-if="next" class="hint">尚無打卡紀錄</p>
      </div>
      <div class="next">
        <div>
          <p v-if="!me.enabled" class="next-main">排程暫停中</p>
          <p v-else-if="next" class="next-main">
            {{ relativeDay(next.date) }} <b class="time">{{ clock(next.due_at) }}</b>
            {{ blocked || overCap(next) ? '預排' : '自動' }}{{ ACTIONS[next.action] }}
          </p>
          <p v-else class="next-main">七天內無待打卡項目</p>
          <p class="hint" :class="{ warn: next && overCap(next) }">{{ nextNote }}</p>
        </div>
        <button v-if="next && me.enabled" class="bare accent compact shortcut" @click="!busy && toggleSkip(next)">跳過<Icon name="skip" :size="16" /></button>
      </div>
    </section>

    <section v-if="last && result(last).problem || me.cred_error || me.notify_error || stalled || attendance === '簽退待確認' || planMissing" class="alerts stack tight">
      <div v-if="last && result(last).problem" class="notice" :class="result(last).tone" role="alert">
        <Icon :name="result(last).icon" />
        <div class="grow">
          <b>{{ ACTIONS[last.action] }}：{{ cause(last) }}</b>
          <JobNote :job="last" summary />
        </div>
        <a v-if="advice(last)[1] === 'portal'" href="#settings/portal">更新登入資料</a>
        <a v-else-if="advice(last)[1] === 'work'" href="#settings/work">打卡設定</a>
        <a v-else href="#history">查看紀錄</a>
      </div>
      <div v-if="attendance === '簽退待確認'" class="notice warn"><Icon name="alert" />先前的簽到沒有對應的簽退，請到人事系統核對。</div>
      <div v-if="stalled && !store.offline" class="notice bad"><Icon name="alarm" />排程超過一分鐘未回應，請通知管理員並確認打卡紀錄。</div>
      <div v-if="me.cred_error && (!last || advice(last)[1] !== 'portal')" class="notice bad">
        <Icon name="lock" /><p class="grow">{{ me.cred_error }}。更新前無法打卡。</p><a href="#settings/portal">更新登入資料</a>
      </div>
      <div v-else-if="planMissing" class="notice accent">
        <Icon name="schedule" /><b class="grow">{{ !me.cred_mode ? '先測試 Portal 登入' : '還沒有排班' }}</b>
        <a :href="!me.cred_mode ? '#setup' : '#setup/schedule'">繼續設定<Icon name="right" /></a>
      </div>
      <div v-if="me.notify_error" class="notice warn">
        <Icon name="notify" /><p class="grow">通知未送達：{{ me.notify_error }}</p><a href="#settings/notify">檢查通知</a>
      </div>
    </section>

    <section class="surface pad month stack">
      <div class="spread"><h2>本月工時</h2><a class="square muted" href="#settings/work" title="設定每月上限" aria-label="設定每月上限"><Icon name="settings" /></a></div>
      <div class="hours"><b class="time">{{ me.worked_hours.toFixed(1) }}</b><span v-if="me.monthly_cap"> / {{ me.monthly_cap }}</span> 小時</div>
      <div v-if="me.monthly_cap" class="meter" role="meter" aria-label="本月工時" :aria-valuenow="Math.min(me.worked_hours, me.monthly_cap)" :aria-valuemax="me.monthly_cap">
        <span v-for="n in 40" :key="n" :class="{ filled: n <= Math.round(used * 40), full: used >= 1 }"></span>
      </div>
      <p class="hint">{{ me.monthly_cap && used >= 1 ? '已達上限，暫不簽到。' : '' }}僅計面板紀錄，以人事系統為準。</p>
      <div class="rule stack tight">
        <h2>手動打卡</h2>
        <div class="actions punch">
          <button v-for="name in ['signin', 'signout']" :key="name" :aria-disabled="!!(busy || running || store.offline || me.cred_error || !me.cred_mode)"
            :disabled="!!(store.offline || me.cred_error || !me.cred_mode)" @click="!busy && !running && manual(name)">
            <Icon :name="running === name ? 'refresh' : name" :class="{ spin: running === name }" />{{ ACTIONS[name] }}{{ running === name ? '中…' : '' }}
          </button>
        </div>
        <p v-if="!me.cred_mode || me.cred_error" class="hint">請先更新登入資料。</p>
        <p v-if="manualError" class="error" role="alert">{{ manualError }}</p>
        <div v-if="manualIssue" class="stack tight" role="alert">
          <div class="actions">
            <b>{{ clock(manualIssue.due_at) }} {{ ACTIONS[manualIssue.action] }}</b>
            <Status :job="manualIssue" />
          </div>
          <JobNote :job="manualIssue" summary />
        </div>
      </div>
    </section>

    <section class="surface pad agenda">
      <div class="spread"><h2>接下來 7 天</h2><a href="#schedule">調整排班<Icon name="right" :size="17" /></a></div>
      <div v-if="!days.length" class="empty">
        <Icon name="schedule" :size="30" />{{ me.enabled ? '這週沒有待打卡項目' : '已暫停自動打卡' }}
      </div>
      <div v-for="([date, jobs], i) in days" :key="date" class="agenda-day" :class="{ later: i > 0 && !expanded }">
        <h3><span>{{ dayOf(date) }}</span><small v-if="date === me.today" class="good">今天</small></h3>
        <ul>
          <li v-for="job in jobs" :key="job.id">
            <span class="time" :class="{ strike: job.status === 'skipped' }">{{ clock(job.due_at) }}</span>
            <span>{{ ACTIONS[job.action] }}</span>
            <div class="grow">
              <span v-if="job.status === 'pending' && overCap(job)" class="status warn">可能超限</span>
              <Status v-else :job="job" />
            </div>
            <small v-if="job.status === 'skipped' && restoreIssue(job)" class="restore-note">{{ restoreIssue(job) }}</small>
            <button v-else-if="job.status !== 'running'" class="compact" :aria-disabled="busy"
              :aria-label="`${job.status === 'skipped' ? '恢復' : '跳過'} ${dayOf(date)} ${clock(job.due_at)} ${ACTIONS[job.action]}`"
              @click="!busy && toggleSkip(job)">{{ job.status === 'skipped' ? '恢復' : '跳過' }}</button>
          </li>
        </ul>
      </div>
      <button v-if="days.length > 1" class="more-days bare accent" :aria-expanded="expanded" @click="expanded = !expanded">
        {{ expanded ? '收合班表' : `展開其餘 ${days.length - 1} 天` }}<Icon name="chevron" :size="16" />
      </button>
    </section>

    <section class="surface pad recent">
      <div class="spread"><h2>最近紀錄</h2><a href="#history">全部<Icon name="right" :size="17" /></a></div>
      <ul v-if="recent.length">
        <li v-for="j in recent" :key="j.id">
          <div class="grow"><b>{{ ACTIONS[j.action] }}</b><small>{{ relativeDay(j.date) }} {{ clock(j.due_at) }}</small></div>
          <Status :job="j" />
        </li>
      </ul>
      <div v-else class="empty"><Icon name="history" :size="30" />還沒有打卡紀錄</div>
      <a v-if="!me.has_discord && !me.has_webhook" href="#settings/notify"><Icon name="notify" />設定 Discord 通知</a>
    </section>
  </div>
  <LeaveDialog v-if="leave" @close="leave = false" />
</template>

<style>
.dash-title .long { margin-left: -7px; }
.dash-title .hint { padding: 4px 0 0 6px; font-size: 1rem; }
.overview {
  display: grid; gap: var(--gap);
  grid-template-columns: minmax(0, 1.85fr) minmax(312px, 1fr);
  grid-template-areas: "dial month" "agenda recent";
  align-items: start;
}
.overview:has(.alerts) { grid-template-areas: "dial month" "alerts alerts" "agenda recent"; }
.hero {
  grid-area: dial; align-self: stretch; display: grid;
  grid-template-columns: minmax(0, .98fr) minmax(0, 1fr);
  grid-template-rows: 1fr auto; column-gap: 6%;
  padding: var(--pad) calc(var(--pad) + 6px) var(--pad) var(--pad);
  align-items: center;
}
.hero .dial { grid-row: 1 / 3; width: 100%; max-width: 315px; justify-self: center; }
.hero .dial::before, .hero .dial::after { mask-image: linear-gradient(90deg, black 60%, transparent); }
.current { position: relative; }
.current h2 { margin: 14px 0 10px; font-size: clamp(1.75rem, 3vw, 2.375rem); letter-spacing: .02em; }
.last { color: var(--muted); font-size: .9375rem; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
.last .time { color: var(--ink); }
.next {
  position: relative;
  padding-block: 20px 10px;
  margin-top: 14px;
  border-top: 1px dashed color-mix(in srgb, var(--muted) 45%, transparent);
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
}
.next-main { font-size: 1rem; font-weight: 600; }
.next-main .time { font-size: 1.5rem; color: var(--violet); }
.next .hint { margin-top: 4px; }
.alerts { grid-area: alerts; }
.month { grid-area: month; gap: 12px; align-self: stretch; align-content: space-between; }
.month > .spread { margin: -8px -9px -8px 0; }
.hours { color: var(--muted); line-height: 1.2; }
.hours .time { font-size: 2.25rem; color: var(--ink); letter-spacing: -.045em; margin-right: 3px; }
.meter { display: flex; height: 14px; gap: 3px; }
.meter span { flex: 1; border-radius: 2px; background: var(--track); }
.meter span.filled { background: var(--green); }
.meter span.filled.full { background: var(--amber); }
.month .rule { margin-top: 7px; }
.punch button { flex: 1; }
.punch button:first-child .icon { color: var(--green); }
.punch button:last-child .icon { color: var(--violet); }
.agenda { grid-area: agenda; }
.agenda > .spread, .recent > .spread { margin-block: -8px 10px; }
.agenda-day { display: grid; grid-template-columns: 130px minmax(0, 1fr); padding: 10px 0; border-top: 1px solid var(--hair); }
.agenda-day:last-child { padding-bottom: 0; }
.agenda-day h3 { display: flex; flex-direction: column; gap: 5px; padding-top: 18px; font-size: .9375rem; }
.agenda-day li, .recent li { display: flex; align-items: center; gap: 16px; min-height: 58px; font-size: .9375rem; }
.agenda-day .time { font-size: 1.125rem; font-weight: 600; }
.agenda-day .grow { padding-left: 4%; }
.agenda-day .strike { color: var(--muted); text-decoration: line-through; }
.agenda-day li { position: relative; padding-left: 26px; }
.agenda-day li::before, .agenda-day li:not(:last-child)::after {
  content: ""; position: absolute; top: 50%; left: 6px; height: 100%;
  border-left: 1px dashed var(--control);
}
.agenda-day li::before {
  z-index: 1; width: 8px; height: 8px; margin-top: -6px; left: 0; background: var(--surface);
  border-radius: 50%; border: 2px solid var(--arc);
}
.agenda-day li:has(.strike)::before { border-color: var(--control); }
.more-days { display: none; }
.restore-note { max-width: 7em; }
.recent { grid-area: recent; }
.recent li { border-top: 1px solid var(--hair); padding: 12px 0; }
.recent small { display: block; }
@media (max-width: 1060px) {
  .hero { column-gap: 3%; grid-template-columns: minmax(0, .85fr) minmax(0, 1fr); }
  .agenda-day { grid-template-columns: 110px minmax(0, 1fr); }
}
@media (max-width: 960px) {
  .overview, .overview:has(.alerts) { grid-template-columns: minmax(0, 1fr); grid-template-areas: "dial" "alerts" "agenda" "month" "recent"; }
  .overview:not(:has(.alerts)) { grid-template-areas: "dial" "agenda" "month" "recent"; }
  .hero { grid-template-columns: minmax(0, .9fr) minmax(0, 1fr); column-gap: 6%; }
  .hero .dial { max-width: 260px; }
  .current h2 { font-size: 2rem; }
  .agenda-day.later { display: none; }
  .more-days { display: flex; width: 100%; border-top: 1px solid var(--hair); border-radius: 0; padding: 14px 0 0; }
  .more-days .icon { transform: rotate(90deg); }
  .more-days[aria-expanded="true"] .icon { transform: rotate(-90deg); }
}
@media (max-width: 740px) {
  .dash-title .long { display: none; }
  .dash-title > .actions:first-child { display: grid; gap: 2px; }
  .dash-title .hint { padding: 0; font-size: .8125rem; }
  .dash-title button { font-size: .875rem; padding-inline: 11px; }
  .agenda-day { grid-template-columns: minmax(0, 1fr); gap: 4px; }
  .agenda-day h3 { flex-direction: row; align-items: center; gap: 10px; padding: 4px 0 0; }
  .agenda-day li { gap: 12px; min-height: 54px; }
  .agenda-day .grow { padding-left: 0; }
  .agenda-day .time { font-size: 1rem; }
}
@media (max-width: 620px) {
  .hero { grid-template-columns: 47% minmax(0, 1fr); column-gap: 5%; padding: var(--pad); }
  .hero .dial { grid-row: auto; width: 108%; }
  .next { grid-column: 1 / -1; padding: 13px 0 0; margin-top: 18px; }
  .shortcut { padding-inline: 6px; }
  .current h2 { font-size: clamp(1.375rem, 6.6vw, 1.75rem); margin: 7px 0 6px; }
  .last, .current .hint, .current .status { font-size: .8125rem; }
  .last { display: grid; }
  .agenda-day li { padding-left: 20px; }
  .current .status { gap: 4px; }
  .next-main .time { font-size: 1.25rem; }
  .next-main { font-size: .9375rem; }
}
@media (max-width: 370px) {
  .agenda-day li { gap: 9px; font-size: .875rem; flex-wrap: wrap; padding-left: 0; }
  .agenda-day li::before, .agenda-day li:not(:last-child)::after { display: none; }
  .agenda-day .status { font-size: .8125rem; gap: 3px; }
  .agenda-day li .compact { padding-inline: 9px; }
  .restore-note { flex-basis: 100%; max-width: none; padding-bottom: 8px; }
  .current h2 { font-size: 1.25rem; }
  .current .status { white-space: normal; }
  .dash-title button { padding-inline: 9px; }
}
</style>

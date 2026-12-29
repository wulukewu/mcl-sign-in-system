<script setup>
import { computed, ref, watch } from 'vue'
import { ACTIONS, change, clock, confirmAction, dayOf, durationLabel, isPunch, onLeave, refresh, relativeDay, store } from '../store'
import { advice, cause, matchesShift, overCap, plannedProject, projectRule, result } from '../jobs'
import { checkProjects } from '../projects'
import { useTask } from '../useTask'
import Dial from '../components/Dial.vue'
import JobNote from '../components/JobNote.vue'
import LeaveDialog from '../components/LeaveDialog.vue'
import ManualPunch from '../components/ManualPunch.vue'
import Status from '../components/Status.vue'

defineProps({ section: String })
const me = computed(() => store.me)
const upcoming = computed(() => store.jobs.upcoming.filter(j => isPunch(j.action)))
const last = computed(() => isPunch(store.jobs.last_punch?.action) ? store.jobs.last_punch : null)
const open = computed(() => me.value.open_projects || [])
const showPlans = ref(false)
const recent = computed(() => store.jobs.history.slice(0, 5))
const leave = ref(false)
const expanded = ref(false)
const { busy, error, run } = useTask()
const manual = ref('')
const running = computed(() => store.running || (!store.offline && upcoming.value.find(j => j.status === 'running')?.action))
const next = computed(() => upcoming.value.find(j => j.status === 'pending'))
const unresolved = job => !!job.project_error || (job.project_preview === null && !job.resolved_project && job.project_mode !== 'exact')
const recordPlan = job => job.resolved_project || projectRule(job)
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
  if (isPunch(store.uncertain)) return '待確認'
  if (isPunch(running.value)) return `正在${ACTIONS[running.value]}`
  if (seen && seen.code !== 'not_signed_in' && result(seen).problem) return '待確認'
  // Signing out of one project says nothing about an open shift in another.
  if (open.value.length) return seen && seen.date !== me.value.today ? '簽退待確認' : '簽到中'
  if (!seen) return next.value?.date === me.value.today && next.value.action === 'signin' ? '待簽到' : '尚無紀錄'
  if (seen.code === 'not_signed_in') return '未簽到'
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
  if (unresolved(next.value)) return '請核對計畫清單與排班'
  if (onLeave(me.value.today) && next.value.date === me.value.today && next.value.action === 'signout') return '今天請假，原班仍會簽退'
  return next.value.date !== me.value.today ? todayNote.value : countdown.value
})
const budget = computed(() => {
  const { monthly_cap, worked_seconds, open_seconds = 0 } = me.value
  if (!monthly_cap) return null
  const limit = monthly_cap * 3600
  const total = worked_seconds + open_seconds
  return {
    total,
    paired: Math.min(1, worked_seconds / limit),
    used: Math.min(1, total / limit),
    remaining: Math.max(0, limit - total),
  }
})
const listMissing = computed(() => me.value.cred_mode && !me.value.cred_error && me.value.projects_at == null)
const planMissing = computed(() => listMissing.value || !me.value.cred_mode || !store.schedule.shifts.length)

watch(() => open.value.length, count => {
  if (!count) showPlans.value = false
})

function loadProjects() {
  const from = location.hash
  run(async () => {
    await checkProjects()
    if (store.me && store.test && location.hash === from) location.hash = '#settings/work'
  })
}

async function toggleEnabled() {
  const enabled = !me.value.enabled
  if (!await confirmAction(enabled ? '恢復自動打卡？' : '暫停自動打卡？', enabled
    ? '依現有班表重新排程，不會補打已過的簽到。請核對接下來的簽退。'
    : '暫停後不會自動簽到或簽退。已簽到請自行簽退，執行中的打卡不會取消。',
  enabled ? '恢復自動打卡' : '確定暫停')) return
  run(() => change('PUT', '/enabled', { enabled }, enabled ? '已恢復自動打卡' : '已暫停自動打卡'))
}

function restoreIssue(job) {
  if (job.due_at <= store.now) return '已過期'
  if (!me.value.enabled) return '請先恢復自動打卡'
  if (onLeave(job.date)) return '請先取消請假'
  const pair = upcoming.value.filter(j => j.date === job.date && j.shift_id === job.shift_id && j.status === 'skipped')
  if (job.action === 'signout') {
    const mate = j => j.date === job.date && j.shift_id === job.shift_id && j.action === 'signin'
    const signin = upcoming.value.find(mate) || store.jobs.history.find(mate)
    if (signin?.status === 'skipped' && signin.due_at <= store.now) return '原簽到已過期'
  }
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
  if (!await confirmAction(`${verb} ${dayOf(job.date)} ${clock(job.due_at)} 的${ACTIONS[job.action]}？`,
    `${plannedProject(job)}。${effect}`, `確定${verb}`)) return
  const current = upcoming.value.find(j => j.id === job.id)
  if (!current || current.status !== job.status || current.due_at !== job.due_at
    || plannedProject(current) !== plannedProject(job) || (restore && restoreIssue(current))) {
    error.value = '這次打卡已變更或過期，請重新核對。'
    return
  }
  run(async () => {
    try {
      await change('POST', `/jobs/${job.id}/${restore ? 'unskip' : 'skip'}`, { expected: [job, ...same] }, `已${verb}這次打卡`)
    } catch (err) {
      if (err.status === 409) await refresh()
      throw err
    }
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
        <span class="status automation" :class="!me.enabled || blocked ? 'warn' : 'good'">
          <Icon :name="!me.enabled ? 'pause' : blocked ? 'alert' : 'auto'" :size="16" />{{ automation }}
        </span>
        <h2 :class="{ warn: attendance.includes('確認') }">{{ attendance }}</h2>
        <button v-if="open.length" class="bare accent plan-toggle" :aria-expanded="showPlans"
          aria-controls="open-plans" @click="showPlans = !showPlans">
          <span v-if="open.length > 1">{{ open.length }} 個計畫未簽退</span>
          <span v-else class="clip plan-name" :title="open[0]"><span class="sr-only">未簽退計畫：</span>{{ open[0] }}</span>
          <Icon name="chevron" class="chevron" :size="15" />
        </button>
        <div v-if="last" class="last">
          <span>上次：{{ relativeDay(last.date) }} <span class="time">{{ clock(last.finished_at || last.due_at) }}</span></span>
          <span class="last-result">{{ last.status === 'already' ? '' : ACTIONS[last.action] }}<Status :job="last" /></span>
          <small v-if="open.length !== 1 || last.resolved_project !== open[0]" class="clip" :title="recordPlan(last)">{{ recordPlan(last) }}</small>
        </div>
        <p v-else-if="next && attendance === '待簽到'" class="hint">尚無打卡紀錄</p>
        <button class="bare compact accent inspect" title="查詢人事系統簽到狀態，不會打卡" aria-haspopup="dialog" :aria-disabled="!!(busy || running)"
          @click="!busy && !running && (manual = 'inspect')">
          <Icon :name="running === 'inspect' ? 'refresh' : 'clock'" :class="{ spin: running === 'inspect' }" :size="16" />
          {{ running === 'inspect' ? '查詢中…' : '唯讀查詢' }}
        </button>
      </div>
      <div v-if="open.length" v-show="showPlans" id="open-plans" class="open-plans">
        <p class="hint">面板尚未記錄簽退的計畫</p>
        <ul><li v-for="name in open" :key="name">{{ name }}</li></ul>
      </div>
      <div class="next">
        <div>
          <p v-if="!me.enabled" class="next-main">排程暫停中</p>
          <p v-else-if="next" class="next-main">
            <span>{{ relativeDay(next.date) }}</span> <b class="time">{{ clock(next.due_at) }}</b>
            <span>{{ blocked || overCap(next) || unresolved(next) ? '預排' : '自動' }}{{ ACTIONS[next.action] }}</span>
          </p>
          <p v-else class="next-main">七天內無待打卡項目</p>
          <p class="hint" :class="{ warn: next && (overCap(next) || unresolved(next)) }">{{ nextNote }}</p>
        </div>
        <button v-if="next && me.enabled" class="bare accent compact shortcut" @click="!busy && toggleSkip(next)">跳過<Icon name="skip" :size="16" /></button>
        <p v-if="next && me.enabled" class="clip plan-name next-plan" :title="plannedProject(next)">{{ plannedProject(next) }}</p>
      </div>
    </section>

    <section v-if="last && result(last).problem || me.cred_error || me.project_error || me.notify_error || stalled || attendance === '簽退待確認' || planMissing" class="alerts stack tight">
      <div v-if="last && result(last).problem" class="notice" :class="result(last).tone" role="alert">
        <Icon :name="result(last).icon" />
        <div class="grow">
          <b>{{ relativeDay(last.date) }} <span class="time">{{ clock(last.due_at) }}</span> {{ ACTIONS[last.action] }}：{{ cause(last) }}</b>
          <JobNote :job="last" summary />
        </div>
        <a v-if="advice(last)[1] === 'portal'" href="#settings/portal">更新登入資料</a>
        <a v-else-if="advice(last)[1] === 'work'" href="#settings/work">打卡設定</a>
        <a v-else href="#history">查看紀錄</a>
      </div>
      <div v-if="attendance === '簽退待確認'" class="notice warn"><Icon name="alert" />先前的簽到沒有對應的簽退，請到人事系統核對。</div>
      <div v-if="me.project_error" class="notice warn">
        <Icon name="work" /><div class="grow"><b>預設計畫待確認</b><p>{{ me.project_error }}</p></div>
        <a href="#settings/work">修正預設計畫</a>
      </div>
      <div v-if="stalled && !store.offline" class="notice bad"><Icon name="alarm" />排程超過一分鐘未回應，請通知管理員並確認打卡紀錄。</div>
      <div v-if="me.cred_error && (!last || advice(last)[1] !== 'portal')" class="notice bad">
        <Icon name="lock" /><p class="grow">{{ me.cred_error }}。更新前無法打卡。</p><a href="#settings/portal">更新登入資料</a>
      </div>
      <div v-else-if="listMissing" class="notice accent">
        <Icon name="work" />
        <div class="grow"><b>選擇打卡計畫</b><p>用已存的 Portal 資料讀取清單，不會打卡。</p></div>
        <button class="compact primary" :disabled="busy || !!running || !!store.offline" @click="loadProjects">
          {{ running === 'check' ? '讀取中…' : '載入清單' }}
        </button>
      </div>
      <div v-else-if="planMissing && !me.project_error && !me.cred_error" class="notice accent">
        <Icon name="schedule" /><b class="grow">{{ !me.cred_mode ? '先測試 Portal 登入' : '還沒有排班' }}</b>
        <a :href="!me.cred_mode ? '#setup' : '#setup/schedule'">繼續設定<Icon name="right" /></a>
      </div>
      <div v-if="me.notify_error" class="notice warn">
        <Icon name="notify" /><p class="grow">通知未送達：{{ me.notify_error }}</p><a href="#settings/notify">檢查通知</a>
      </div>
    </section>

    <section class="surface pad month stack">
      <div class="spread">
        <h2>本月工時</h2>
        <div class="actions">
          <a href="#history/hours">計畫明細<Icon name="right" :size="16" /></a>
          <a class="square muted" href="#settings/work" title="設定每月上限" aria-label="設定每月上限"><Icon name="settings" /></a>
        </div>
      </div>
      <div class="allowance">
        <div class="hours">
          <span v-if="!budget">已配對 <b>{{ durationLabel(me.worked_seconds) }}</b></span>
          <span v-else-if="budget.remaining">剩餘 <b>{{ durationLabel(budget.remaining) }}</b></span>
          <b v-else class="warn">已達上限</b>
          <small>{{ budget ? `上限 ${me.monthly_cap} 小時` : '未設上限' }}</small>
        </div>
        <div v-if="budget" class="meter" role="meter" aria-label="本月已計入上限的工時"
          :aria-valuenow="Math.min(me.monthly_cap, budget.total / 3600)" :aria-valuemax="me.monthly_cap"
          :aria-valuetext="`已用 ${durationLabel(budget.total)}，上限 ${me.monthly_cap} 小時`">
          <span class="reserved" :style="{ transform: `scaleX(${budget.used})` }"></span>
          <span class="paired" :style="{ transform: `scaleX(${budget.paired})` }"></span>
        </div>
        <div v-if="budget || me.open_seconds" class="spread">
          <span v-if="budget" class="good">已配對 {{ durationLabel(me.worked_seconds) }}</span>
          <span v-if="me.open_seconds" class="accent">未簽退 {{ durationLabel(me.open_seconds) }}</span>
        </div>
      </div>
      <p class="hint">
        <span v-if="budget && !budget.remaining" class="warn">暫不簽到。</span>
        {{ budget && me.open_seconds ? '含今日未簽退時間，' : '合計所有計畫的配對工時，' }}以人事系統為準。
      </p>
      <div class="rule stack tight">
        <div class="spread">
          <h2>手動打卡</h2>
          <a v-if="me.cred_mode && !listMissing" href="#settings/work">切換預設計畫<Icon name="right" :size="16" /></a>
        </div>
        <div class="actions punch">
          <button v-for="name in ['signin', 'signout']" :key="name" :aria-disabled="!!(busy || running || store.offline || me.cred_error || !me.cred_mode)"
            aria-haspopup="dialog" :disabled="!!(store.offline || me.cred_error || !me.cred_mode)" @click="!busy && !running && (manual = name)">
            <Icon :name="running === name ? 'refresh' : name" :class="{ spin: running === name }" />{{ ACTIONS[name] }}{{ running === name ? '中…' : '' }}
          </button>
        </div>
        <p v-if="!me.cred_mode || me.cred_error" class="hint">請先更新登入資料。</p>
        <p v-else-if="open.length" class="hint">簽退時優先使用原簽到計畫。</p>
      </div>
    </section>

    <section class="surface pad agenda">
      <div class="spread"><h2>接下來 7 天</h2><a href="#schedule">調整排班<Icon name="right" :size="17" /></a></div>
      <div v-if="!days.length" class="empty">
        <Icon name="schedule" :size="30" />{{ me.enabled ? '這週沒有待打卡項目' : '已暫停自動打卡' }}
      </div>
      <div v-for="([date, jobs], i) in days" :id="`agenda-${date}`" :key="date" class="agenda-day" :class="{ later: i > 0 && !expanded }">
        <h3><span>{{ dayOf(date) }}</span><small v-if="date === me.today" class="good">今天</small></h3>
        <ul>
          <li v-for="job in jobs" :key="job.shift_id ? `${job.shift_id}:${job.action}` : job.id">
            <div class="grow slot">
              <div class="actions">
                <span class="time" :class="{ strike: job.status === 'skipped' }">{{ clock(job.due_at) }}</span>
                <span>{{ ACTIONS[job.action] }}</span>
                <span v-if="job.status === 'pending' && overCap(job)" class="status warn">可能超限</span>
                <span v-else-if="job.status === 'pending' && unresolved(job)" class="status warn">待確認</span>
                <Status v-else :job="job" />
              </div>
              <small>{{ plannedProject(job) }}</small>
              <small v-if="job.status === 'pending' && job.project_error && job.project_error !== me.project_error" class="warn">{{ job.project_error }}</small>
            </div>
            <small v-if="job.status === 'skipped' && restoreIssue(job)" class="restore-note">{{ restoreIssue(job) }}</small>
            <button v-else-if="job.status !== 'running'" class="compact" :aria-disabled="busy"
              :aria-label="`${job.status === 'skipped' ? '恢復' : '跳過'} ${dayOf(date)} ${clock(job.due_at)} ${ACTIONS[job.action]}，${plannedProject(job)}`"
              @click="!busy && toggleSkip(job)">{{ job.status === 'skipped' ? '恢復' : '跳過' }}</button>
          </li>
        </ul>
      </div>
      <button v-if="days.length > 1" class="more-days bare accent" :aria-expanded="expanded"
        :aria-controls="days.slice(1).map(([date]) => `agenda-${date}`).join(' ')" @click="expanded = !expanded">
        {{ expanded ? '收合班表' : `展開其餘 ${days.length - 1} 天` }}<Icon name="chevron" :size="16" />
      </button>
    </section>

    <section class="surface pad recent">
      <div class="spread"><h2>最近紀錄</h2><a href="#history">全部<Icon name="right" :size="17" /></a></div>
      <ul v-if="recent.length">
        <li v-for="j in recent" :key="j.id">
          <div class="grow">
            <b>{{ ACTIONS[j.action] }}</b> <small>{{ relativeDay(j.date) }} {{ clock(j.action === 'inspect' && j.finished_at ? j.finished_at : j.due_at) }}</small>
            <small class="clip" :title="recordPlan(j)">{{ recordPlan(j) }}</small>
          </div>
          <Status :job="j" />
        </li>
      </ul>
      <div v-else class="empty"><Icon name="history" :size="30" />還沒有打卡紀錄</div>
      <a v-if="!me.has_discord && !me.has_webhook" href="#settings/notify"><Icon name="notify" />設定 Discord 通知</a>
    </section>
  </div>
  <LeaveDialog v-if="leave" @close="leave = false" />
  <ManualPunch v-if="manual" :action="manual" :locked="!!(busy || running)" :uncertain="attendance.includes('確認')" @close="manual = ''" />
</template>

<style scoped>
.dash-title .long { margin-left: -7px; }
.dash-title .hint { padding: 4px 0 0 6px; font-size: 1rem; }
.overview {
  container-type: inline-size;
  display: grid; gap: var(--gap);
  grid-template-columns: minmax(0, 1.85fr) minmax(312px, 1fr);
  grid-template-areas: "dial month" "agenda recent";
  align-items: start;
}
.overview:has(.alerts) { grid-template-areas: "dial month" "alerts alerts" "agenda recent"; }
.hero {
  grid-area: dial; align-self: stretch; display: grid;
  grid-template-columns: minmax(0, .98fr) minmax(0, 1fr);
  grid-template-rows: 1fr auto auto; column-gap: 6%;
  padding: var(--pad) calc(var(--pad) + 6px) var(--pad) var(--pad);
  align-items: center;
}
.hero .dial { grid-row: 1 / -1; width: 100%; max-width: 315px; justify-self: center; }
.hero .dial::before, .hero .dial::after { mask-image: linear-gradient(90deg, black 60%, transparent); }
.clip { display: block; min-width: 0; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.plan-name { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; white-space: normal; }
.current { position: relative; min-width: 0; }
.automation {
  border-radius: 8px; padding: 4px 9px;
  background: color-mix(in srgb, currentColor 9%, transparent);
}
.current h2 { margin: 12px 0 10px; font-size: clamp(1.75rem, 3vw, 2.375rem); letter-spacing: .02em; }
.current:has(.plan-toggle) h2 { margin-bottom: 0; }
.plan-toggle {
  max-width: calc(100% + 6px); margin: 0 0 4px -6px; padding: 5px 6px; gap: 5px;
  text-align: left; white-space: normal;
}
.plan-toggle:focus-visible { outline-offset: -2px; }
.plan-toggle[aria-expanded="true"] .chevron { transform: rotate(90deg); }
.open-plans { position: relative; margin-top: 14px; }
.open-plans ul { margin-top: 6px; font-size: .875rem; }
.open-plans li { border-left: 2px solid var(--arc); padding-left: 8px; }
.open-plans li + li { margin-top: 6px; }
@media (prefers-reduced-motion: no-preference) {
  .open-plans {
    transition: opacity var(--press);
    @starting-style { opacity: 0; }
  }
}
.inspect { margin: 5px 0 -6px -8px; }
.last { color: var(--muted); font-size: .9375rem; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; }
.last-result { display: flex; flex-wrap: wrap; gap: 4px 7px; align-items: center; }
.last .time { color: var(--ink); }
.last small { flex-basis: 100%; }
.next {
  position: relative;
  min-width: 0;
  padding-block: 16px 6px;
  margin-top: 14px;
  border-top: 1px dashed color-mix(in srgb, var(--muted) 45%, transparent);
  display: flex; align-items: center; justify-content: space-between; gap: 6px; flex-wrap: wrap;
}
.next-main { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; font-size: 1rem; font-weight: 600; }
.next-main .time { font-size: 1.5rem; color: var(--violet); }
.next .hint { margin-top: 4px; }
.next-plan { flex-basis: 100%; font-size: .875rem; color: var(--violet); }
.alerts { grid-area: alerts; }
.month { grid-area: month; gap: 12px; align-self: stretch; align-content: space-between; }
.month > .spread { margin: -8px -9px -8px 0; }
.hours { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 10px; }
.hours b { font-size: 1.5rem; line-height: 1.35; }
.allowance { font-size: .875rem; font-weight: 600; font-variant-numeric: tabular-nums; }
.allowance .spread { margin-top: 8px; gap: 4px 8px; }
.meter {
  position: relative; margin-top: 13px; height: 14px; background: var(--track);
  mask-image: repeating-linear-gradient(90deg, black 0 calc(2.5% - 2px), transparent calc(2.5% - 2px) 2.5%);
}
.meter span { position: absolute; inset: 0; transform-origin: left; }
.reserved { background: var(--arc); }
.paired { background: var(--green); }
.month .rule { margin-top: 7px; }
.punch button { flex: 1; }
.punch button:first-child { background: var(--leaf); color: var(--green); }
.punch button:last-child { background: var(--lavender); color: var(--violet); }
.agenda { grid-area: agenda; }
.agenda > .spread, .recent > .spread { margin-block: -8px 10px; }
.agenda-day { display: grid; grid-template-columns: 130px minmax(0, 1fr); padding: 10px 0; border-top: 1px solid var(--hair); }
.agenda-day:last-child { padding-bottom: 0; }
.agenda-day h3 { display: flex; flex-direction: column; gap: 5px; padding-top: 18px; font-size: .9375rem; }
.agenda-day li, .recent li { display: flex; align-items: center; gap: 16px; min-height: 58px; font-size: .9375rem; }
.agenda-day .time { font-size: 1.125rem; font-weight: 600; }
.slot { padding-block: 9px; }
.slot .actions { gap: 4px 16px; }
.slot small { display: block; margin-top: 2px; font-size: .875rem; }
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
.recent small.clip { margin-top: 3px; }
@media (max-width: 1060px) {
  .hero { column-gap: 3%; grid-template-columns: minmax(0, .85fr) minmax(0, 1fr); }
  .agenda-day { grid-template-columns: 110px minmax(0, 1fr); }
}
@media (min-width: 621px) and (max-width: 1090px) {
  .next-main { font-size: .9375rem; gap: 5px; }
  .next-main .time { font-size: 1.25rem; }
  .shortcut { padding-inline: 4px; }
}
@media (max-width: 960px) {
  .overview, .overview:has(.alerts) { grid-template-columns: minmax(0, 1fr); grid-template-areas: "dial" "alerts" "month" "agenda" "recent"; }
  .overview:not(:has(.alerts)) { grid-template-areas: "dial" "month" "agenda" "recent"; }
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
  .slot .actions { column-gap: 12px; }
  .agenda-day .time { font-size: 1rem; }
}
@media (max-width: 620px) {
  .hero { grid-template-columns: 47% minmax(0, 1fr); column-gap: 5%; padding: var(--pad); }
  .hero .dial { grid-row: auto; width: 108%; }
  .open-plans, .next { grid-column: 1 / -1; }
  .next { padding: 13px 0 0; margin-top: 18px; }
  .shortcut { padding-inline: 6px; }
  .current h2 { font-size: clamp(1.375rem, 6.6vw, 1.75rem); margin: 7px 0 6px; }
  .last, .current .hint, .current .status, .plan-toggle { font-size: .8125rem; }
  .last { display: grid; grid-template-columns: minmax(0, 1fr); }
  .agenda-day li { padding-left: 20px; }
  .current .status { gap: 4px; white-space: normal; }
  .automation { padding-inline: 5px; }
  .month { gap: 9px; }
  .month .rule { margin-top: 3px; padding-top: 7px; gap: 5px; }
  .hours b { font-size: 1.375rem; }
  .next-main .time { font-size: 1.25rem; }
  .next-main { gap: 6px; font-size: .9375rem; }
}
@media (max-width: 370px) {
  .agenda-day li { gap: 9px; font-size: .875rem; flex-wrap: wrap; padding-left: 0; }
  .agenda-day li::before, .agenda-day li:not(:last-child)::after { display: none; }
  .agenda-day .status { font-size: .8125rem; gap: 3px; }
  .slot .actions { column-gap: 9px; }
  .slot small, .next-plan { font-size: .8125rem; }
  .agenda-day li .compact { padding-inline: 9px; }
  .restore-note { flex-basis: 100%; max-width: none; padding-bottom: 8px; }
  .current h2 { font-size: 1.25rem; margin-top: 4px; }
  .plan-toggle { margin-bottom: 0; }
  .last { row-gap: 2px; }
  .next { padding-top: 9px; margin-top: 10px; gap: 4px; }
  .automation { font-size: .8125rem; padding-inline: 3px; }
  .dash-title button { padding-inline: 9px; }
}
@container (max-width: 17rem) {
  .hero { grid-template-columns: minmax(0, 1fr); gap: 12px; }
  .hero .dial { width: 60%; max-width: 180px; }
  .next { margin-top: 0; }
}
</style>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, clock, confirmAction, stamp, store, toast } from '../store'
import { useTask } from '../useTask'
import Modal from '../components/Modal.vue'

defineProps({ section: String })
const data = ref(null)
const note = ref('')
const inviteField = ref(null)
const inviteFeedback = ref('')
const secret = ref(null)
const member = ref(null)
const filter = ref('all')
const search = ref('')
const searchField = ref(null)
const { busy, error, run } = useTask()
const readError = ref('')
const bot = { off: ['未啟用', 'muted'], ready: ['已連線', 'good'], offline: ['連線中斷', 'bad'] }
const healthy = computed(() => store.now - data.value.system.last_tick < 60)
const schedules = {
  scheduled: ['已排班', 'schedule'], unscheduled: ['未排班', 'schedule'],
  paused: ['已暫停', 'pause'], disabled: ['已停用', 'lock'],
}
const notices = {
  setup: ['待設定登入', 'accent', 'portal', '請本人完成首次設定，先測試登入再排班。'],
  unread: ['計畫待確認', 'accent', 'work', '尚無可用的計畫清單，請本人到設定測試登入。'],
  missing_login: ['未設定登入', 'bad', 'portal', '已有排班，請本人先設定並測試 Portal 登入。'],
  login: ['登入失效', 'bad', 'lock', '請本人更新 Portal 登入資料，再測試登入。'],
  rule: ['預設計畫不符', 'bad', 'work', '請本人重新讀取計畫清單，確認預設規則能選出一個計畫。'],
  shift: ['排班計畫不符', 'bad', 'schedule', '請本人檢查排班指定的計畫，重新選擇或改用預設。'],
  notify: ['通知異常', 'warn', 'notify', '請本人檢查 Discord 設定並測試通知。'],
  failed: ['上次打卡失敗', 'bad', 'alert', '請本人查看打卡紀錄，到人事系統核對，必要時補登。'],
  unverified: ['上次打卡無法確認', 'warn', 'question', '可能已送出。請本人先查人事系統，勿重複打卡。'],
  missed: ['上次錯過打卡', 'bad', 'alarm', '排程未及時執行。請檢查排程心跳，並提醒本人核對及補登。'],
}
const flags = ({ status }) => [...status.issues, status.pending].filter(Boolean).map(key => notices[key])
const needsHelp = u => u.status.issues.length > 0
const helpCount = computed(() => data.value.users.filter(needsHelp).length)
const shown = computed(() => {
  const query = search.value.trim().toLowerCase()
  return data.value.users.filter(u => {
    if (!u.username.toLowerCase().includes(query)) return false
    if (filter.value === 'help') return needsHelp(u)
    if (filter.value === 'pending') return u.status.pending
    if (filter.value === 'project') return u.status.issues.some(key => key === 'rule' || key === 'shift')
    if (filter.value === 'punch') return u.status.issues.includes(u.status.last_issue)
    return filter.value === 'all' || u.status.schedule === filter.value
  }).sort((a, b) => Number(needsHelp(b)) - Number(needsHelp(a)))
})
const link = code => `${data.value.system.public_url}/?invite=${code}`
let version = 0
let loading = false
const load = async () => {
  const request = ++version
  loading = true
  try {
    const snapshot = await api('GET', '/admin')
    if (request !== version) return
    data.value = snapshot
    if (member.value) {
      const { id, username, created_at } = member.value
      member.value = snapshot.users.find(u => u.id === id && u.username === username && u.created_at === created_at) || null
    }
    readError.value = ''
  } catch (err) {
    if (request === version) readError.value = err.message
  } finally {
    if (request === version) loading = false
  }
}
let timer
onMounted(() => {
  load()
  timer = setInterval(() => {
    if (!document.hidden && !busy.value && !loading) load()
  }, 15000)
})
onUnmounted(() => clearInterval(timer))
watch(() => member.value?.id, () => (error.value = ''))

function invite() {
  if (!store.toast?.bad) store.toast = null
  inviteFeedback.value = ''
  run(async () => {
    await api('POST', '/admin/invites', { note: note.value })
    note.value = ''
    await load()
    inviteFeedback.value = '已建立邀請連結'
    await nextTick()
    if (document.activeElement === document.body) inviteField.value?.focus()
  })
}
async function copy(text) {
  error.value = ''
  inviteFeedback.value = ''
  try {
    await navigator.clipboard.writeText(text)
    inviteFeedback.value = '已複製邀請連結'
  } catch {
    error.value = '瀏覽器未開放複製，請手動選取連結。'
  }
}
async function revoke(i) {
  if (!await confirmAction('撤銷邀請？', `「${i.note || '未命名'}」的連結會立即失效。`, '撤銷邀請', true)) return
  run(async () => {
    inviteFeedback.value = ''
    await api('DELETE', `/admin/invites/${i.code}`)
    await load()
    inviteFeedback.value = '已撤銷邀請'
    await nextTick()
    if (document.activeElement === document.body) inviteField.value?.focus()
  })
}
async function manage(action) {
  const { id, username, created_at, disabled } = member.value
  const expected = { username, created_at, disabled }
  const [verb, text] = {
    reset: ['重設面板密碼', '所有裝置都會登出。臨時密碼只顯示一次，24 小時內有效。'],
    toggle: disabled ? ['啟用帳號', '恢復登入權限，並依現有設定重新排程。'] : ['停用帳號', '所有裝置都會登出，後續排程停止。執行中的動作可能繼續，請本人確認是否需要簽退。'],
    delete: ['刪除帳號', '登入資料、排班、紀錄和截圖都會刪除，無法復原。'],
  }[action]
  if (!await confirmAction(`${verb}：${username}？`, text, verb, true)) return
  if (member.value?.id !== id || member.value.disabled !== disabled) {
    if (member.value) error.value = '成員狀態已變動，請重新確認。'
    else toast('成員已不在名單中。', true)
    return
  }
  run(async () => {
    const base = `/admin/users/${id}`
    if (action === 'reset') {
      const { password } = await api('POST', `${base}/reset-password`, { expected })
      secret.value = { username, password }
    } else if (action === 'toggle') await api('PUT', `${base}/disabled`, { disabled: !disabled, expected })
    else await api('DELETE', base, { expected })
    member.value = null
    await load()
    if (action !== 'reset') {
      toast(`${username}：已${verb}`)
      await nextTick()
      if (document.activeElement === document.body) searchField.value?.focus()
    }
  })
}
</script>

<template>
  <div class="page-title">
    <h1>管理</h1>
    <div class="actions">
      <button v-if="data" class="bare invite-jump" @click="inviteField.focus()"><Icon name="plus" />邀請</button>
      <button class="bare" @click="load"><Icon name="refresh" />重新整理</button>
    </div>
  </div>
  <p v-if="readError" class="error" role="alert">{{ readError }} 資料可能已過期。</p>
  <p v-else-if="!data" class="loading" role="status"><Icon name="refresh" class="spin" />讀取成員中…</p>
  <template v-if="data">
    <section class="surface instrument health" aria-label="系統狀態">
      <div><h2>排程心跳</h2>
        <span class="status" :class="healthy ? 'good' : 'bad'"><Icon :name="healthy ? 'check' : 'alert'" />
          {{ healthy ? `${clock(data.system.last_tick)} 正常` : '未回應' }}
        </span>
      </div>
      <div><h2>Discord 機器人</h2><b :class="bot[data.system.bot][1]">{{ bot[data.system.bot][0] }}</b></div>
      <div><h2>校內連線方式</h2><b>{{ data.system.proxy ? '代理伺服器' : '直接連線' }}</b></div>
    </section>
    <div class="cols admin">
      <section class="surface pad members">
        <div class="spread">
          <h2>成員 <small><template v-if="filter !== 'all' || search.trim()">{{ shown.length }} / </template>{{ data.users.length }} 人</small></h2>
          <button class="pick compact" :aria-pressed="filter === 'help'" @click="filter = filter === 'help' ? 'all' : 'help'">
            <Icon :name="helpCount ? 'alert' : 'check'" :class="helpCount ? 'warn' : 'good'" :size="16" />需協助 {{ helpCount }}
          </button>
        </div>
        <div class="member-filters">
          <input ref="searchField" v-model="search" type="search" placeholder="搜尋帳號" aria-label="搜尋成員帳號" />
          <span class="select-field">
            <select v-model="filter" aria-label="篩選成員狀態">
              <option value="all">全部狀態</option>
              <option value="help">需協助</option>
              <option value="project">計畫異常</option>
              <option value="punch">打卡異常</option>
              <option value="pending">待設定</option>
              <option v-for="([label], key) in schedules" :key="key" :value="key">{{ label }}</option>
            </select>
          </span>
        </div>
        <p class="hint">需協助包含設定異常，或近 7 天最後一次打卡異常。計畫依上次讀取的清單判斷。</p>
        <p class="sr-only" role="status">顯示 {{ shown.length }} 位成員</p>
        <div v-if="!shown.length" class="empty">
          {{ filter === 'help' && !search ? '目前沒有需要協助的成員。' : '沒有符合條件的成員。' }}
          <button @click="filter = 'all'; search = ''; searchField.focus()">顯示全部成員</button>
        </div>
        <ul v-else>
          <li v-for="u in shown" :key="u.id">
            <div class="member-id">
              <b>{{ u.username }}</b> <small v-if="u.is_admin">管理員</small>
              <small class="member-schedule" :class="{ good: u.status.schedule === 'scheduled' && !needsHelp(u) && !u.status.pending }">
                <Icon :name="schedules[u.status.schedule][1]" :size="15" />{{ schedules[u.status.schedule][0] }}
              </small>
            </div>
            <div class="member-status">
              <span v-for="[label, tone, icon] in flags(u)" :key="label" class="status" :class="tone">
                <Icon :name="icon" :size="16" />{{ label }}
              </span>
              <small v-if="u.status.last_issue && !u.status.issues.includes(u.status.last_issue)">
                {{ notices[u.status.last_issue][0] }}（歷史）
              </small>
              <small v-else-if="!u.disabled && !needsHelp(u) && !u.status.pending">
                {{ u.last_success ? '曾成功打卡' : '尚無成功紀錄' }}
              </small>
            </div>
            <button v-if="u.id !== store.me.id" class="bare square" :aria-label="`管理 ${u.username}`" aria-haspopup="dialog" @click="member = u"><Icon name="more" /></button>
            <small v-else class="self">自己</small>
          </li>
        </ul>
      </section>
      <section class="surface pad stack invitations">
        <h2>邀請成員</h2>
        <form class="stack tight" @submit.prevent="invite">
          <label>邀請備註（選填）<input ref="inviteField" v-model.trim="note" :readonly="busy" maxlength="50" placeholder="給誰的邀請？" @input="inviteFeedback = ''" /></label>
          <small>每個連結限用一次，7 天後失效。</small>
          <button class="primary" :disabled="busy"><Icon name="plus" />建立邀請連結</button>
        </form>
        <p v-if="error && !member" class="error" role="alert">{{ error }}</p>
        <p v-else-if="inviteFeedback" class="good" role="status">{{ inviteFeedback }}</p>
        <ul v-if="data.invites.length">
          <li v-for="i in [...data.invites].reverse()" :key="i.code" class="stack tight rule">
            <b>{{ i.note || '未命名' }}</b>
            <small>{{ stamp(i.expires_at) }} 到期</small>
            <p class="hint url">{{ link(i.code) }}</p>
            <div class="spread">
              <button class="compact" @click="copy(link(i.code))"><Icon name="copy" :size="16" />複製連結</button>
              <button class="bare bad" :disabled="busy" @click="revoke(i)">撤銷</button>
            </div>
          </li>
        </ul>
        <p v-else class="hint">沒有待使用的邀請。</p>
      </section>
    </div>
  </template>
  <Modal v-if="member" :title="`管理 ${member.username}`" :busy="busy" @close="member = null">
    <ul v-if="flags(member).length" class="stack tight">
      <li v-for="[label, tone, icon, tip] in flags(member)" :key="label">
        <b class="status" :class="tone"><Icon :name="icon" :size="16" />{{ label }}</b>
        <p class="hint">{{ tip }}</p>
      </li>
    </ul>
    <button :disabled="busy" @click="manage('reset')">重設面板密碼</button>
    <button :disabled="busy" @click="manage('toggle')">{{ member.disabled ? '啟用' : '停用' }}帳號</button>
    <button class="bad" :disabled="busy || member.status.running" :aria-describedby="member.status.running ? 'delete-hint' : undefined" @click="manage('delete')">刪除帳號</button>
    <p v-if="member.status.running" id="delete-hint" class="hint">有任務執行中，結束後才能刪除帳號。</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </Modal>
  <Modal v-if="secret" :title="`${secret.username} 的臨時密碼`" @close="secret = null">
    <p>只顯示這一次，請私下交給本人。須在 24 小時內以臨時密碼設定新密碼，才能進入面板。</p>
    <input aria-label="臨時密碼" readonly :value="secret.password" class="time" @focus="$event.target.select()" />
    <button @click="secret = null">完成</button>
  </Modal>
</template>

<style>
.health { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); padding: var(--pad); container-type: inline-size; }
.health div + div { padding-left: 12%; border-left: 1px solid var(--hair); }
.health h2 { font-size: .875rem; font-weight: 500; color: var(--muted); margin-bottom: 6px; }
.health .status { font-size: 1rem; }
@container (max-width: 540px) or (max-width: 21rem) {
  .health div { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 2px 10px; justify-content: space-between; align-items: center; }
  .health div + div { padding: 12px 0 0; border: 0; }
  .health h2 { margin-bottom: 0; }
}
.invite-jump { display: none; }
.members .spread { margin-bottom: 12px; }
.member-filters { display: flex; flex-wrap: wrap; gap: 10px; }
.member-filters input { flex: 3 1 8rem; }
.member-filters .select-field { flex: 1 1 7.5rem; }
/* 保留原生選取與鍵盤操作；支援樣式化選單時，長清單在視窗內捲動。 */
@media (forced-colors: none) {
  @supports (appearance: base-select) {
    .member-filters .select-field select, .member-filters select::picker(select) { appearance: base-select; }
    .member-filters select::picker-icon { display: none; }
    .member-filters select::picker(select) {
      margin-block: 6px;
      padding: 4px;
      max-height: min(26rem, 50dvh - 1rem);
      overflow-y: auto;
      overscroll-behavior: contain;
      scroll-padding-block: 4px;
      scrollbar-width: thin;
      background: var(--surface);
      color: var(--ink);
      border: 1px solid var(--control);
      border-radius: 12px;
      box-shadow: var(--shadow);
    }
    .member-filters option { min-height: 44px; padding: 8px; border-radius: 8px; }
    .member-filters option:checked { color: var(--violet); background: var(--lavender); }
    .member-filters option:not(:checked):hover { background: var(--raised); }
    .member-filters option:focus-visible { outline: 1px solid var(--violet); outline-offset: -1px; }
  }
}
.members > .hint { margin-block: 12px 16px; text-wrap: pretty; }
.members li { display: grid; align-items: center; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr) minmax(44px, max-content); gap: 12px; padding-block: 14px; border-top: 1px solid var(--hair); }
.member-schedule { display: flex; align-items: center; gap: 6px; margin-top: 4px; }
.member-status { display: flex; flex-wrap: wrap; gap: 6px 12px; }
.member-status .status { white-space: normal; }
.self { text-align: center; }
.invitations li + li { margin-top: 16px; }
.url { user-select: all; }
@media (max-width: 960px) {
  .invite-jump { display: inline-flex; }
}
@media (max-width: 620px) {
  .members li { grid-template-columns: minmax(0, 1fr) minmax(44px, max-content); gap: 6px; }
  .members li > :last-child { grid-area: 1 / 2; align-self: start; }
  .members .self { line-height: 44px; }
  .member-id { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 8px; }
  .member-schedule { margin-top: 0; }
  .member-status { grid-column: 1 / -1; }
  .member-status:empty { display: none; }
}
</style>

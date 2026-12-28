<script setup>
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, clock, confirmAction, stamp, store, toast } from '../store'
import { useTask } from '../useTask'
import Modal from '../components/Modal.vue'

defineProps({ section: String })
const data = ref(null)
const note = ref('')
const secret = ref(null)
const member = ref(null)
const problems = ref(false)
const { busy, error, run } = useTask()
const readError = ref('')
const bot = { off: ['未啟用', 'muted'], ready: ['已連線', 'good'], offline: ['連線中斷', 'bad'] }
const healthy = computed(() => store.now - data.value.system.last_tick < 60)
const issues = u => !u.disabled && (u.cred_broken || u.notify_broken || !u.cred_mode)
const needsHelp = computed(() => data.value.users.filter(issues))
const shown = computed(() => problems.value ? needsHelp.value : data.value.users)
const link = code => `${data.value.system.public_url}/?invite=${code}`
const load = async () => {
  try {
    data.value = await api('GET', '/admin')
    readError.value = ''
  } catch (err) {
    readError.value = err.message
  }
}
let timer
onMounted(() => {
  load()
  timer = setInterval(() => {
    if (!document.hidden && !busy.value) load()
  }, 15000)
})
onUnmounted(() => clearInterval(timer))
watch(member, () => (error.value = ''))

function invite() {
  run(async () => {
    await api('POST', '/admin/invites', { note: note.value })
    note.value = ''
    await load()
    toast('已建立邀請連結')
  })
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    toast('已複製邀請連結')
  } catch {
    error.value = '瀏覽器未開放複製，請手動選取連結。'
  }
}
async function revoke(i) {
  if (!await confirmAction('撤銷邀請？', `「${i.note || '未命名'}」的連結會立即失效。`, '撤銷邀請', true)) return
  run(async () => {
    await api('DELETE', `/admin/invites/${i.code}`)
    await load()
    toast('已撤銷邀請')
  })
}
async function manage(action) {
  const { id, username, disabled } = member.value
  const [verb, text] = {
    reset: ['重設面板密碼', '所有裝置都會登出。新產生的臨時密碼只顯示一次。'],
    toggle: disabled ? ['啟用帳號', '恢復登入權限，並依現有設定重新排程。'] : ['停用帳號', '停用後不能登入，也不會自動簽退。'],
    delete: ['刪除帳號', '登入資料、排班、紀錄和截圖都會刪除，無法復原。'],
  }[action]
  if (!await confirmAction(`${verb}：${username}？`, text, verb, true)) return
  run(async () => {
    const base = `/admin/users/${id}`
    if (action === 'reset') {
      const { password } = await api('POST', `${base}/reset-password`)
      secret.value = { username, password }
    } else if (action === 'toggle') await api('PUT', `${base}/disabled`, { disabled: !disabled })
    else await api('DELETE', base)
    member.value = null
    await load()
  })
}
</script>

<template>
  <div class="page-title">
    <h1>管理</h1>
    <button class="bare" @click="load"><Icon name="refresh" />重新整理</button>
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
          <h2>成員 <small>{{ data.users.length }} 人</small></h2>
          <button class="pick compact" :aria-pressed="problems" @click="problems = !problems">需協助 {{ needsHelp.length }}</button>
        </div>
        <div v-if="!shown.length" class="empty">目前沒有需要協助的成員。</div>
        <ul>
          <li v-for="u in shown" :key="u.id">
            <div class="member-id">
              <b>{{ u.username }}</b> <small v-if="u.is_admin">管理員</small>
              <small class="last-ok">{{ u.last_success ? `上次確認 ${stamp(u.last_success)}` : '尚無成功紀錄' }}</small>
            </div>
            <div class="member-status">
              <span v-if="u.disabled" class="muted">已停用</span>
              <template v-else>
                <span v-if="u.cred_broken" class="bad">登入失效</span>
                <span v-else-if="!u.cred_mode" class="warn">未設登入</span>
                <span v-if="u.notify_broken" class="warn">通知異常</span>
                <span v-if="!u.enabled" class="muted">已暫停</span>
                <span v-else-if="!issues(u)" class="good">已開啟</span>
              </template>
            </div>
            <button v-if="u.id !== store.me.id" class="bare square" :aria-label="`管理 ${u.username}`" @click="member = u"><Icon name="more" /></button>
            <small v-else class="self">自己</small>
          </li>
        </ul>
      </section>
      <section class="surface pad stack invitations">
        <h2>邀請成員</h2>
        <form class="stack tight" @submit.prevent="invite">
          <label>邀請備註（選填）<input v-model.trim="note" maxlength="50" placeholder="給誰的邀請？" /></label>
          <small>每個連結限用一次，7 天後失效。</small>
          <button class="primary" :disabled="busy"><Icon name="plus" />建立邀請連結</button>
        </form>
        <p v-if="error && !member" class="error" role="alert">{{ error }}</p>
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
    <button :disabled="busy" @click="manage('reset')">重設面板密碼</button>
    <button :disabled="busy" @click="manage('toggle')">{{ member.disabled ? '啟用' : '停用' }}帳號</button>
    <button class="bad" :disabled="busy" @click="manage('delete')">刪除帳號</button>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </Modal>
  <Modal v-if="secret" :title="`${secret.username} 的臨時密碼`" @close="secret = null">
    <p>只顯示這一次，請交給本人並提醒登入後更換。</p>
    <code>{{ secret.password }}</code>
    <button @click="secret = null">完成</button>
  </Modal>
</template>

<style>
.health { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); padding: var(--pad); }
.health div + div { padding-left: 12%; border-left: 1px solid var(--hair); }
.health h2 { font-size: .875rem; font-weight: 500; color: var(--muted); margin-bottom: 6px; }
.health .status { font-size: 1rem; }
.members .spread { margin-bottom: 12px; }
.members li { display: grid; align-items: center; grid-template-columns: 1fr auto 44px; gap: 12px; padding-block: 14px; border-top: 1px solid var(--hair); }
.member-id { min-width: 0; }
.last-ok { display: block; margin-top: 3px; }
.member-status { display: flex; gap: 8px; font-size: .875rem; }
.self { text-align: center; }
.invitations li + li { margin-top: 16px; }
.url { user-select: all; }
@media (max-width: 960px) {
  .admin .invitations { grid-row: 1; }
}
@media (max-width: 620px) {
  .health { grid-template-columns: minmax(0, 1fr); gap: 12px; }
  .health div { display: flex; justify-content: space-between; align-items: center; }
  .health div + div { padding-left: 0; border: 0; }
  .health h2 { margin: 0; }
  .members li { grid-template-columns: minmax(0, 1fr) 44px; gap: 4px; }
  .members li > :last-child { grid-area: 1 / 2 / 3; }
  .member-status { flex-wrap: wrap; }
}
</style>

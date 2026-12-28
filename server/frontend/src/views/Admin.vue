<script setup>
import { onMounted, ref } from 'vue'
import { api, attempt, clock, day, store, toast } from '../store'

const data = ref(null)
const note = ref('')
const secret = ref(null)
const load = () => attempt(async () => (data.value = await api('GET', '/admin')))
onMounted(load)

const inviteLink = (code) => `${data.value.system.public_url}/?invite=${code}`
const invite = () => attempt(async () => {
  await api('POST', '/admin/invites', { note: note.value })
  note.value = ''
  await load()
}, '邀請已建立')
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text)
    toast('已複製')
  } catch {
    toast('瀏覽器不允許複製，請手動選取', true)
  }
}
const revoke = (code) => attempt(() => api('DELETE', `/admin/invites/${code}`), '已撤銷').then(load)
async function reset(user) {
  if (!confirm(`重設 ${user.username} 的面板密碼？`)) return
  await attempt(async () => (secret.value = { name: user.username, ...(await api('POST', `/admin/users/${user.id}/reset-password`)) }))
}
const disable = (user) => attempt(() => api('PUT', `/admin/users/${user.id}/disabled`, { disabled: !user.disabled }), user.disabled ? '已啟用' : '已停用').then(load)
async function remove(user) {
  if (!confirm(`刪除 ${user.username}？登入資料、排班和紀錄都會一起刪除，無法復原。`)) return
  await attempt(() => api('DELETE', `/admin/users/${user.id}`), '已刪除')
  load()
}
const BOT = { off: ['未啟用', 'mute'], ready: ['已連線', 'good'], offline: ['連線中斷', 'bad'] }
</script>

<template>
  <h1>管理</h1>
  <template v-if="data">
    <section class="card facts">
      <div><h3>排程</h3><span class="tag good">{{ clock(data.system.last_tick) }} 檢查過</span></div>
      <div><h3>Discord bot</h3><span class="tag" :class="BOT[data.system.bot][1]">{{ BOT[data.system.bot][0] }}</span></div>
      <div><h3>連到學校</h3><span class="tag mute">{{ data.system.proxy ? '走 WireGuard' : '直接連線' }}</span></div>
    </section>
    <section class="card">
      <h2>成員</h2>
      <p v-if="secret" class="banner good">{{ secret.name }} 的臨時密碼：<code>{{ secret.password }}</code>。只顯示這一次。</p>
      <ul class="rows people">
        <li v-for="u in data.users" :key="u.id">
          <span class="grow"><b>{{ u.username }}</b> <small v-if="u.is_admin">管理員</small><br /><small>上次打卡：{{ u.last_success ? `${day(u.last_success)} ${clock(u.last_success)}` : '還沒有' }}</small></span>
          <span class="tag" :class="u.disabled ? 'mute' : u.cred_broken ? 'bad' : u.cred_mode && u.enabled ? 'good' : 'wait'">{{ u.disabled ? '已停用' : u.cred_broken ? '登入資料失效' : !u.cred_mode ? '還沒設定' : u.enabled ? '運作中' : '自己暫停' }}</span>
          <template v-if="u.id !== store.me.id">
            <button class="small" @click="reset(u)">重設密碼</button>
            <button class="small" @click="disable(u)">{{ u.disabled ? '啟用' : '停用' }}</button>
            <button class="small danger" @click="remove(u)">刪除</button>
          </template>
        </li>
      </ul>
    </section>
    <section class="card">
      <h2>邀請</h2>
      <p class="hint">每個連結只能用一次，7 天後失效。</p>
      <form class="inline" @submit.prevent="invite"><input v-model="note" maxlength="50" placeholder="給誰的（可不填）" aria-label="備註" /><button class="primary">建立邀請連結</button></form>
      <ul class="rows">
        <li v-for="i in data.invites" :key="i.code">
          <span class="grow">{{ i.note || '沒有備註' }}<br /><small class="url">{{ inviteLink(i.code) }}</small></span>
          <button class="small" @click="copy(inviteLink(i.code))">複製</button>
          <button class="small" @click="revoke(i.code)">撤銷</button>
        </li>
      </ul>
    </section>
  </template>
</template>

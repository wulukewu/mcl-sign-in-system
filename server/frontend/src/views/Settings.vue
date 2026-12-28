<script setup>
import { onMounted, reactive, ref } from 'vue'
import { api, attempt, loadMe, store } from '../store'

const me = store.me
const cred = reactive({ mode: me.cred_mode || 'password', account: '', password: '', otp: '', cookies: '' })
const work = reactive({ project: me.project, content: me.content, monthly_cap: me.monthly_cap, lead_minutes: me.lead_minutes, notify_success: Boolean(me.notify_success) })
const pass = reactive({ current: '', new: '' })
const webhook = ref('')
const code = ref('')
const check = ref(null)
const checking = ref(false)
onMounted(loadMe)

async function saveCred() {
  if (!(await attempt(() => api('PUT', '/credentials', cred), '已加密儲存，接著測試登入'))) return
  Object.assign(cred, { account: '', password: '', otp: '', cookies: '' })
  await loadMe()
  test()
}
async function removeCred() {
  if (!confirm('刪除後就不能自動打卡，確定？')) return
  if (await attempt(() => api('DELETE', '/credentials'), '已刪除')) loadMe()
}
async function test() {
  checking.value = true
  check.value = null
  await attempt(async () => {
    const { id } = await api('POST', '/punch', { action: 'check' })
    do {
      await new Promise((done) => setTimeout(done, 1500))
      check.value = await api('GET', `/jobs/${id}`)
    } while (check.value.status === 'running')
  })
  checking.value = false
  loadMe()
}
const saveWork = () => attempt(() => api('PUT', '/settings', { ...work, monthly_cap: work.monthly_cap || null }), '已儲存').then(loadMe)
async function saveHook() {
  if (await attempt(() => api('PUT', '/webhook', { url: webhook.value }), 'webhook 已儲存')) webhook.value = ''
  loadMe()
}
const removeHook = () => attempt(() => api('DELETE', '/webhook'), '已移除').then(loadMe)
const bind = () => attempt(async () => (code.value = (await api('POST', '/discord/code')).code))
const unbind = () => attempt(() => api('DELETE', '/discord'), '已解除綁定').then(loadMe)
const testNotify = () => attempt(() => api('POST', '/notify/test'), '測試通知已送出').then(loadMe)
async function savePass() {
  if (await attempt(() => api('PUT', '/password', pass), '密碼已更新，其他裝置已登出')) Object.assign(pass, { current: '', new: '' })
}
</script>

<template>
  <h1>設定</h1>
  <div class="grid even">
    <section class="card">
      <div class="title"><h2>Portal 登入</h2><span class="tag" :class="store.me.cred_error ? 'bad' : store.me.cred_mode ? 'good' : 'wait'">{{ store.me.cred_error ? '需要更新' : store.me.cred_mode === 'cookies' ? '使用 cookie' : store.me.cred_mode ? '使用密碼' : '還沒設定' }}</span></div>
      <p v-if="store.me.cred_error" class="banner bad">{{ store.me.cred_error }}</p>
      <form @submit.prevent="saveCred">
        <div class="seg">
          <button type="button" :aria-pressed="cred.mode === 'password'" @click="cred.mode = 'password'">帳號密碼</button>
          <button type="button" :aria-pressed="cred.mode === 'cookies'" @click="cred.mode = 'cookies'">Cookie</button>
        </div>
        <template v-if="cred.mode === 'password'">
          <label>Portal 帳號<input v-model="cred.account" required autocomplete="off" /></label>
          <label>Portal 密碼<input v-model="cred.password" type="password" required autocomplete="off" /></label>
          <label>OTP 金鑰（有開兩步驟驗證才要填）<input v-model="cred.otp" type="password" autocomplete="off" placeholder="otpauth://… 或金鑰本身" /></label>
        </template>
        <label v-else>Portal cookie<textarea v-model="cred.cookies" rows="4" required placeholder="key1=value1; key2=value2" spellcheck="false" />
          <small>在瀏覽器登入 Portal 並勾選「Remember me」，再從開發者工具複製 Cookie。失效時會通知你。</small>
        </label>
        <p class="hint">資料會加密存放，存進去後面板不會再顯示。能管理主機的人技術上仍能解密，請只在你信任的伺服器上填寫。</p>
        <div class="actions">
          <button class="primary">{{ store.me.cred_mode ? '更新並測試' : '儲存並測試' }}</button>
          <button v-if="store.me.cred_mode" type="button" :disabled="checking" @click="test">測試登入</button>
          <button v-if="store.me.cred_mode" type="button" class="danger" @click="removeCred">刪除</button>
        </div>
      </form>
      <p v-if="checking" class="banner">正在登入 Portal 和人事系統，不會打卡…</p>
      <p v-else-if="check" class="banner" :class="check.status === 'success' ? 'good' : 'bad'">{{ check.message }}<template v-if="check.screenshot"> <a :href="`/api/jobs/${check.id}/screenshot`" target="_blank" rel="noopener">看截圖</a></template></p>
    </section>

    <form class="card" @submit.prevent="saveWork">
      <h2>打卡內容</h2>
      <label>計畫名稱<input v-model="work.project" required maxlength="100" /><small>寫一部分就可以，但只能對到一個計畫。</small></label>
      <label>工作內容<input v-model="work.content" required maxlength="200" /></label>
      <label>每月時數上限（可不填）<input v-model.number="work.monthly_cap" type="number" min="1" max="300" placeholder="例如 50" /><small>下一班會超過時就不簽到，並通知你。</small></label>
      <label>提前幾分鐘通知<input v-model.number="work.lead_minutes" type="number" min="0" max="120" required /><small>填 0 就不提前通知。</small></label>
      <label class="check"><input v-model="work.notify_success" type="checkbox" />打卡成功也通知我</label>
      <button class="primary">儲存</button>
    </form>

    <section class="card">
      <h2>Discord 通知</h2>
      <h3>私訊</h3>
      <template v-if="store.me.has_discord">
        <p>已綁定 <b>{{ store.me.discord_name }}</b></p>
        <button @click="unbind">解除綁定</button>
      </template>
      <p v-else-if="!store.me.bot_enabled" class="hint">管理員還沒有啟用 Discord bot。</p>
      <template v-else>
        <p class="hint">由 bot 私訊你，通知上會有「這次跳過」按鈕。</p>
        <p v-if="code">10 分鐘內在 Discord 輸入 <code>/bind {{ code }}</code></p>
        <button @click="bind">{{ code ? '重新產生綁定碼' : '產生綁定碼' }}</button>
      </template>
      <h3>頻道 webhook</h3>
      <div v-if="store.me.has_webhook" class="actions"><span class="tag good">已設定</span><button @click="removeHook">移除</button></div>
      <form v-else @submit.prevent="saveHook">
        <label>Webhook 網址<input v-model="webhook" type="password" required autocomplete="off" placeholder="https://discord.com/api/webhooks/…" /></label>
        <button>儲存 webhook</button>
      </form>
      <p v-if="store.me.has_webhook || store.me.has_discord"><button class="violet" @click="testNotify">送出測試通知</button></p>
    </section>

    <form class="card" @submit.prevent="savePass">
      <h2>面板密碼</h2>
      <label>目前的密碼<input v-model="pass.current" type="password" required autocomplete="current-password" /></label>
      <label>新密碼<input v-model="pass.new" type="password" required minlength="10" autocomplete="new-password" /><small>至少 10 個字</small></label>
      <button>更新密碼</button>
    </form>
  </div>
</template>

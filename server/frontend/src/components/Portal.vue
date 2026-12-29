<script setup>
import { computed, reactive, ref } from 'vue'
import { api, change, confirmAction, store } from '../store'
import { checkProjects, latestCheck, loginFailed } from '../projects'
import { useTask } from '../useTask'
import WorkForm from './WorkForm.vue'

defineProps({ setup: Boolean })
const me = computed(() => store.me)
const cred = reactive({ mode: me.value.cred_mode || 'password', account: '', password: '', otp: '', cookies: '' })
const { busy, error, run } = useTask()
const saved = ref(false)
const editing = ref(false)
const configure = ref(false)
const locked = computed(() => busy.value || !!store.running)

function clear() {
  error.value = ''
  Object.assign(cred, { account: '', password: '', otp: '', cookies: '' })
}
function toggleEdit() {
  clear()
  cred.mode = me.value.cred_mode
  editing.value = !editing.value
}
function test() {
  if (locked.value) return
  run(async () => {
    saved.value = false
    const user = me.value.id
    const { mode, account, password, otp, cookies } = cred
    await api('PUT', '/credentials', mode === 'password' ? { mode, account, password, otp } : { mode, cookies })
    if (store.me?.id !== user) return
    saved.value = true
    editing.value = false
    clear()
    await checkProjects()
  })
}
async function remove() {
  if (!await confirmAction('移除 Portal 登入資料？', '移除後無法自動簽退。今天若有未簽退的紀錄，請自行到人事系統簽退，明天才能重新設定登入資料。', '確認移除', true)) return
  run(async () => {
    saved.value = false
    await change('DELETE', '/credentials', {}, '已移除登入資料')
    clear()
    editing.value = false
    store.test = null
  })
}
</script>

<template>
  <section class="stack">
    <div class="spread">
      <div class="actions">
        <h2>Portal 登入</h2>
        <span class="status" :class="me.cred_error ? 'bad' : 'muted'">
          <Icon :name="me.cred_error ? 'alert' : 'lock'" :size="15" />
          {{ me.cred_error ? '需要更新' : me.cred_mode === 'cookies' ? '已存 Cookie' : me.cred_mode ? '已存密碼' : '尚未設定' }}
        </span>
      </div>
      <button v-if="me.cred_mode" class="compact" :class="{ primary: me.cred_error && !editing }" :disabled="locked" :aria-expanded="editing"
        aria-controls="portal-editor" @click="toggleEdit">{{ editing ? '取消更新' : '更新資料' }}</button>
    </div>
    <p v-if="me.cred_error && !locked && !loginFailed(latestCheck(me))" class="notice bad">{{ me.cred_error }}</p>
    <div v-show="!me.cred_mode || editing" id="portal-editor" class="stack">
      <p v-if="me.open_projects?.length" class="notice warn">今天還有未簽退的計畫。簽退前只能更新原帳號的密碼或 OTP，不能更換帳號或 Cookie。</p>
      <div class="seg" role="group" aria-label="Portal 登入方式">
        <button :aria-pressed="cred.mode === 'password'" :disabled="busy" @click="cred.mode !== 'password' && clear(); cred.mode = 'password'">帳號密碼</button>
        <button :aria-pressed="cred.mode === 'cookies'" :disabled="busy" @click="cred.mode !== 'cookies' && clear(); cred.mode = 'cookies'">Cookie</button>
      </div>
      <form class="stack" :aria-busy="busy" @submit.prevent="test">
        <template v-if="cred.mode === 'password'">
          <label>Portal 帳號<input v-model.trim="cred.account" :disabled="busy" required maxlength="100" autocomplete="off" autocapitalize="none" spellcheck="false" /></label>
          <label>Portal 密碼<input v-model="cred.password" :disabled="busy" required maxlength="200" type="password" autocomplete="off" /></label>
          <label>OTP 金鑰（兩步驟驗證）
            <input v-model.trim="cred.otp" :disabled="busy" maxlength="500" type="password" autocomplete="off" placeholder="未啟用可留空" aria-describedby="otp-help" />
            <small id="otp-help">填金鑰或設定網址，非六位數驗證碼。</small>
          </label>
        </template>
        <label v-else>Portal Cookie
          <input v-model.trim="cred.cookies" type="password" :disabled="busy" required maxlength="16000" autocomplete="off" placeholder="貼上 Cookie" aria-describedby="cookie-help" />
          <small id="cookie-help">登入 Portal 時勾選「記住我」，再從瀏覽器開發者工具複製 Cookie，格式如 key1=value1; key2=value2。</small>
        </label>
        <p class="hint">資料加密保存，面板不再顯示。主機管理者仍可解密。</p>
        <p v-if="busy" class="loading accent" role="status"><Icon name="refresh" class="spin" />{{ saved ? '正在測試登入、讀取清單，不會打卡…' : '正在儲存…' }}</p>
        <p v-else class="hint">測試只會登入、讀取計畫清單，不會打卡。</p>
        <div class="actions">
          <button class="primary" :disabled="locked">{{ me.cred_mode ? '更新並測試' : '儲存並測試' }}</button>
          <button v-if="me.cred_mode && !setup" type="button" class="bare bad" :disabled="locked" @click="remove">移除登入資料</button>
        </div>
      </form>
    </div>
    <p v-if="error" class="error" role="alert">{{ saved ? '登入資料已儲存。' : '' }}{{ error }}</p>
    <button v-if="setup && !me.cred_mode" class="bare accent" :aria-expanded="configure"
      aria-controls="setup-work" @click="configure = !configure">
      <Icon name="chevron" :size="16" />{{ configure ? '收起打卡設定' : '先設定關鍵字或工作內容' }}
    </button>
    <WorkForm v-if="setup || me.cred_mode" v-show="me.cred_mode || configure" id="setup-work"
      class="rule" :setup="setup" portal :locked="busy" />
    <a v-if="!setup" href="#settings/work">打卡設定：計畫、工作內容與上限<Icon name="right" /></a>
  </section>
</template>

<style scoped>
button[aria-controls="setup-work"] { white-space: normal; text-wrap: balance; }
</style>

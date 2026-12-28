<script setup>
import { computed, nextTick, reactive, ref } from 'vue'
import { api, change, confirmAction, punch, refresh, store } from '../store'
import { useTask } from '../useTask'
import Status from './Status.vue'
import JobNote from './JobNote.vue'
import WorkForm from './WorkForm.vue'

defineProps({ setup: Boolean })
const me = computed(() => store.me)
const cred = reactive({ mode: me.value.cred_mode || 'password', account: '', password: '', otp: '', cookies: '' })
const { busy, error, run } = useTask()
const saved = ref(false)
const feedback = ref(null)
const checking = computed(() => store.running === 'check')
const valid = computed(() => store.test?.status === 'success' && me.value.cred_mode && !me.value.cred_error)

function clear() {
  Object.assign(cred, { account: '', password: '', otp: '', cookies: '' })
}
function test(save) {
  run(async () => {
    saved.value = false
    store.test = null
    if (save) {
      const { mode, account, password, otp, cookies } = cred
      await api('PUT', '/credentials', mode === 'password' ? { mode, account, password, otp } : { mode, cookies })
      saved.value = true
      clear()
    }
    try {
      const job = await punch('check')
      if (job) {
        store.test = job
        await nextTick()
        feedback.value?.focus()
      }
    } catch (err) {
      if (store.me) await refresh()
      throw err
    }
  })
}
async function remove() {
  if (!await confirmAction('移除 Portal 登入資料？', '移除後無法打卡，包含已排定的簽退。', '確認移除', true)) return
  run(async () => {
    await change('DELETE', '/credentials', {}, '已移除登入資料')
    clear()
    store.test = null
  })
}
</script>

<template>
  <section class="stack">
    <div class="spread">
      <h2>Portal 登入</h2>
      <span class="status" :class="me.cred_error ? 'bad' : 'muted'">
        <Icon :name="me.cred_error ? 'alert' : 'lock'" :size="15" />
        {{ me.cred_error ? '需要更新' : me.cred_mode === 'cookies' ? '已存 Cookie' : me.cred_mode ? '已存密碼' : '尚未設定' }}
      </span>
    </div>
    <div v-if="!checking && store.test" ref="feedback" tabindex="-1" class="notice" :class="valid ? 'good' : 'bad'" role="status">
      <div class="grow">
        <div class="actions"><b>測試登入</b><Status :job="store.test" /></div>
        <JobNote :job="store.test" detail testing />
      </div>
    </div>
    <p v-else-if="me.cred_error && !busy" class="notice bad">{{ me.cred_error }}</p>
    <a v-if="setup && valid" class="button primary" href="#setup/schedule">前往排班<Icon name="right" /></a>
    <template v-if="!setup || !valid">
      <details v-if="setup">
        <summary><Icon class="chevron" name="chevron" :size="16" />{{ me.project }} · {{ me.content }}</summary>
        <WorkForm />
      </details>
      <div class="seg" role="group" aria-label="Portal 登入方式">
        <button :aria-pressed="cred.mode === 'password'" :disabled="busy" @click="cred.mode !== 'password' && clear(); cred.mode = 'password'">帳號密碼</button>
        <button :aria-pressed="cred.mode === 'cookies'" :disabled="busy" @click="cred.mode !== 'cookies' && clear(); cred.mode = 'cookies'">Cookie</button>
      </div>
      <form class="stack" :aria-busy="busy" @submit.prevent="test(true)">
        <template v-if="cred.mode === 'password'">
          <label>Portal 帳號<input v-model.trim="cred.account" :disabled="busy" required maxlength="100" autocomplete="off" autocapitalize="none" spellcheck="false" /></label>
          <label>Portal 密碼<input v-model="cred.password" :disabled="busy" required maxlength="200" type="password" autocomplete="off" /></label>
          <label>OTP 金鑰（兩步驟驗證）
            <input v-model.trim="cred.otp" :disabled="busy" maxlength="500" type="password" autocomplete="off" placeholder="未啟用可留空" aria-describedby="otp-help" />
            <small id="otp-help">填金鑰或設定網址，非六位數驗證碼。</small>
          </label>
        </template>
        <label v-else>Portal Cookie
          <input v-model.trim="cred.cookies" type="password" :disabled="busy" required maxlength="16000" autocomplete="off" placeholder="key1=value1; key2=value2" aria-describedby="cookie-help" />
          <small id="cookie-help">登入 Portal 時勾選「記住我」，再從瀏覽器開發者工具複製 Cookie。</small>
        </label>
        <p class="hint">資料加密保存，面板不再顯示。主機管理者仍可解密。</p>
        <p v-if="busy || checking" class="status accent" role="status"><Icon name="refresh" class="spin" />{{ checking ? '正在測試登入，不會打卡…' : '處理中…' }}</p>
        <p v-else class="hint">測試登入不會打卡。</p>
        <p v-if="error" class="error" role="alert">{{ saved ? '登入資料已儲存。' : '' }}{{ error }}</p>
        <div class="actions">
          <button class="primary" :disabled="busy || !!store.running">{{ me.cred_mode ? '更新並測試' : '儲存並測試' }}</button>
          <button v-if="me.cred_mode" type="button" :disabled="busy || !!store.running" @click="test(false)">測試登入</button>
          <button v-if="me.cred_mode && !setup" type="button" class="bare bad" :disabled="busy || !!store.running" @click="remove">移除</button>
        </div>
      </form>
    </template>
  </section>
</template>

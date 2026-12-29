<script setup>
import { nextTick, reactive, ref } from 'vue'
import { api, refresh, store } from '../store'
import { useTask } from '../useTask'
import Campus from '../components/Campus.vue'
import Dial from '../components/Dial.vue'

const emit = defineEmits(['enter'])
const invite = new URLSearchParams(location.search).get('invite') || ''
const joining = ref(Boolean(invite))
const resetting = ref(false)
const replacement = ref('')
const newPassword = ref(null)
const inviteField = ref(null)
const usernameField = ref(null)
const form = reactive({ invite, username: '', password: '' })
const { busy, error, run } = useTask()

function submit() {
  run(async () => {
    const { username, password } = form
    const result = await api('POST', joining.value ? '/register' : '/login',
      joining.value ? form : { username, password, new: resetting.value ? replacement.value : undefined })
    if (result.change_required) {
      resetting.value = true
      await nextTick()
      newPassword.value?.focus()
      return
    }
    form.password = ''
    replacement.value = ''
    history.replaceState(null, '', joining.value ? '/#setup' : '/#home')
    emit('enter')
    store.ready = false
    await refresh()
  })
}
async function switchMode() {
  if (!resetting.value) joining.value = !joining.value
  resetting.value = false
  replacement.value = ''
  error.value = ''
  form.password = ''
  await nextTick()
  const target = joining.value ? inviteField : usernameField
  target.value?.focus()
}
</script>

<template>
  <div class="auth surface">
    <div class="poster instrument">
      <Campus />
      <Dial local />
    </div>
    <form class="stack" :aria-busy="busy" @submit.prevent="submit">
      <h1>{{ resetting ? '設定新面板密碼' : joining ? '建立面板帳號' : '登入工讀打卡' }}</h1>
      <p v-if="resetting" class="hint">請為 {{ form.username }} 設定自己的密碼，完成後臨時密碼立即失效。</p>
      <p v-else-if="joining" class="hint">這是中央大學工讀生的自架面板。請自訂一組面板帳密，註冊後再連結學校 Portal。</p>
      <p v-else class="hint">請用受邀註冊的面板帳密登入。<br>學校 Portal 帳密在登入後另行設定。</p>
      <p v-if="store.expired" class="warn" role="alert">登入已失效，請重新登入。</p>
      <label v-if="joining">邀請碼<input ref="inviteField" v-model.trim="form.invite" required autocomplete="off" autocapitalize="none" /></label>
      <label v-show="!resetting">面板帳號
        <input ref="usernameField" v-model.trim="form.username" required autocomplete="username" autocapitalize="none" spellcheck="false"
          :maxlength="joining ? 32 : 100" :pattern="joining ? '[A-Za-z0-9_.\\-]{3,32}' : undefined" :aria-describedby="joining ? 'user-hint' : undefined" />
        <small v-if="joining" id="user-hint">3 至 32 字，限英文、數字和 _ . -</small>
      </label>
      <label v-if="!resetting">面板密碼
        <input v-model="form.password" type="password" required :minlength="joining ? 10 : 1" maxlength="200"
          :autocomplete="joining ? 'new-password' : 'current-password'" :aria-describedby="joining ? 'pass-hint' : undefined" />
        <small v-if="joining" id="pass-hint">至少 10 字，請勿使用 Portal 密碼。</small>
      </label>
      <label v-else>新面板密碼
        <input ref="newPassword" v-model="replacement" type="password" required minlength="10" maxlength="200"
          autocomplete="new-password" :aria-invalid="!!error" :aria-describedby="error ? 'reset-hint auth-error' : 'reset-hint'" />
        <small id="reset-hint">至少 10 字，請勿使用 Portal 密碼或臨時密碼。</small>
      </label>
      <p v-if="error" id="auth-error" class="error" role="alert">{{ error }}</p>
      <button class="primary" :disabled="busy">{{ busy ? '連線中…' : resetting ? '更新密碼並登入' : joining ? '建立並登入' : '登入' }}<Icon name="right" /></button>
      <button type="button" class="bare accent" :disabled="busy" @click="switchMode">
        {{ resetting ? '返回登入' : joining ? '已有帳號，前往登入' : '使用邀請碼註冊' }}
      </button>
    </form>
  </div>
</template>

<style>
.auth {
  width: min(100%, 912px); display: grid; grid-template-columns: 1fr 1fr; overflow: hidden;
  mask: radial-gradient(circle at 50% 0, transparent 8px, #000 9px) top / 100% 51% no-repeat,
    radial-gradient(circle at 50% 100%, transparent 8px, #000 9px) bottom / 100% 51% no-repeat;
}
.auth form { padding: clamp(24px, 5vw, 60px); align-self: center; }
.auth h1 { margin-bottom: -6px; }
.auth .primary { margin-top: 6px; min-height: 50px; }
.poster {
  display: grid; place-items: center; border-right: 1px dashed var(--control);
  padding-bottom: 15%;
  background:
    radial-gradient(ellipse at 40% 100%, var(--leaf), transparent 54%),
    radial-gradient(ellipse at 54% 50%, var(--lavender) 30%, transparent 78%),
    linear-gradient(var(--surface), var(--raised));
}
.poster .dial { width: 76%; }
@media (max-width: 700px) {
  .auth {
    --strip: 146px;
    max-width: 460px;
    grid-template-columns: minmax(0, 1fr);
    mask: radial-gradient(circle at 0 var(--strip), transparent 6px, #000 7px) left / 51% 100% no-repeat,
      radial-gradient(circle at 100% var(--strip), transparent 6px, #000 7px) right / 51% 100% no-repeat;
  }
  .auth form { gap: 13px; }
  .poster { height: var(--strip); padding: 0; border: 0; border-bottom: 1px dashed var(--control); }
  .poster .dial { width: calc(var(--strip) - 12px); }
  .auth h1 { margin-bottom: 0; }
}
@media (max-height: 700px) and (max-width: 700px) {
  .auth { --strip: 112px; }
  .auth form { gap: 10px; padding-block: 16px; }
}
</style>

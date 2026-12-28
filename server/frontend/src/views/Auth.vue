<script setup>
import { reactive, ref } from 'vue'
import { api, refresh, store } from '../store'
import { useTask } from '../useTask'
import Dial from '../components/Dial.vue'

const emit = defineEmits(['enter'])
const invite = new URLSearchParams(location.search).get('invite') || ''
const joining = ref(Boolean(invite))
const form = reactive({ invite, username: '', password: '' })
const { busy, error, run } = useTask()

function submit() {
  run(async () => {
    const { username, password } = form
    await api('POST', joining.value ? '/register' : '/login', joining.value ? form : { username, password })
    form.password = ''
    history.replaceState(null, '', joining.value ? '/#setup' : '/#home')
    emit('enter')
    store.ready = false
    await refresh()
  })
}
</script>

<template>
  <div class="auth surface">
    <div class="poster instrument">
      <Dial local />
    </div>
    <form class="stack" :aria-busy="busy" @submit.prevent="submit">
      <h1>{{ joining ? '建立面板帳號' : '登入 MCL 打卡' }}</h1>
      <p v-if="store.expired" class="warn" role="alert">登入已失效，請重新登入。</p>
      <label v-if="joining">邀請碼<input v-model.trim="form.invite" required autocomplete="off" autocapitalize="none" /></label>
      <label>面板帳號
        <input v-model.trim="form.username" required autocomplete="username" autocapitalize="none" spellcheck="false"
          :maxlength="joining ? 32 : 100" :pattern="joining ? '[A-Za-z0-9_.\\-]{3,32}' : undefined" :aria-describedby="joining ? 'user-hint' : undefined" />
        <small v-if="joining" id="user-hint">3 至 32 字，限英文、數字和 _ . -</small>
      </label>
      <label>面板密碼
        <input v-model="form.password" type="password" required :minlength="joining ? 10 : 1" maxlength="200"
          :autocomplete="joining ? 'new-password' : 'current-password'" :aria-describedby="joining ? 'pass-hint' : undefined" />
        <small v-if="joining" id="pass-hint">至少 10 字，請勿使用 Portal 密碼。</small>
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button class="primary" :disabled="busy">{{ busy ? '連線中…' : joining ? '建立並登入' : '登入' }}<Icon name="right" /></button>
      <button type="button" class="bare accent" :disabled="busy" @click="joining = !joining; error = ''; form.password = ''">
        {{ joining ? '已有帳號，前往登入' : '使用邀請碼註冊' }}
      </button>
    </form>
  </div>
</template>

<style>
.auth { width: min(100%, 912px); display: grid; grid-template-columns: 1fr 1fr; overflow: hidden; }
.auth form { padding: clamp(24px, 5vw, 60px); align-self: center; }
.auth h1 { margin-bottom: 12px; }
.auth .primary { margin-top: 6px; min-height: 50px; }
.poster { display: grid; place-items: center; border-right: 1px dashed var(--hair); }
.poster .dial { width: 78%; }
@media (max-width: 700px) {
  .auth { max-width: 460px; grid-template-columns: minmax(0, 1fr); }
  .auth form { gap: 13px; }
  .poster { height: 126px; border: 0; border-bottom: 1px dashed var(--hair); }
  .poster .dial { width: 192px; top: -30px; }
  .auth h1 { margin-bottom: 0; }
}
@media (max-height: 700px) and (max-width: 700px) {
  .poster { height: 68px; }
  .poster .dial { top: -54px; width: 172px; }
}
</style>

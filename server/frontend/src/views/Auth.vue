<script setup>
import { reactive, ref } from 'vue'
import { api, attempt, loadMe } from '../store'

const invite = new URLSearchParams(location.search).get('invite') || ''
const joining = ref(Boolean(invite))
const busy = ref(false)
const form = reactive({ invite, username: '', password: '' })

async function submit() {
  busy.value = true
  const ok = await attempt(() => api('POST', joining.value ? '/register' : '/login', form))
  busy.value = false
  if (!ok) return
  history.replaceState(null, '', '/')
  await loadMe()
}
</script>

<template>
  <main class="auth">
    <form class="card" @submit.prevent="submit">
      <img src="/icon.svg" alt="" width="44" height="44" />
      <h1>{{ joining ? '建立帳號' : 'MCL 打卡' }}</h1>
      <p class="hint">{{ joining ? '這是面板的帳號，請不要用 Portal 的密碼。' : '登入後查看和調整自動打卡。' }}</p>
      <label v-if="joining">邀請碼<input v-model="form.invite" required autocomplete="off" /></label>
      <label>帳號<input v-model="form.username" required autocomplete="username" autocapitalize="none" /></label>
      <label>密碼<input v-model="form.password" type="password" required :autocomplete="joining ? 'new-password' : 'current-password'" />
        <small v-if="joining">至少 10 個字</small>
      </label>
      <button class="primary" :disabled="busy">{{ joining ? '建立並登入' : '登入' }}</button>
      <button type="button" class="link" @click="joining = !joining">{{ joining ? '已經有帳號，去登入' : '我有邀請碼，要註冊' }}</button>
    </form>
  </main>
</template>

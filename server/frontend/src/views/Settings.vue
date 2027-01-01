<script setup>
import { computed, reactive, watch } from 'vue'
import { api, store, toast } from '../store'
import { useTask } from '../useTask'
import Portal from '../components/Portal.vue'
import WorkForm from '../components/WorkForm.vue'
import Notifications from '../components/Notifications.vue'

const props = defineProps({ section: String })
const sections = {
  portal: ['Portal 登入', 'portal'], work: ['打卡計畫', 'work'],
  notify: ['通知', 'notify'], password: ['面板密碼', 'lock'],
}
const selected = computed(() => Object.hasOwn(sections, props.section) ? props.section : 'portal')
const issues = computed(() => ({
  portal: store.me.cred_error, work: store.me.project_error, notify: store.me.notify_error,
}))
const pass = reactive({ current: '', new: '' })
const { busy, error, run } = useTask()
watch(selected, () => {
  Object.assign(pass, { current: '', new: '' })
  error.value = ''
})
function update() {
  run(async () => {
    await api('PUT', '/password', pass)
    Object.assign(pass, { current: '', new: '' })
    toast('密碼已更新，其他裝置已登出')
  })
}
</script>

<template>
  <div class="page-title"><h1>設定</h1><span class="hint">{{ store.me.username }}</span></div>
  <div class="settings">
    <nav aria-label="設定分類" class="sections">
      <a v-for="([name, icon], key) in sections" :key="key" :href="`#settings/${key}`"
        :aria-current="selected === key ? 'page' : undefined">
        <Icon :name="icon" />{{ name }}
        <template v-if="issues[key]"><Icon name="alert" class="warn" /><span class="sr-only">需要處理</span></template>
      </a>
    </nav>
    <div :key="selected" class="surface pad">
      <Portal v-if="selected === 'portal'" />
      <Notifications v-else-if="selected === 'notify'" />
      <section v-else-if="selected === 'work'" class="stack">
        <h2>打卡設定</h2>
        <WorkForm />
      </section>
      <form v-else class="stack" @submit.prevent="update">
        <h2>變更面板密碼</h2>
        <label>目前密碼<input v-model="pass.current" type="password" :disabled="busy" required autocomplete="current-password" maxlength="200" /></label>
        <label>新密碼
          <input v-model="pass.new" type="password" :disabled="busy" required minlength="10" maxlength="200" autocomplete="new-password" aria-describedby="new-password" />
          <small id="new-password">至少 10 字，請勿使用 Portal 密碼。更新後會登出其他裝置。</small>
        </label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <div class="actions"><button :disabled="busy" class="primary">更新密碼</button></div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.settings { display: grid; grid-template-columns: minmax(200px, 26%) minmax(0, 650px); gap: 34px; container-type: inline-size; }
.sections { display: flex; flex-direction: column; gap: 6px; }
.sections a {
  justify-content: start; gap: 14px; border-radius: 12px; padding: 15px 18px;
  color: var(--muted); border-left: 3px solid transparent; text-align: center; text-wrap: balance;
}
.sections a[aria-current] { color: var(--violet); background: var(--lavender); border-color: currentColor; }
.sections .warn { margin-left: auto; }
@media (prefers-reduced-motion: no-preference) {
  .sections a { transition: background-color var(--press); }
}
@media (max-width: 740px) {
  .settings { grid-template-columns: minmax(0, 1fr); gap: 16px; }
  .sections { display: grid; grid-template-columns: 1.2fr 1fr .8fr 1fr; gap: 3px; }
  .sections a { padding: 8px 0; gap: 5px; font-size: .8125rem; flex-direction: column; border-left: none; border-bottom: 2px solid transparent; position: relative; }
  .sections .warn { position: absolute; top: 4px; right: 0; width: 14px; }
  @container (max-width: 17rem) {
    .sections { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
}
</style>

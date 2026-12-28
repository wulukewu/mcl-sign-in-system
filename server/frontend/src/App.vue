<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api, loadMe, store } from './store'
import Admin from './views/Admin.vue'
import Auth from './views/Auth.vue'
import Dashboard from './views/Dashboard.vue'
import History from './views/History.vue'
import Schedule from './views/Schedule.vue'
import Settings from './views/Settings.vue'

const pages = { home: ['總覽', Dashboard], schedule: ['排班', Schedule], history: ['紀錄', History], settings: ['設定', Settings], admin: ['管理', Admin] }
const page = ref('home')
const tabs = computed(() => Object.entries(pages).filter(([key]) => key !== 'admin' || store.me?.is_admin))

const readHash = () => {
  const key = location.hash.slice(1)
  page.value = tabs.value.some(([k]) => k === key) ? key : 'home'
}
onMounted(async () => {
  await loadMe()
  readHash()
  addEventListener('hashchange', readHash)
})
watch(() => store.me?.id, readHash)

const theme = ref(document.documentElement.dataset.theme)
function setTheme(value) {
  theme.value = document.documentElement.dataset.theme = value
  localStorage.setItem('theme', value)
}
setTheme(localStorage.getItem('theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'))

async function logout() {
  await api('POST', '/logout').catch(() => {})
  store.me = null
}
</script>

<template>
  <template v-if="store.ready">
    <Auth v-if="!store.me" />
    <template v-else>
      <header class="top">
        <a class="brand" href="#home"><img src="/icon.svg" alt="" width="28" height="28" />MCL 打卡</a>
        <nav aria-label="主選單">
          <a v-for="[key, [name]] in tabs" :key="key" :href="`#${key}`" :aria-current="page === key ? 'page' : undefined">{{ name }}</a>
        </nav>
        <div class="who">
          <button class="quiet" @click="setTheme(theme === 'dark' ? 'light' : 'dark')">{{ theme === 'dark' ? '淺色' : '深色' }}</button>
          <span>{{ store.me.username }}</span>
          <button class="quiet" @click="logout">登出</button>
        </div>
      </header>
      <main><component :is="pages[page][1]" /></main>
    </template>
  </template>
  <div class="toast" role="status" aria-live="polite">
    <p v-if="store.toast" :class="{ bad: store.toast.bad }">{{ store.toast.text }}</p>
  </div>
</template>

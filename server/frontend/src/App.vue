<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, clearSession, decide, refresh, store, tick, toast } from './store'
import Modal from './components/Modal.vue'
import Admin from './views/Admin.vue'
import Auth from './views/Auth.vue'
import Dashboard from './views/Dashboard.vue'
import History from './views/History.vue'
import Schedule from './views/Schedule.vue'
import Settings from './views/Settings.vue'
import Setup from './views/Setup.vue'

const pages = {
  home: ['總覽', Dashboard], schedule: ['排班', Schedule], history: ['紀錄', History],
  settings: ['設定', Settings], admin: ['管理', Admin], setup: ['首次設定', Setup],
}
const tabs = computed(() => Object.keys(pages).filter(k => k !== 'setup' && (k !== 'admin' || store.me?.is_admin)))
const hash = ref(location.hash)
const route = computed(() => hash.value.slice(1).split('/'))
const page = computed(() => [...tabs.value, 'setup'].includes(route.value[0]) ? route.value[0] : 'home')
const theme = ref(localStorage.getItem('theme') || (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'))
watch(theme, value => {
  document.documentElement.dataset.theme = value
  localStorage.setItem('theme', value)
}, { immediate: true })
const toggleLabel = computed(() => theme.value === 'dark' ? '切換為淺色' : '切換為深色')

function readHash() {
  decide(false)
  store.toast = null
  hash.value = location.hash
}
watch([hash, () => store.me?.id], async () => {
  document.title = `${store.me ? pages[page.value][0] : '登入'} · MCL 打卡`
  await nextTick()
  document.querySelector('main')?.focus({ preventScroll: true })
  window.scrollTo(0, 0)
})

let timer, poll
function onVisible() {
  if (!document.hidden && store.me && !store.syncing) refresh()
}
onMounted(() => {
  tick()
  refresh()
  addEventListener('hashchange', readHash)
  addEventListener('online', onVisible)
  document.addEventListener('visibilitychange', onVisible)
  timer = setInterval(tick, 1000)
  poll = setInterval(onVisible, 15000)
})
onUnmounted(() => {
  clearInterval(timer)
  clearInterval(poll)
  removeEventListener('hashchange', readHash)
  removeEventListener('online', onVisible)
  document.removeEventListener('visibilitychange', onVisible)
})

async function logout() {
  try {
    await api('POST', '/logout')
    history.replaceState(null, '', '/')
    readHash()
    clearSession()
  } catch (err) {
    toast(`未能登出。${err.message}`, true)
  }
}
</script>

<template>
  <header class="mast">
    <div class="wrap mast-inner">
      <a href="#home" class="brand"><img src="/icon.svg" alt="" width="33" height="33" />MCL 打卡</a>
      <nav v-if="store.me && page !== 'setup'" class="main-nav" aria-label="主選單">
        <a v-for="key in tabs" :key="key" :href="`#${key}`" :aria-current="page === key ? 'page' : undefined">
          <Icon :name="key" />{{ pages[key][0] }}
        </a>
      </nav>
      <div class="account">
        <button class="square bare" :aria-label="toggleLabel" :title="toggleLabel" @click="theme = theme === 'dark' ? 'light' : 'dark'">
          <Icon :name="theme === 'dark' ? 'sun' : 'moon'" :size="21" />
        </button>
        <template v-if="store.me">
          <a class="profile" href="#settings/password" :aria-label="`${store.me.username} 的帳號設定`" :title="store.me.username">
            <span aria-hidden="true" :data-initial="store.me.username[0].toUpperCase()"></span>
            <b v-if="store.me.username.length <= 10">{{ store.me.username }}</b>
          </a>
          <button class="square bare" title="登出" aria-label="登出" @click="logout"><Icon name="logout" /></button>
        </template>
      </div>
    </div>
  </header>
  <main class="wrap" :class="{ panel: store.me, welcome: !store.me, onboarding: page === 'setup' }" tabindex="-1">
    <section v-if="store.offline" class="notice bad" role="alert">
      <Icon name="offline" />
      <div class="grow"><b>連不上伺服器</b><p>{{ store.me ? '畫面是上次同步的資料，排程可能仍在執行。' : store.offline }}</p></div>
      <button @click="refresh">重試</button>
    </section>
    <section v-if="!store.ready && !store.offline" class="loading" role="status"><Icon name="refresh" class="spin" />正在讀取面板…</section>
    <Auth v-else-if="store.ready && !store.me" @enter="readHash" />
    <template v-else-if="store.me">
      <div v-if="store.uncertain" class="notice warn" role="alert">
        <Icon name="question" /><p class="grow">{{ ['check', 'inspect'].includes(store.uncertain) ? '尚未取得查詢結果，請查看紀錄。' : '打卡結果不明，請先查人事系統，勿重複送出。' }}</p>
        <a href="#history" @click="store.uncertain = ''">查看紀錄</a>
      </div>
      <component :is="pages[page][1]" :section="route[1]" />
    </template>
  </main>
  <div class="toast" role="status">
    <p v-if="store.toast" :class="store.toast.bad ? 'bad' : 'good'">
      <Icon :name="store.toast.bad ? 'alert' : 'check'" />{{ store.toast.text }}
    </p>
  </div>
  <Modal v-if="store.confirm" confirm :title="store.confirm.title" @close="decide(false)">
    <p>{{ store.confirm.message }}</p>
    <div class="actions end">
      <button autofocus @click="decide(false)">取消</button>
      <button :class="store.confirm.danger ? 'destructive' : 'primary'" @click="decide(true)">{{ store.confirm.action }}</button>
    </div>
  </Modal>
</template>

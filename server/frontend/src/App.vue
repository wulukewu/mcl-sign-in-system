<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { api, clearSession, confirmAction, decide, refresh, store, tick, toast } from './store'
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
const invite = ref(new URLSearchParams(location.search).get('invite'))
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
  invite.value = new URLSearchParams(location.search).get('invite')
}
async function navigate() {
  if (store.me && store.scheduleDraft && location.hash !== hash.value) {
    if (store.confirm) return
    const leave = await confirmAction('放棄未儲存的變更？', `離開後，這次填寫的${store.scheduleDraft}內容會消失。`, '放棄並離開', true)
    if (!store.me) return
    // hashchange 發生時網址已改變，取消離開要讓網址和仍在編輯的畫面一致。
    if (!leave) {
      if (location.hash !== hash.value) history.pushState(null, '', hash.value || location.pathname)
      return
    }
  }
  readHash()
}
watch([hash, () => store.me?.id], async () => {
  document.title = `${store.me ? pages[page.value][0] : '登入'} · 工讀打卡`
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
  addEventListener('hashchange', navigate)
  addEventListener('online', onVisible)
  document.addEventListener('visibilitychange', onVisible)
  timer = setInterval(tick, 1000)
  poll = setInterval(onVisible, 15000)
})
onUnmounted(() => {
  clearInterval(timer)
  clearInterval(poll)
  removeEventListener('hashchange', navigate)
  removeEventListener('online', onVisible)
  document.removeEventListener('visibilitychange', onVisible)
})

function dismissInvite() {
  history.replaceState(null, '', `/${location.hash}`)
  invite.value = null
}

async function logout(useInvite = false) {
  try {
    await api('POST', '/logout')
    history.replaceState(null, '', useInvite && invite.value ? `/?invite=${encodeURIComponent(invite.value)}` : '/')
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
      <a href="#home" class="brand"><img src="/icon.svg?v=2" alt="" width="37" height="37" />工讀打卡</a>
      <nav v-if="store.me && !invite && page !== 'setup'" class="main-nav" aria-label="主選單"
        :style="{ '--count': tabs.length, '--active': tabs.indexOf(page) }">
        <a v-for="key in tabs" :key="key" :href="`#${key}`" :aria-current="page === key ? 'page' : undefined">
          <Icon :name="key" />{{ pages[key][0] }}
        </a>
      </nav>
      <div class="account">
        <button class="square bare theme-switch" :aria-label="toggleLabel" :title="toggleLabel" @click="theme = theme === 'dark' ? 'light' : 'dark'">
          <Icon name="sun" :size="21" :class="{ hidden: theme === 'light' }" />
          <Icon name="moon" :size="21" :class="{ hidden: theme === 'dark' }" />
        </button>
        <template v-if="store.me">
          <a v-if="!invite" class="profile" href="#settings/password" :aria-label="`${store.me.username} 的帳號設定`" :title="store.me.username">
            <span aria-hidden="true" :data-initial="store.me.username[0].toUpperCase()"></span>
            <b>{{ store.me.username }}</b>
          </a>
          <button class="square bare" title="登出" aria-label="登出" @click="logout(!!invite)"><Icon name="logout" /></button>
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
    <section v-else-if="store.me && invite" class="surface pad stack">
      <h1>收到工讀打卡邀請</h1>
      <p>目前登入的是 <b>{{ store.me.username }}</b>。邀請連結是用來建立新帳號的。</p>
      <div class="actions">
        <button class="primary" @click="logout(true)">登出並使用邀請</button>
        <button @click="dismissInvite">繼續使用目前帳號</button>
      </div>
    </section>
    <template v-else-if="store.me">
      <div v-if="store.uncertain" class="notice warn" role="alert">
        <Icon name="question" /><p class="grow">{{ ['check', 'inspect'].includes(store.uncertain) ? '尚未取得查詢結果，請查看紀錄。' : '打卡結果不明，請先查人事系統，勿重複送出。' }}</p>
        <a href="#history" @click="store.uncertain = ''">查看紀錄</a>
      </div>
      <component :is="pages[page][1]" :section="route[1]" />
    </template>
  </main>
  <div class="toast" role="status">
    <Transition v-if="store.me" name="feedback">
      <p v-if="store.toast" :class="store.toast.bad ? 'bad' : 'good'">
        <Icon :name="store.toast.bad ? 'alert' : 'check'" />{{ store.toast.text }}
      </p>
    </Transition>
  </div>
  <Modal v-if="store.confirm" confirm :title="store.confirm.title" @close="decide(false)">
    <p>{{ store.confirm.message }}</p>
    <div class="actions end">
      <button autofocus @click="decide(false)">取消</button>
      <button :class="store.confirm.danger ? 'destructive' : 'primary'" @click="decide(true)">{{ store.confirm.action }}</button>
    </div>
  </Modal>
</template>

import { reactive } from 'vue'

export const store = reactive({ me: null, ready: false, toast: null })

let timer
export function toast(text, bad = false) {
  store.toast = { text, bad }
  clearTimeout(timer)
  timer = setTimeout(() => (store.toast = null), bad ? 7000 : 3500)
}

export async function api(method, path, body) {
  let response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { 'content-type': 'application/json' },
      body: method === 'GET' ? undefined : JSON.stringify(body ?? {}),
    })
  } catch {
    throw new Error('連不上伺服器')
  }
  const data = await response.json().catch(() => ({}))
  if (response.status === 401 && store.me) store.me = null
  if (!response.ok) throw new Error(data.detail || `伺服器錯誤（${response.status}）`)
  return data
}

export async function loadMe() {
  try {
    store.me = await api('GET', '/me')
  } catch (error) {
    if (store.me) toast(error.message, true)
  }
  store.ready = true
}

/** Runs an action, shows the outcome, and returns whether it worked. */
export async function attempt(action, done) {
  try {
    await action()
    if (done) toast(done)
    return true
  } catch (error) {
    toast(error.message, true)
    return false
  }
}

export const WEEKDAYS = ['週一', '週二', '週三', '週四', '週五', '週六', '週日']
export const ACTIONS = { signin: '簽到', signout: '簽退', check: '測試登入' }
export const STATUS = {
  pending: ['等待中', 'wait'],
  running: ['執行中', 'wait'],
  success: ['成功', 'good'],
  already: ['已經打過', 'good'],
  skipped: ['已跳過', 'mute'],
  missed: ['錯過', 'bad'],
  capped: ['達上限', 'warn'],
  failed: ['失敗', 'bad'],
}

function format(epoch, options) {
  return new Intl.DateTimeFormat('zh-TW', { timeZone: store.me?.tz, hourCycle: 'h23', ...options }).format(epoch * 1000)
}
export const clock = (epoch) => format(epoch, { hour: '2-digit', minute: '2-digit' })
export const day = (epoch) => format(epoch, { month: 'numeric', day: 'numeric', weekday: 'short' })
export const dayOf = (iso) => {
  const [y, m, d] = iso.split('-').map(Number)
  return `${m}/${d}（${WEEKDAYS[(new Date(y, m - 1, d).getDay() + 6) % 7]}）`
}

import { reactive } from 'vue'

export const store = reactive({
  me: null, jobs: null, schedule: null, ready: false, offline: '', expired: false,
  now: 0, toast: null, confirm: null, running: '', uncertain: '', test: null, syncing: false,
  scheduleDraft: '',
})

let version = 0
let sessionTag = null
const sessions = typeof BroadcastChannel === 'function' ? new BroadcastChannel('panel-session') : null
if (sessions) sessions.onmessage = () => {
  if (sessionTag) clearSession(true)
}
let offset = 0
let timer

export function toast(text, bad = false) {
  store.toast = { text, bad }
  clearTimeout(timer)
  timer = setTimeout(() => (store.toast = null), bad ? 7000 : 3500)
}

export function confirmAction(title, message, action, danger = false) {
  return new Promise(resolve => {
    store.confirm = { title, message, action, danger, resolve }
  })
}

export function decide(answer) {
  store.confirm?.resolve(answer)
  store.confirm = null
}

export function clearSession(expired = false) {
  version++
  sessionTag = null
  // 回到登入頁要用裝置時間，不沿用上一個帳號的伺服器時間差。
  offset = 0
  tick()
  decide(false)
  Object.assign(store, {
    me: null, jobs: null, schedule: null, toast: null, ready: true,
    running: '', uncertain: '', offline: '', test: null, syncing: false, expired,
  })
}

export async function api(method, path, body) {
  const tag = sessionTag
  const headers = { 'content-type': 'application/json' }
  if (tag) headers['X-Panel-Session'] = tag
  let response, data
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), 25000)
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal: controller.signal,
      headers,
      body: method === 'GET' ? undefined : JSON.stringify(body ?? {}),
    })
    data = await response.json()
  } catch {
    throw new Error('伺服器沒有回應，請檢查連線。')
  } finally {
    clearTimeout(timeout)
  }
  if (tag !== sessionTag) throw new Error('此分頁的登入已變更。')
  if (!response.ok) {
    if (response.status === 401 && tag) clearSession(true)
    const error = new Error(data.detail || `伺服器錯誤（${response.status}）`)
    error.status = response.status
    throw error
  }
  const next = response.headers.get('X-Panel-Session')
  if (next || path === '/logout') {
    sessionTag = next
    sessions?.postMessage('changed')
  }
  return data
}

export function tick() {
  store.now = Math.floor(Date.now() / 1000 + offset)
}

// Publish a complete snapshot. Older polls must not replace a more recent edit.
export async function refresh() {
  const request = ++version
  store.syncing = true
  try {
    if (!sessionTag) {
      const { tag } = await api('GET', '/session')
      if (request !== version) return false
      if (!tag) {
        clearSession()
        return false
      }
      sessionTag = tag
    }
    const me = await api('GET', '/me')
    if (request !== version) return false
    if (store.me && store.me.id !== me.id) {
      clearSession(true)
      return false
    }
    const [jobs, schedule] = await Promise.all([api('GET', '/jobs'), api('GET', '/schedule')])
    if (request !== version) return false
    offset = me.server_time - Date.now() / 1000
    tick()
    Object.assign(store, { me, jobs, schedule, offline: '', ready: true, expired: false })
    return true
  } catch (error) {
    if (request !== version) return false
    if (error.status === 401) clearSession()
    else store.offline = error.message
    return false
  } finally {
    if (request === version) store.syncing = false
  }
}

export async function change(method, path, body, message) {
  await api(method, path, body)
  await refresh()
  if (message && store.me) toast(message)
}

export const isPunch = action => action === 'signin' || action === 'signout'

export async function punch(action, { project, content } = {}) {
  if (store.running) throw new Error('上一個動作還在執行。')
  const session = store.me.id
  store.running = action
  // A read-only request cannot settle a previous punch whose response was lost.
  if (isPunch(action) || !isPunch(store.uncertain)) store.uncertain = ''
  let id
  try {
    ;({ id } = await api('POST', '/punch', { action, project, content }))
    for (;;) {
      await new Promise(done => setTimeout(done, 1200))
      if (store.me?.id !== session) return
      const job = await api('GET', `/jobs/${id}`)
      if (store.me?.id !== session) return
      if (job.status !== 'running' && job.status !== 'pending') return job
    }
  } catch (error) {
    if (store.me?.id === session && (id || !error.status || error.status >= 500)) {
      if (!isPunch(store.uncertain)) store.uncertain = action
      if (action === 'inspect') throw new Error('未取得查詢結果，請查看紀錄或重新查詢。')
      throw new Error(action === 'check' ? '測試結果尚未取得。' : '未取得打卡結果，請先查紀錄。')
    }
    throw error
  } finally {
    if (store.me?.id === session) {
      await refresh()
      if (store.me?.id === session) store.running = ''
    }
  }
}

export const WEEKDAYS = ['週一', '週二', '週三', '週四', '週五', '週六', '週日']
export const ACTIONS = { signin: '簽到', signout: '簽退', check: '測試登入', inspect: '唯讀查詢' }
const formatters = new Map()
export function clock(epoch, zone = store.me?.tz) {
  if (!formatters.has(zone)) formatters.set(zone, new Intl.DateTimeFormat('zh-TW', {
    timeZone: zone, hourCycle: 'h23', hour: '2-digit', minute: '2-digit',
  }))
  return formatters.get(zone).format(epoch * 1000)
}
export const minutes = time => Number(time.slice(0, 2)) * 60 + Number(time.slice(3, 5))
export function durationLabel(seconds) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor(seconds / 60) % 60
  if (seconds > 0 && !h && !m) return '不到 1 分'
  return [h || !m ? `${h} 小時` : '', m ? `${m} 分` : ''].filter(Boolean).join(' ')
}
export const weekday = iso => (new Date(`${iso}T00:00:00Z`).getUTCDay() + 6) % 7
export const shortDate = iso => iso.slice(5).replace('-', '/')
export const dayOf = iso => `${shortDate(iso)} ${WEEKDAYS[weekday(iso)]}`
export const relativeDay = iso => {
  const diff = (Date.parse(iso) - Date.parse(store.me.today)) / 86400000
  return ({ '-1': '昨天', 0: '今天', 1: '明天', 2: '後天' })[diff] || shortDate(iso)
}
export const stamp = epoch => new Intl.DateTimeFormat('zh-TW', {
  timeZone: store.me.tz, month: 'numeric', day: 'numeric', year: 'numeric',
}).format(epoch * 1000) + ` ${clock(epoch)}`
export const onLeave = iso => store.schedule.days_off.some(d => d.start <= iso && d.end >= iso)

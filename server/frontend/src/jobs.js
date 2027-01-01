import { clock, isPunch, minutes, store, weekday } from './store'

const statuses = {
  pending: ['已排定', 'accent', 'clock'],
  running: ['執行中', 'accent', 'refresh'],
  success: ['成功', 'good', 'check'],
  already: ['已簽到', 'good', 'double'],
  skipped: ['已跳過', 'muted', 'skip'],
  missed: ['錯過時間', 'bad', 'alarm'],
  capped: ['時數受限', 'warn', 'limit'],
  failed: ['失敗', 'bad', 'cross'],
  interrupted: ['執行中斷', 'bad', 'alert'],
  unverified: ['無法確認', 'warn', 'question'],
  in: ['簽到中', 'good', 'clock'],
  out: ['未簽到', 'muted', 'clock'],
  unknown: ['狀態不明', 'warn', 'question'],
}

export function result(job) {
  let key = job.status
  if (job.action === 'inspect' && key === 'success') {
    key = job.resolved_project && ['in', 'out'].includes(job.observed_state) ? job.observed_state : 'unknown'
  }
  if (job.code === 'unverified') key = 'unverified'
  if (['internal', 'restart'].includes(job.code)) key = 'interrupted'
  const [label, tone, icon] = statuses[key] || statuses.unknown
  return { label, tone, icon, problem: tone === 'warn' || tone === 'bad' }
}

const causes = {
  network: '連線異常', timeout: '連線逾時', captcha: '需要驗證碼',
  no_credentials: '未設定登入', credentials: '登入資料不可用', bad_credentials: '帳密不符',
  cookie_expired: 'Cookie 失效', otp_required: '缺少 OTP 金鑰', otp_rejected: 'OTP 驗證未通過',
  humansys_denied: '無法進入人事系統', alert: '人事系統訊息', no_button: '沒有打卡按鈕',
  project_not_found: '找不到計畫', project_ambiguous: '符合多個計畫', project_unknown: '簽到計畫不明',
  not_signed_in: '查無簽到', restart: '伺服器重啟', not_started: '排隊時重啟，未送出', internal: '系統錯誤',
}
export const cause = job => causes[job.code] || result(job).label

export function advice(job) {
  if (!result(job).problem) return []
  const punch = isPunch(job.action)
  if (!punch && (job.code === 'unverified' || ['success', 'missed', 'capped'].includes(job.status))) {
    return [job.action === 'inspect' ? '未取得此計畫的狀態，請重新查詢。' : '無法確認測試結果，請重新測試登入。']
  }
  if (job.code === 'unverified') return ['可能已送出。請先查人事系統，勿重複打卡。']
  if (job.status === 'capped') {
    return [job.action === 'signin' ? '這次簽到未送出，請核對本月上限。' : '同班簽到受限，因此未自動簽退。', 'work']
  }
  if (job.status === 'missed') return ['已超過補打時間，請到人事系統核對並補登。']
  const verify = punch ? '請核對人事系統，必要時補登。' : ''
  switch (job.code) {
    case 'not_started':
      return [punch ? '這次操作未送出。請先核對目前狀態與排程，再決定是否手動打卡。' : '這次操作未送出，請重新查詢。']
    case 'no_credentials': case 'credentials': case 'bad_credentials': case 'cookie_expired':
    case 'otp_required': case 'otp_rejected':
      return [`請更新 Portal 登入資料後再測試。${verify}`, 'portal']
    case 'project_not_found':
      return [`請更新計畫清單，核對預設與班次指定的計畫。${verify}`, 'work']
    case 'project_ambiguous':
      return [`請改選唯一的計畫全名。同名時請洽管理員。${verify}`, 'work']
    case 'project_unknown':
      return ['舊紀錄沒有計畫名稱，請核對原計畫後自行簽退。']
    case 'captcha': case 'network': case 'timeout':
      return [`請管理員檢查校內連線。${verify}`]
    case 'humansys_denied': case 'alert': case 'no_button':
      return [`請登入人事系統確認權限及系統訊息。${punch ? '必要時補登。' : ''}`]
    case 'not_signed_in':
      return [`此計畫查無簽到紀錄。${verify}`]
    default:
      return [`請聯絡管理員。${verify}`]
  }
}

// A keyword or today's default is never evidence of the plan used by a past job.
export const projectName = job => job.resolved_project || (job.project_mode === 'exact' && job.project) || ''

export function projectRule(job) {
  if (job.project_mode === 'exact' && job.project) return `固定：${job.project}`
  if (job.project_mode === 'keyword' && job.project) return `關鍵字：${job.project}`
  if (job.project_mode === 'first') return '清單第一項'
  if (job.project_mode === 'auto') return '僅有一個計畫時自動選用'
  return '未記錄計畫'
}

export function plannedProject(job) {
  if (projectName(job)) return `固定：${job.resolved_project || job.project_preview || job.project}`
  if (!job.project_preview) return `待確認 · ${projectRule(job)}`
  return `${job.project_mode === 'first' ? '首項預覽' : '預覽'}：${job.project_preview}`
}

// Rebuilding a schedule only replaces pending jobs. Never offer to restore a
// stale skip (old time, deleted shift, or a new day off) as if it were current.
export function matchesShift(job) {
  const shift = store.schedule.shifts.find(s => s.id === job.shift_id)
  if (!shift || (shift.date !== job.date && shift.weekday !== weekday(job.date))) return false
  if (clock(job.due_at) !== (job.action === 'signin' ? shift.start : shift.end)) return false
  // An in-progress shift signs out using the original sign-in, even after a settings change.
  if (job.action === 'signout') return true
  const mode = shift.project ? 'exact' : store.me.project_mode
  if (job.project_mode && (job.project_mode !== mode || (job.project || '') !== (shift.project ?? store.me.project))) return false
  return job.content == null || job.content === (shift.content ?? store.me.content)
}

export function overCap(job) {
  const { monthly_cap, worked_seconds, today, server_time } = store.me
  if (!monthly_cap || job.action !== 'signin' || job.date.slice(0, 7) !== today.slice(0, 7)) return false
  const shift = store.schedule.shifts.find(s => s.id === job.shift_id)
  const elapsed = Math.max(0, server_time - job.due_at)
  const span = shift ? Math.max(0, (minutes(shift.end) - minutes(shift.start)) * 60 - elapsed) : 0
  const used = worked_seconds + (job.date === today ? store.me.open_seconds || 0 : 0)
  return used >= monthly_cap * 3600 || used + span > monthly_cap * 3600
}

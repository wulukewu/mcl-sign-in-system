import { clock, minutes, store, weekday } from './store'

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
  unknown: ['狀態不明', 'warn', 'question'],
}

export function result(job) {
  let key = job.status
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
  project_not_found: '找不到計畫', project_ambiguous: '符合多個計畫',
  not_signed_in: '查無簽到', restart: '伺服器重啟', internal: '系統錯誤',
}
export const cause = job => causes[job.code] || result(job).label

export function advice(job) {
  if (job.code === 'unverified') return ['可能已送出。請先查人事系統，勿重複打卡。']
  if (job.status === 'capped') return ['這一班不打卡，請核對本月上限。', 'work']
  if (job.status === 'missed') return ['已超過補打時間，請到人事系統核對並補登。']
  const check = job.action === 'check'
  const verify = check ? '' : '請核對人事系統，必要時補登。'
  switch (job.code) {
    case 'no_credentials': case 'credentials': case 'bad_credentials': case 'cookie_expired':
    case 'otp_required': case 'otp_rejected':
      return [`請更新 Portal 登入資料後再測試。${verify}`, 'portal']
    case 'project_not_found': case 'project_ambiguous':
      return [`請填入能對應單一計畫的名稱。${verify}`, 'work']
    case 'captcha': case 'network': case 'timeout':
      return [`請管理員檢查校內連線。${verify}`]
    case 'humansys_denied': case 'alert': case 'no_button':
      return [`請登入人事系統確認權限及系統訊息。${check ? '' : '必要時補登。'}`]
    case 'not_signed_in':
      return ['人事系統沒有簽到中的紀錄，請核對並補登。']
    default:
      return [`請聯絡管理員。${verify}`]
  }
}

// Rebuilding a schedule only replaces pending jobs. Never offer to restore a
// stale skip (old time, deleted shift, or a new day off) as if it were current.
export function matchesShift(job) {
  const shift = store.schedule.shifts.find(s => s.id === job.shift_id)
  return shift && (shift.date === job.date || shift.weekday === weekday(job.date))
    && clock(job.due_at) === (job.action === 'signin' ? shift.start : shift.end)
}

export function overCap(job) {
  const { monthly_cap, worked_seconds, today } = store.me
  if (!monthly_cap || job.action !== 'signin' || job.date.slice(0, 7) !== today.slice(0, 7)) return false
  const shift = store.schedule.shifts.find(s => s.id === job.shift_id)
  const span = shift ? (minutes(shift.end) - minutes(shift.start)) * 60 : 0
  return worked_seconds >= monthly_cap * 3600 || worked_seconds + span > monthly_cap * 3600
}

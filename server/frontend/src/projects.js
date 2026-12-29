import { punch, store } from './store'

export async function checkProjects() {
  const user = store.me.id
  store.test = null
  const job = await punch('check')
  if (job && store.me?.id === user) store.test = job
}

export const projectIssue = job => ['project_not_found', 'project_ambiguous'].includes(job?.code)
export const loginFailed = job => job && job.status !== 'success' && !projectIssue(job)
export function latestCheck(me) {
  const job = store.test
  if (!job || !me.cred_mode || ((me.cred_error || me.projects_at == null) && !loginFailed(job))) return null
  if (job.finished_at && me.projects_at > job.finished_at) return null
  return job
}
export function canSchedule(me, draft) {
  return Boolean(me.cred_mode && !me.cred_error && !loginFailed(latestCheck(me))
    && !store.offline && store.uncertain !== 'check' && me.projects_at != null
    && (draft ? draft.name : me.project_preview && !me.project_error))
}

export function savedRule(me) {
  const mode = me.project_mode || (me.project ? 'keyword' : 'auto')
  return { mode, project: mode === 'keyword' || mode === 'exact' ? me.project : '' }
}

export function ruleLabel({ mode, project }) {
  if (mode === 'keyword') return `關鍵字「${project}」`
  if (mode === 'exact') return `固定「${project}」`
  return mode === 'first' ? '每次選第一個' : '只有一個才自動選'
}

// Keep the HumanSys order and every duplicate, including whitespace variants.
export const projectKey = name => name.replace(/\s+/gu, '')
export function projectRows(names) {
  const counts = new Map()
  const rows = []
  for (const name of names) {
    const key = projectKey(name)
    if (!key) continue
    counts.set(key, (counts.get(key) || 0) + 1)
    rows.push({ name, key })
  }
  return rows.map(row => ({
    ...row,
    duplicate: counts.get(row.key) > 1,
    tooLong: [...row.name].length > 500,
  }))
}

// Only unsaved rules need a local preview. The saved result comes from /me.
export function previewRule({ mode, project }, rows, loaded) {
  const key = projectKey(project)
  if (mode === 'keyword' && !key) return { error: '請輸入關鍵字。', invalid: true }
  if (!loaded || !rows.length) {
    return { error: loaded ? '人事系統沒有可選的計畫，暫時無法簽到。' : '讀取清單後才能確認計畫。', invalid: mode === 'exact' }
  }
  if (mode === 'auto' && rows.length > 1) return { error: '有多個計畫，只有剩下一個時才會簽到。' }
  const matches = mode === 'keyword' ? rows.filter(row => row.key.includes(key))
    : mode === 'exact' ? rows.filter(row => row.key === key) : [rows[0]]
  if (!matches.length) {
    return { error: mode === 'exact' ? '這個計畫已不在清單，請重新選擇。' : '找不到符合的計畫，請修改關鍵字。', invalid: true }
  }
  if (matches.length > 1 || matches[0].duplicate) {
    const same = matches.every(row => row.key === matches[0].key)
    return { error: same ? '同名計畫無法區分，請到人事系統確認。' : `符合 ${matches.length} 個計畫，請輸入更完整的關鍵字。`, invalid: true }
  }
  return { name: matches[0].name }
}

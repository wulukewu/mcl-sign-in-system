<script setup>
import { computed, ref } from 'vue'
import { ACTIONS, punch, stamp, store } from '../store'
import { projectRule } from '../jobs'
import { projectLabels, projectRows } from '../projects'
import { useTask } from '../useTask'
import JobNote from './JobNote.vue'
import Modal from './Modal.vue'
import Status from './Status.vue'

const props = defineProps({ action: String, locked: Boolean, uncertain: Boolean })
defineEmits(['close'])
const me = computed(() => store.me)
const inspect = props.action === 'inspect'
const signin = props.action === 'signin'
const name = ACTIONS[props.action]
const open = computed(() => me.value.open_projects || [])
const choices = computed(() => {
  const plans = projectRows(me.value.projects || [])
  const previous = projectRows(open.value)
  const opened = new Set(previous.map(p => p.key))
  // An earlier sign-in may predate the latest list. Never substitute the new default.
  if (!signin) {
    const known = new Set(plans.map(p => p.key))
    for (const p of previous) if (!known.has(p.key)) plans.push({ ...p, missing: true })
  }
  const labels = projectLabels(plans.map(p => p.name))
  return plans.map(p => ({ ...p, label: labels.get(p.name) || p.name, open: opened.has(p.key), disabled: p.duplicate || p.tooLong }))
})

// Pin the exact choice and content on opening, even if a poll changes the defaults.
const signout = props.action === 'signout'
const preferred = choices.value.find(p => !p.disabled && (signout || (inspect && open.value.length)
  ? open.value.length === 1 && p.open
  : p.name === me.value.project_preview))
const project = ref(preferred?.name || (inspect ? null : ''))
const content = ref(me.value.content || '')
const selected = computed(() => choices.value.find(p => p.name === project.value && !p.disabled))
const noChoice = computed(() => !choices.value.some(p => !p.disabled))
const credentials = computed(() => !me.value.cred_mode || me.value.cred_error)
const issue = computed(() => {
  if (credentials.value) return '請先更新 Portal 登入資料。'
  if (!inspect && store.offline) return '資料未同步，請恢復連線再打卡。'
  if (props.locked) return '上一個動作還在執行，請稍候。'
  if (signin && me.value.monthly_cap && me.value.worked_seconds + (me.value.open_seconds || 0) >= me.value.monthly_cap * 3600) return '本月含未簽退的工時已達上限。'
  if (inspect && project.value === null) return ''
  if (project.value && !selected.value) return '清單已變更，請重新選擇計畫。'
  if (noChoice.value) return '沒有可辨識的計畫，請更新清單。'
  if (!selected.value) return '請選擇本次計畫。'
  if (signin && !content.value.trim()) return '請填寫工作內容。'
  return ''
})

const closeButton = ref(null)
const receipt = ref(null)
const { busy, error, run } = useTask()
const sent = computed(() => busy.value || !!receipt.value || !!error.value)
function submit() {
  if (sent.value || issue.value) return
  closeButton.value.focus()
  run(async () => {
    receipt.value = await punch(props.action, {
      project: project.value || undefined,
      content: signin ? content.value.trim() : undefined,
    })
  })
}
</script>

<template>
  <Modal confirm :title="inspect ? '唯讀查詢' : sent ? `手動${name}` : `現在手動${name}？`" @close="$emit('close')">
    <div v-if="receipt" class="stack tight" role="status">
      <div class="actions"><b>{{ inspect ? '此計畫當時的狀態' : `${name}結果` }}</b><Status :job="receipt" /></div>
      <JobNote :job="receipt" detail />
      <p v-if="inspect" class="hint">僅查詢這個計畫，不影響打卡紀錄或工時。</p>
    </div>
    <div v-else-if="error" class="stack tight" role="alert">
      <p class="error">{{ error }}</p>
      <div class="actions"><a href="#history">查看紀錄<Icon name="right" :size="16" /></a></div>
    </div>
    <div v-else-if="busy" class="stack tight" role="status">
      <p class="actions accent"><Icon name="refresh" class="spin" />{{ inspect ? '正在查詢人事系統…' : `正在確認${name}結果…` }}</p>
      <p>{{ project || projectRule(me) }}</p>
      <p class="hint">關閉後可到紀錄查看結果。</p>
    </div>
    <template v-else>
      <label>本次計畫
        <span class="select-field">
          <select v-model="project" aria-describedby="manual-plan manual-hint">
            <option v-if="inspect && !preferred" :value="null">依預設規則查詢</option>
            <option v-else disabled value="">請選擇計畫</option>
            <option v-for="(p, i) in choices" :key="`${i}:${p.name}`" :value="p.name" :disabled="p.disabled">
              {{ p.duplicate ? '同名，無法選擇 · ' : p.tooLong ? '超過 500 字 · ' : p.open ? '未簽退 · ' : '' }}{{ p.label }}
            </option>
          </select>
        </span>
        <small v-if="me.projects_at">清單更新於 {{ stamp(me.projects_at) }}</small>
      </label>
      <p id="manual-plan" class="hint">
        <template v-if="selected">
          <span class="plan-name" :tabindex="selected.name.length > 40 ? 0 : undefined" :title="selected.name">
            {{ inspect ? '查詢' : name }}：<b>{{ selected.name }}</b>
          </span>
          <span v-if="selected.missing" class="warn">（原簽到計畫，最近清單中找不到）</span>
          <span v-else-if="selected.open" :class="signin ? 'warn' : 'accent'">（{{ signin ? '面板尚無簽退紀錄' : '原簽到計畫' }}）</span>
        </template>
        <template v-else-if="inspect && project === null">
          依預設規則查詢：{{ projectRule(me) }}
          <span v-if="me.project_error" class="warn">{{ me.project_error }}</span>
        </template>
        <template v-else-if="signout && open.length">有多筆或同名的未簽退計畫，請核對後指定。</template>
        <template v-else-if="signout">面板沒有可配對的簽到計畫，請先核對再選擇。</template>
        <template v-else>只變更這一次，不會修改預設計畫。</template>
      </p>
      <label v-if="signin">本次工作內容
        <textarea v-model="content" rows="2" required maxlength="200" aria-describedby="manual-hint"></textarea>
      </label>
      <p v-if="inspect" class="hint">只查人事系統的簽到狀態，不會打卡或計入工時。</p>
      <p v-else class="hint">
        <span v-if="uncertain" class="warn">上次打卡狀態不明，請先查詢。</span>
        <span v-if="signin && open.length && selected && !selected.open" class="warn">另有尚未簽退的計畫，請先核對是否會重複計算工時。</span>
        <span v-if="signout && open.length && selected && !selected.open" class="warn">這不是原簽到計畫。</span>
        會在人事系統留下真實工時紀錄，不會更動預設或排程。
      </p>
      <div id="manual-hint" aria-live="polite">
        <p v-if="issue" class="warn">{{ issue }}</p>
        <a v-if="credentials" href="#settings/portal">更新登入資料</a>
        <a v-else-if="noChoice || (!selected && me.project_error)" href="#settings/work">檢查計畫設定</a>
      </div>
    </template>
    <template #footer>
      <div class="actions end">
        <button ref="closeButton" autofocus @click="$emit('close')">{{ sent ? '關閉' : '取消' }}</button>
        <button v-if="!sent" class="primary" :disabled="!!issue" @click="submit">{{ inspect ? '查詢狀態' : `確認${name}` }}</button>
      </div>
    </template>
  </Modal>
</template>

<style scoped>
.plan-name { display: block; max-height: 9lh; overflow-y: auto; }
.plan-name b { color: var(--ink); }
#manual-hint:empty { display: none; }
@media (max-height: 700px) {
  .plan-name { max-height: 3lh; }
}
</style>

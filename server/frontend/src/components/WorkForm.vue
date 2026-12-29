<script setup>
import { computed, ref } from 'vue'
import { change, store } from '../store'
import { canSchedule, loginFailed, previewRule, projectRows, savedRule } from '../projects'
import { useTask } from '../useTask'
import ProjectPicker from './ProjectPicker.vue'

const props = defineProps({ setup: Boolean, portal: Boolean, locked: Boolean })
const { busy, error, run } = useTask()
const me = computed(() => store.me)
const disabled = computed(() => props.locked || busy.value || !!store.running)
const saved = computed(() => savedRule(me.value))
const rows = computed(() => projectRows(me.value.projects || []))

// Let clean fields follow /me, but keep local edits through polling and checks.
const selection = ref(null)
const rule = computed({
  get: () => selection.value || saved.value,
  set: value => {
    selection.value = value.mode === saved.value.mode && value.project === saved.value.project ? null : value
  },
})
const draft = computed(() => selection.value && previewRule(rule.value, rows.value, me.value.projects_at != null))
const edits = ref({})
function field(key) {
  return computed({
    get: () => key in edits.value ? edits.value[key] : me.value[key],
    set: value => {
      if (value === me.value[key]) delete edits.value[key]
      else edits.value[key] = value
    },
  })
}
const content = field('content')
const cap = field('monthly_cap')
const dirty = computed(() => !!selection.value || Object.keys(edits.value).length > 0)
const ready = computed(() => canSchedule(me.value))
const proceed = computed(() => props.setup && canSchedule(me.value, draft.value))
const showSchedule = computed(() => ready.value && !disabled.value && !dirty.value
  && (props.setup || !store.schedule.shifts.length))

function save(fixed) {
  if (disabled.value || draft.value?.invalid) return
  run(async () => {
    const next = fixed ? { mode: 'exact', project: fixed } : selection.value
    const advance = !fixed && proceed.value
    // Send only edited fields. Another tab may have saved a new default meanwhile.
    const changes = { ...edits.value }
    if (changes.monthly_cap === '') changes.monthly_cap = null
    if (next) Object.assign(changes, { project_mode: next.mode, project: next.project })
    await change('PUT', '/settings', changes, fixed ? '已固定計畫' : '已儲存打卡設定')
    if (!store.me || store.offline) return
    if (next && !loginFailed(store.test)) store.test = null
    selection.value = null
    edits.value = {}
    if (advance && ready.value && location.hash.startsWith('#setup')) location.hash = '#setup/schedule'
  })
}
</script>

<template>
  <form class="stack" :aria-busy="busy" @submit.prevent="save()">
    <ProjectPicker v-model="rule" :rows="rows" :draft="draft" :pristine="!dirty"
      :locked="disabled" :portal="portal" @fix="save" />
    <details v-if="!portal || setup" :open="!setup">
      <summary><Icon class="chevron" name="chevron" :size="16" />工作內容與每月上限
        <small v-if="setup">{{ content }} · {{ cap ? `${cap} 小時` : '無上限' }}</small>
      </summary>
      <fieldset class="stack tight" :disabled="disabled">
        <label>工作內容<input v-model.trim="content" maxlength="200" required /></label>
        <label>每月時數上限（選填）
          <input v-model.number="cap" type="number" min="1" max="300" placeholder="不設上限" aria-describedby="cap-hint" />
          <small id="cap-hint">所有計畫共用，以小時計。加上下一班會超過上限，就不自動簽到。</small>
        </label>
      </fieldset>
    </details>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <div v-if="dirty || !portal || showSchedule" class="actions">
      <button v-if="dirty || !portal" class="primary" :disabled="disabled || draft?.invalid || !dirty"
        :aria-describedby="draft ? 'project-draft' : undefined">
        {{ busy ? '儲存中…' : !dirty ? '已儲存' : proceed ? '儲存並前往排班' : '儲存打卡設定' }}
        <Icon v-if="proceed" name="right" />
      </button>
      <a v-if="showSchedule" :class="{ 'button primary': setup }" href="#setup/schedule">前往排班<Icon name="right" /></a>
    </div>
  </form>
</template>

<style scoped>
summary { flex-wrap: wrap; }
summary small { flex: 1 0 100%; padding-left: 24px; }
details[open] summary { margin-bottom: 8px; }
details[open] summary small { display: none; }
</style>

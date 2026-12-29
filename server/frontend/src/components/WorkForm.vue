<script setup>
import { computed } from 'vue'
import { store } from '../store'
import { useSettings } from '../useSettings'
import { canSchedule, loginFailed, previewRule, projectRows, savedRule } from '../projects'
import { useTask } from '../useTask'
import ProjectPicker from './ProjectPicker.vue'

const props = defineProps({ setup: Boolean, portal: Boolean, locked: Boolean })
const { busy, error, run } = useTask()
const me = computed(() => store.me)
const disabled = computed(() => props.locked || busy.value || !!store.running)
const saved = computed(() => savedRule(me.value))
const rows = computed(() => projectRows(me.value.projects || []))

const { dirty, edits, edit, field, saveSettings } = useSettings()
const rule = computed({
  get: () => edits.value.project_mode ? savedRule(edits.value) : saved.value,
  set: value => edit({ project_mode: value.mode, project: value.project }),
})
const draft = computed(() => edits.value.project_mode && previewRule(rule.value, rows.value, me.value.projects_at != null))
const content = field('content')
const cap = field('monthly_cap')
const ready = computed(() => canSchedule(me.value))
const proceed = computed(() => props.setup && canSchedule(me.value, draft.value))
const showSchedule = computed(() => ready.value && !disabled.value && !dirty.value
  && (props.setup || !store.schedule.shifts.length))

function revealInvalid(event) {
  const section = event.target.closest('details')
  if (section) section.open = true
}

function save(fixed) {
  if (disabled.value || draft.value?.invalid) return
  run(async () => {
    if (fixed) rule.value = { mode: 'exact', project: fixed }
    const changedRule = !!edits.value.project_mode
    const advance = !fixed && proceed.value
    if (cap.value === '') cap.value = null
    await saveSettings(fixed ? '已固定計畫' : '已儲存打卡設定')
    if (!store.me || store.offline) return
    if (changedRule && !loginFailed(store.test)) store.test = null
    if (advance && ready.value && location.hash.startsWith('#setup')) location.hash = '#setup/schedule'
  })
}
</script>

<template>
  <form class="stack" :aria-busy="busy" @invalid.capture="revealInvalid" @submit.prevent="save()">
    <ProjectPicker v-model="rule" :rows="rows" :draft="draft" :pristine="!dirty"
      :locked="disabled" :portal="portal" @fix="save" />
    <details v-if="!portal || setup" open>
      <summary><Icon class="chevron" name="chevron" :size="16" />工作內容與每月上限</summary>
      <fieldset class="stack tight" :disabled="disabled">
        <label>工作內容<input v-model.trim="content" maxlength="200" required aria-describedby="content-hint" /></label>
        <small id="content-hint">簽到時會送到人事系統。請依實際工作填寫，例如「圖書整理」；各班也可分別指定。</small>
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
details[open] summary { margin-bottom: 8px; }
</style>

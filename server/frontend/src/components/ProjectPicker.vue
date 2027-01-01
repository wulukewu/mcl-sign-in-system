<script setup>
import { computed, ref, watch } from 'vue'
import { stamp, store } from '../store'
import { checkProjects, latestCheck, loginFailed, projectIssue, ruleLabel, savedRule } from '../projects'
import { useTask } from '../useTask'
import JobNote from './JobNote.vue'
import Status from './Status.vue'

const props = defineProps({
  rows: Array, draft: Object, locked: Boolean, portal: Boolean, pristine: Boolean,
})
const rule = defineModel({ required: true })
defineEmits(['fix'])
const me = computed(() => store.me)
const test = computed(() => latestCheck(me.value))
const saved = computed(() => savedRule(me.value))
const loaded = computed(() => me.value.projects_at != null)
const checking = computed(() => store.running === 'check')
const { error, run } = useTask()
const feedback = ref(null)
const previous = ref('')
const rulesOpen = ref(['keyword', 'first'].includes(saved.value.mode) || (!loaded.value && !props.portal))
const keyword = computed({
  get: () => rule.value.mode === 'keyword' ? rule.value.project : saved.value.mode === 'keyword' ? saved.value.project : '',
  set: project => { rule.value = { mode: 'keyword', project } },
})
const fixed = row => rule.value.mode === 'exact' && !row.duplicate
  && row.name === (props.draft ? props.draft.name : me.value.project_preview)
const single = computed(() => props.pristine && props.rows.length === 1 && !props.rows[0].tooLong)
const savedIssue = computed(() => {
  if (!loaded.value) return ''
  if (!props.rows.length) return '人事系統沒有可選的計畫，請確認權限後重整清單。'
  if (me.value.project_error && saved.value.mode === 'auto' && props.rows.some(row => !row.duplicate)) {
    return '有多個計畫，請從清單選一個。'
  }
  return me.value.project_error
})
watch(me, (current, before) => {
  if (!current?.project_preview || current.project_mode !== before.project_mode || current.project !== before.project) {
    previous.value = ''
  } else if (before.project_preview && before.project_preview !== current.project_preview && current.project_mode !== 'exact') {
    previous.value = before.project_preview
  }
})
watch(test, job => {
  if (job) {
    error.value = ''
    feedback.value?.focus()
  }
}, { flush: 'post' })
</script>

<template>
  <div class="stack tight">
    <p v-if="checking" class="loading accent" role="status">
      <Icon name="refresh" class="spin" />正在測試登入、讀取清單，不會打卡…
    </p>
    <p v-else-if="error" class="error" role="alert">{{ error }}</p>
    <div v-else-if="test" ref="feedback" tabindex="-1" role="status">
      <div v-if="loginFailed(test)" class="notice bad">
        <div class="grow">
          <div class="actions"><b>測試登入</b><Status :job="test" /></div>
          <JobNote :job="test" detail :testing="portal" />
          <p v-if="portal && me.cred_error">請按上方「更新資料」再測試。</p>
        </div>
      </div>
      <p v-else class="actions good">
        <Icon name="check" />
        <b>{{ projectIssue(test) ? 'Portal 已登入，請確認計畫' : '測試登入成功' }}</b>
        <small v-if="test.resolved_project && test.resolved_project !== me.project_preview">
          測試時選到：{{ test.resolved_project }}
        </small>
        <a v-if="test.screenshot" :href="`/api/jobs/${test.id}/screenshot`" target="_blank" rel="noopener">查看截圖<Icon name="link" :size="15" /></a>
      </p>
    </div>
    <div v-else-if="me.cred_error && !portal" class="notice bad">
      <span class="grow">{{ me.cred_error }}</span><a href="#settings/portal">更新登入資料</a>
    </div>

    <div class="spread">
      <h3>打卡計畫 <small v-if="loaded">{{ rows.length }} 項</small></h3>
      <button v-if="me.cred_mode" class="compact" :class="{ primary: !loaded && !me.cred_error }" type="button" :disabled="locked || !!me.cred_error"
        aria-describedby="project-check" @click="run(checkProjects)">
        <Icon name="refresh" :size="16" />{{ loaded ? '重整清單' : '載入清單' }}
      </button>
      <a v-else-if="!portal" href="#settings/portal">設定 Portal 登入<Icon name="right" /></a>
    </div>
    <div class="hint">
      <p v-if="loaded">上次讀取 <span class="time">{{ stamp(me.projects_at) }}</span></p>
      <p v-else>尚未讀取人事系統的計畫，可先設定關鍵字。</p>
      <small v-if="me.cred_mode" id="project-check">{{ me.cred_error ? '請先更新 Portal 登入資料，再讀取清單。' : '用已存資料測試登入，不會打卡。' }}</small>
    </div>
    <div class="ticket" role="status">
      <div class="actions"><Icon name="work" :size="17" />已儲存：{{ ruleLabel(saved) }}</div>
      <template v-if="draft && rule.mode === 'exact'">
        <p id="project-draft" :class="draft.error ? 'warn' : 'good'">
          {{ draft.error ? `${draft.error}（${rule.project}）` : `儲存後：${ruleLabel(rule)}` }}
        </p>
      </template>
      <template v-else>
        <p v-if="savedIssue" class="warn">{{ savedIssue }}</p>
        <p v-else-if="me.project_preview && (saved.mode !== 'exact' || saved.project !== me.project_preview)">依上次清單會選：<b>{{ me.project_preview }}</b></p>
        <p v-if="previous" class="warn">清單已變動，原本會選「{{ previous }}」。</p>
        <p v-else-if="saved.mode === 'first'" class="warn">人事系統換順序時，簽到計畫也會跟著換。</p>
        <div v-if="single && !fixed(rows[0])" class="spread quick-fix">
          <b v-if="!me.project_preview">清單上只有：{{ rows[0].name }}</b>
          <small>固定全名後，改名就不簽到。</small>
          <button type="button" class="compact" :disabled="locked" @click="$emit('fix', rows[0].name)">固定這個計畫</button>
        </div>
      </template>
    </div>
    <fieldset v-if="rows.length && !single" :disabled="locked" aria-describedby="fixed-hint">
      <legend>固定一個計畫</legend>
      <p class="hint" id="fixed-hint">依人事系統排序，固定後只認全名。</p>
      <label v-for="(row, i) in rows" :key="`${i}:${row.name}`" class="choice" :class="{ selected: fixed(row) }">
        <input type="radio" name="fixed-project" :checked="fixed(row)" :disabled="row.duplicate || row.tooLong"
          @change="rule = { mode: 'exact', project: row.name }; rulesOpen = false" />
        <span class="time" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
        <span class="grow">{{ row.name }}
          <small v-if="row.duplicate" class="warn">同名，無法區分</small>
          <small v-else-if="row.tooLong" class="warn">超過 500 字，請用關鍵字</small>
        </span>
      </label>
    </fieldset>
    <details :open="rulesOpen" @toggle="rulesOpen = $event.target.open">
      <summary><Icon class="chevron" name="chevron" :size="16" />自動選擇與關鍵字</summary>
      <fieldset :disabled="locked">
        <legend class="sr-only">自動選擇規則</legend>
        <label class="choice" :class="{ selected: rule.mode === 'auto' }">
          <input type="radio" name="project-rule" :checked="rule.mode === 'auto'" @change="rule = { mode: 'auto', project: '' }" />
          <span>只有一個才自動選<small>唯一的計畫換了也會跟著換。有多個就不簽到。</small></span>
        </label>
        <label class="choice" :class="{ selected: rule.mode === 'keyword' }">
          <input type="radio" name="project-rule" :checked="rule.mode === 'keyword'" @change="rule = { mode: 'keyword', project: keyword }" />
          <span>依關鍵字選擇<small id="keyword-hint">忽略空白，只有一個名稱符合才簽到。</small></span>
        </label>
        <label v-if="rule.mode === 'keyword'" class="keyword">計畫關鍵字
          <input v-model.trim="keyword" required maxlength="500" :aria-invalid="draft?.invalid || undefined"
            :aria-describedby="draft ? 'keyword-hint project-draft' : 'keyword-hint'" />
        </label>
        <label class="choice" :class="{ selected: rule.mode === 'first' }">
          <input type="radio" name="project-rule" :checked="rule.mode === 'first'" :disabled="rows[0]?.duplicate"
            @change="rule = { mode: 'first', project: '' }" />
          <span>每次選第一個
            <small class="warn">{{ rows[0]?.duplicate ? '第一個計畫有同名項目，無法選擇。' : '跟著人事系統排序，順序改變就可能換計畫。' }}</small>
          </span>
        </label>
      </fieldset>
    </details>
    <p v-if="draft && rule.mode !== 'exact'" id="project-draft" class="ticket" :class="draft.name ? 'good' : 'warn'" role="status">
      {{ draft.invalid ? '尚未儲存' : '儲存後' }}：{{ ruleLabel(rule) }}
      <span v-if="draft.error">{{ draft.error }}</span>
      <span v-else>依上次清單會選：{{ draft.name }}</span>
    </p>
    <p v-if="me.open_projects?.length" class="hint">已簽到的班次仍用原計畫簽退：{{ me.open_projects.join('、') }}。</p>
    <p v-else-if="!portal" class="hint">已簽到的班次仍用原計畫簽退。</p>
  </div>
</template>

<style scoped>
.ticket {
  display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px; padding: 12px 14px;
  border-left: 3px solid var(--arc); background: linear-gradient(105deg, var(--lavender), var(--tint)), var(--well);
  border-radius: 4px 12px 12px 4px; font-size: .9375rem;
}
.ticket .actions { color: var(--violet); font-size: .875rem; gap: 6px; }
.ticket#project-draft { border-color: currentColor; background: var(--well); }
.quick-fix { margin-top: 6px; padding-top: 10px; border-top: 1px dashed var(--control); }
legend { margin-bottom: 4px; }
.choice {
  display: flex; align-items: center; gap: 10px; min-height: 48px; margin-top: 6px; padding: 10px 12px;
  background: var(--well); border: 1px solid var(--hair); border-radius: 11px;
}
label.choice { cursor: pointer; }
.choice .time { font-size: .8125rem; color: var(--muted); }
.choice small { display: block; margin-top: 2px; }
.choice.selected { background: var(--lavender); border-color: var(--violet); }
.choice:has(:disabled) { cursor: not-allowed; }
.choice:has(:focus-visible) { outline: 2px solid var(--violet); outline-offset: 2px; }
input[type="radio"] { flex: none; width: 20px; height: 20px; min-height: 20px; margin: 0; accent-color: var(--violet); }
.keyword { margin: 10px 0 14px; }
@media (hover: hover) {
  label.choice:hover:has(:enabled) { border-color: var(--violet); }
}
</style>

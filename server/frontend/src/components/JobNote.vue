<script setup>
import { computed } from 'vue'
import { advice, cause, projectRule, result } from '../jobs'
import { isPunch, stamp } from '../store'

const props = defineProps({ job: Object, detail: Boolean, testing: Boolean, summary: Boolean })
const tip = computed(() => advice(props.job))
const showTip = computed(() => result(props.job).problem && !(props.testing && tip.value[1] === 'portal'))
const timeLabel = computed(() => {
  if (props.job.status === 'skipped') return '處理'
  if (props.job.action === 'inspect') return '查詢時間'
  return '結束'
})
</script>

<template>
  <div class="job-note">
    <p v-if="detail && job.resolved_project" class="job-plan">
      <Icon name="work" :size="16" /><b>{{ job.resolved_project }}</b>
    </p>
    <p v-else-if="detail && (job.project_mode || isPunch(job.action) || job.action === 'inspect')">
      <template v-if="job.project_mode">{{ ['skipped', 'capped'].includes(job.status) ? '預定計畫' : '未確認計畫' }} · </template>{{ projectRule(job) }}
    </p>
    <p v-if="detail && job.action === 'signin' && job.content">
      {{ job.status === 'success' ? '工作內容' : '預定內容' }}：{{ job.content }}
    </p>
    <p v-if="detail && job.message">{{ job.message }}</p>
    <p v-else-if="detail && showTip">{{ cause(job) }}</p>
    <p v-if="showTip">{{ tip[0] }}</p>
    <small v-if="detail && job.finished_at">
      {{ timeLabel }}：{{ stamp(job.finished_at) }}
      <template v-if="job.attempts > 1"> · 嘗試 {{ job.attempts }} 次</template>
    </small>
    <small v-else-if="detail && job.action === 'inspect' && job.due_at">發起查詢：{{ stamp(job.due_at) }}</small>
    <div v-if="!summary && (job.screenshot || (showTip && tip[1]))" class="actions">
      <a v-if="showTip && tip[1]" :href="`#settings/${tip[1]}`">{{ tip[1] === 'portal' ? '更新登入資料' : '打卡設定' }}<Icon name="chevron" :size="15" /></a>
      <a v-if="job.screenshot" :href="`/api/jobs/${job.id}/screenshot`" target="_blank" rel="noopener">查看截圖<Icon name="link" :size="15" /></a>
    </div>
  </div>
</template>

<style scoped>
.job-plan { display: flex; gap: 7px; align-items: flex-start; color: var(--ink); font-size: .9375rem; }
.job-plan .icon { color: var(--violet); margin-top: 4px; }
</style>

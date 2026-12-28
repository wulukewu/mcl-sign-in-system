<script setup>
import { computed } from 'vue'
import { advice, result } from '../jobs'
import { stamp } from '../store'

const props = defineProps({ job: Object, detail: Boolean, testing: Boolean, summary: Boolean })
const tip = computed(() => advice(props.job))
const showTip = computed(() => result(props.job).problem && !(props.testing && tip.value[1] === 'portal'))
</script>

<template>
  <div class="job-note">
    <p v-if="detail && job.message">{{ job.message }}</p>
    <p v-if="showTip">{{ tip[0] }}</p>
    <small v-if="detail && job.finished_at">
      {{ job.status === 'skipped' ? '處理' : '結束' }}：{{ stamp(job.finished_at) }}
      <template v-if="job.attempts > 1"> · 嘗試 {{ job.attempts }} 次</template>
    </small>
    <div v-if="!summary && (job.screenshot || (showTip && tip[1]))" class="actions">
      <a v-if="showTip && tip[1]" :href="`#settings/${tip[1]}`">{{ tip[1] === 'portal' ? '更新登入資料' : '打卡設定' }}<Icon name="chevron" :size="15" /></a>
      <a v-if="job.screenshot" :href="`/api/jobs/${job.id}/screenshot`" target="_blank" rel="noopener">查看截圖<Icon name="link" :size="15" /></a>
    </div>
  </div>
</template>

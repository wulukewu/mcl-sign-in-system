<script setup>
import { computed } from 'vue'
import { result } from '../jobs'

const props = defineProps({ job: { type: Object, required: true } })
const state = computed(() => result(props.job))
</script>

<template>
  <span class="status" :class="state.tone">
    <Icon :name="state.icon" :size="16" :class="{ spin: job.status === 'running' }" />{{ state.label }}
  </span>
</template>

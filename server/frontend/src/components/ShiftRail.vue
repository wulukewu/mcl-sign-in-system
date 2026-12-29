<script setup>
import { computed } from 'vue'
import { minutes } from '../store'

const props = defineProps({ start: String, end: String, preview: Boolean })
const day = 24 * 60
const range = computed(() => {
  if (!props.start || !props.end) return null
  const start = minutes(props.start)
  const length = minutes(props.end) - start
  return length > 0 ? { transform: `translateX(${start / day * 100}%) scaleX(${length / day})` } : null
})
</script>

<template>
  <div class="shift-rail" :class="{ preview }" aria-hidden="true">
    <div class="track"><i v-if="range" :style="range"></i></div>
    <div v-if="preview" class="ticks time"><span v-for="n in ['00','06','12','18','24']" :key="n">{{ n }}</span></div>
  </div>
</template>

<style scoped>
.track {
  position: relative;
  overflow: hidden;
  height: 14px;
  border-radius: 4px;
  background:
    repeating-linear-gradient(to right, var(--control) 0 1px, transparent 1px 25%),
    repeating-linear-gradient(to right, var(--hair) 0 1px, transparent 1px calc(100% / 24)),
    var(--well);
  box-shadow: inset -1px 0 var(--control);
}
i {
  position: absolute;
  inset: 0;
  transform-origin: left;
  background: linear-gradient(100deg, var(--start-color, var(--arc)), var(--end-color, var(--violet)));
}
.preview .track { height: 9px; }
.ticks {
  display: grid; grid-template-columns: 1fr repeat(3, 2fr) 1fr; text-align: center;
  margin-top: 3px; font-size: .75rem; color: var(--muted);
}
.ticks span:first-child { text-align: left; }
.ticks span:last-child { text-align: right; }
@media (prefers-reduced-motion: no-preference) {
  .preview i { transition: transform var(--settle); }
}
</style>

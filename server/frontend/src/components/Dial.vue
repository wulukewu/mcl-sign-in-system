<script setup>
import { computed } from 'vue'
import { clock, minutes, store } from '../store'

const props = defineProps({ local: Boolean, spans: { type: Array, default: () => [] } })
const time = computed(() => clock(store.now))
const zone = computed(() => props.local ? '裝置時間' : store.me.tz === 'Asia/Taipei' ? '臺北時間' : '伺服器時間')
const description = computed(() => [zone.value, time.value, ...props.spans.map(s => `${s.start} 到 ${s.end}`)].join('，'))

// Midnight is at the top. Each degree is four minutes.
const angle = time => minutes(time) / 4
function position(degree, radius) {
  const radians = degree * Math.PI / 180
  return [radius * Math.sin(radians), -radius * Math.cos(radians)]
}
function arc(start, end, radius) {
  return `M${position(start, radius)} A${radius} ${radius} 0 ${end - start > 180 ? 1 : 0} 1 ${position(end, radius)}`
}
</script>

<template>
  <div class="dial" role="img" :aria-label="description">
    <svg viewBox="-150 -150 300 300" aria-hidden="true" fill="none">
      <circle r="146" stroke="currentColor" opacity=".14" />
      <circle r="139" stroke="currentColor" opacity=".35" stroke-dasharray="1 8.1" stroke-width="2" />
      <g stroke="currentColor" stroke-linecap="round">
        <path v-for="i in 96" :key="i" :transform="`rotate(${i * 3.75})`"
          :d="i % 4 ? 'M0 -123v6' : 'M0 -129v12'" :opacity="i % 4 ? .52 : 1" :stroke-width="i % 4 ? 1.4 : 2.2" />
      </g>
      <circle r="102" stroke="var(--track)" stroke-width="14" />
      <circle r="102" stroke="currentColor" stroke-dasharray="1 4.34" opacity=".25" stroke-width="13" />
      <path v-if="local" :d="arc(0, angle(time), 102)" stroke="var(--arc)" stroke-width="14" />
      <path v-if="local" :d="arc(0, angle(time), 91)" stroke="var(--arc)" stroke-width="1.5" />
      <g v-for="(span, i) in spans" :key="i" stroke="var(--arc)">
        <path :d="arc(angle(span.start),angle(span.end),102)" stroke-width="14" />
        <path :d="arc(angle(span.start),angle(span.end),91)" stroke-width="2" opacity=".68" />
        <circle v-for="t in [span.start,span.end]" :key="t" :transform="`rotate(${angle(t)})`"
          cy="-102" r="5" fill="var(--surface)" stroke-width="3" />
      </g>
      <circle r="85" stroke="currentColor" opacity=".25" />
      <g v-for="n in [0,6,12,18]" :key="n" class="numeral" :transform="`translate(${position(n * 15, 73)})`">
        <text text-anchor="middle" y="5" fill="currentColor" font-size="16" class="time">{{ String(n).padStart(2, '0') }}</text>
      </g>
      <g :transform="`rotate(${angle(time)})`">
        <path d="M-6-139H6L0-130Z" fill="var(--green)" />
        <path d="M0-127v38" stroke="var(--green)" stroke-width="2.5" />
        <circle cy="-102" r="13" fill="var(--green)" opacity=".23" />
        <circle cy="-102" r="7" fill="var(--lime)" stroke="#233a23" stroke-width="2.5" />
      </g>
      <text text-anchor="middle" y="6" class="time digits" font-size="40" letter-spacing="-2" font-weight="700" fill="var(--ink)">{{ time }}</text>
      <text text-anchor="middle" y="36" class="zone" font-size="16" letter-spacing="2" fill="currentColor">{{ zone }}</text>
    </svg>
  </div>
</template>

<style>
.dial {
  color: var(--muted);
  aspect-ratio: 1;
  position: relative;
  background: radial-gradient(circle, var(--surface) 0%, transparent 68%);
}
.dial svg { width: 100%; display: block; overflow: visible; }
.dial::before, .dial::after {
  content: "";
  position: absolute;
  inset: -13%;
  border-radius: 50%;
  border: 1px solid var(--hair);
  pointer-events: none;
}
.dial::after { inset: -26%; border-style: dashed; opacity: .7; }
@media (max-width: 620px) {
  .dial .numeral { display: none; }
  .dial .zone { font-size: 21px; }
  .dial .digits { font-size: 48px; }
}
@media (max-width: 700px) {
  .poster .numeral { display: none; }
}
</style>

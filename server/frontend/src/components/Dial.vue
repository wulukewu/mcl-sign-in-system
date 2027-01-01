<script setup>
import { computed, useId } from 'vue'
import { clock, minutes, store, WEEKDAYS } from '../store'

const props = defineProps({ local: Boolean, spans: { type: Array, default: () => [] } })
const band = useId()
const time = computed(() => clock(store.now))
const zone = computed(() => props.local ? '裝置時間' : store.me.tz === 'Asia/Taipei' ? '臺北時間' : '伺服器時間')
const date = computed(() => {
  const now = new Date(store.now * 1000)
  return `${now.getMonth() + 1}/${now.getDate()} ${WEEKDAYS[(now.getDay() + 6) % 7]}`
})
const description = computed(() => [
  zone.value, props.local ? date.value : '24 小時制', time.value,
  ...props.spans.map(s => `排班 ${s.start} 到 ${s.end}`),
].join('，'))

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
      <defs>
        <linearGradient :id="band" x1="-100" x2="100" y1="-100" y2="100" gradientUnits="userSpaceOnUse">
          <stop stop-color="var(--violet)" />
          <stop offset="1" stop-color="var(--arc)" />
        </linearGradient>
      </defs>
      <circle r="147" stroke="currentColor" opacity=".18" />
      <g v-for="n in [0,6,12,18]" :key="n" class="numeral" :transform="`translate(${position(n * 15, 135)})`">
        <text text-anchor="middle" y="5" fill="currentColor" font-size="15" class="time">{{ String(n).padStart(2, '0') }}</text>
      </g>
      <g stroke="currentColor" stroke-linecap="round" v-once>
        <path v-for="i in 96" :key="i" :transform="`rotate(${i * 3.75})`"
          :d="i % 4 ? 'M0 -118v5' : 'M0 -123v10'" :opacity="i % 4 ? .5 : 1" :stroke-width="i % 4 ? 1.5 : 2.5" />
      </g>
      <circle r="100" stroke="var(--track)" stroke-width="13" />
      <circle r="100" stroke="currentColor" pathLength="192" stroke-dasharray=".3 .7" opacity=".22" stroke-width="13" />
      <path v-if="local" class="day-progress" :d="arc(0, angle(time), 100)" :stroke="`url(#${band})`" stroke-width="13" pathLength="1" />
      <g v-for="(span, i) in spans" :key="i">
        <path :d="arc(angle(span.start),angle(span.end),100)" :stroke="`url(#${band})`" stroke-width="13" />
        <path :d="arc(angle(span.start),angle(span.end),89)" stroke="var(--arc)" stroke-width="2.5" />
        <circle v-for="t in [span.start,span.end]" :key="t" :transform="`rotate(${angle(t)})`"
          cy="-100" r="5" fill="var(--surface)" stroke="var(--arc)" stroke-width="3" />
      </g>
      <circle r="84" stroke="currentColor" opacity=".24" />
      <g :transform="`rotate(${angle(time)})`">
        <path d="M-6-123H6L0-114Z" fill="var(--green)" />
        <path d="M0-117v34" stroke="var(--green)" stroke-width="2.5" />
        <circle cy="-100" r="14" fill="var(--green)" opacity=".22" />
        <circle cy="-100" r="8" fill="var(--lime)" stroke="#223227" stroke-width="2.5" />
        <circle cy="-100" r="2.5" fill="#223227" />
      </g>
      <g text-anchor="middle">
        <text v-if="local" y="-36" class="stamp" font-size="16" fill="var(--violet)">{{ date }}</text>
        <g v-else class="stamp" fill="var(--violet)">
          <path d="M-38-42h14m48 0h14" stroke="var(--arc)" stroke-width="2" />
          <text y="-37" class="time" font-size="15" letter-spacing="1">24H</text>
        </g>
        <g class="readout">
          <text y="14" class="time digits" font-size="47" letter-spacing="-2.5" font-weight="700" fill="var(--ink)">{{ time }}</text>
          <text y="43" class="zone" font-size="16" letter-spacing="2" fill="currentColor">{{ zone }}</text>
        </g>
      </g>
    </svg>
  </div>
</template>

<style>
.dial {
  color: var(--muted);
  aspect-ratio: 1;
  position: relative;
  border-radius: 50%;
  background: radial-gradient(circle, var(--surface) 12%, color-mix(in srgb, var(--surface) 76%, transparent) 40%, transparent 74%);
}
.dial svg { width: 100%; display: block; overflow: visible; }
.dial::before, .dial::after {
  content: "";
  position: absolute;
  inset: -8%;
  border-radius: 50%;
  border: 1px solid var(--hair);
  pointer-events: none;
}
.dial::after { inset: -20%; border-style: dashed; opacity: .65; }
@media (prefers-reduced-motion: no-preference) {
  .day-progress { stroke-dasharray: 1; animation: trace 280ms var(--ease-out); }
  @keyframes trace { from { stroke-dashoffset: 1; } }
}
@media (max-width: 620px) {
  .dial .numeral, .dial .stamp { display: none; }
  .dial .readout { transform: translateY(-12px); }
  .dial .zone { font-size: 23px; }
  .dial .digits { font-size: 53px; }
}
@media (max-width: 700px) {
  .poster .numeral, .poster .stamp { display: none; }
}
</style>

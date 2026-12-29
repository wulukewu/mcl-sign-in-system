<script setup>
import { ref, watch } from 'vue'
import { store } from '../store'
import { canSchedule } from '../projects'
import Portal from '../components/Portal.vue'
import ShiftForm from '../components/ShiftForm.vue'
import Notifications from '../components/Notifications.vue'

const props = defineProps({ section: String })
const steps = ['登入與計畫', '排班', '通知']
const step = ref(0)
// Validate a deep link once, not on each poll while someone is editing a shift.
watch(() => props.section, section => {
  if (section === 'schedule' && canSchedule(store.me)) step.value = 1
  else if (section === 'notify' && store.schedule.shifts.length && store.me.cred_mode && !store.me.cred_error) step.value = 2
  else {
    step.value = 0
    if (section) location.replace('#setup')
  }
}, { immediate: true })
function proceed() {
  location.hash = '#setup/notify'
}
function finish() {
  location.hash = '#home'
}
</script>

<template>
  <div class="setup stack">
    <div class="spread"><h1>首次設定</h1><a href="#home" class="muted">稍後完成</a></div>
    <ol class="steps" aria-label="設定進度">
      <li v-for="(name, i) in steps" :key="name" :aria-current="step === i ? 'step' : undefined" :class="{ passed: i < step }">
        <span><Icon v-if="i < step" name="check" :size="16" /><template v-else>{{ i + 1 }}</template></span>{{ name }}
      </li>
    </ol>
    <div :key="step" class="surface pad stack">
      <Portal v-if="step === 0" setup />
      <template v-else-if="step === 1">
        <div class="spread"><h2>加入班次</h2><a href="#setup">更改預設計畫</a></div>
        <ShiftForm setup @saved="proceed" />
        <a v-if="store.schedule.shifts.length" href="#setup/notify">沿用目前班表，前往通知設定<Icon name="right" /></a>
      </template>
      <Notifications v-else setup @done="finish" />
    </div>
  </div>
</template>

<style scoped>
.setup { width: min(100%, 610px); margin-inline: auto; container-type: inline-size; }
.steps { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.steps li { display: flex; gap: 9px; align-items: center; font-size: .9375rem; white-space: nowrap; color: var(--muted); }
.steps li:not(:last-child) { flex: 1; }
.steps li:not(:last-child)::after { content: ""; height: 1px; background: var(--hair); flex: 1; }
.steps span { width: 30px; height: 30px; display: grid; place-items: center; font: bold .875rem var(--mono); border: 1px solid var(--control); border-radius: 50%; }
.steps [aria-current] { color: var(--ink); font-weight: 700; }
.steps [aria-current] span { background: var(--lime); color: #182507; border-color: #8dbd40; }
.steps li.passed { color: var(--green); }
.steps li.passed::after { background: var(--green); }
@media (prefers-reduced-motion: no-preference) {
  .steps span, .steps li::after { transition: background-color var(--settle); }
}
@media (max-width: 450px) {
  .steps, .steps li { gap: 6px; }
  .steps li { font-size: .875rem; }
  .steps span { width: 25px; height: 25px; }
}
@container (max-width: 14rem) {
  .steps { display: grid; grid-template-columns: 2fr 1fr 1fr; align-items: start; }
  .steps li { flex-direction: column; text-align: center; white-space: normal; text-wrap: balance; }
  .steps li::after { display: none; }
  .steps span { width: 1.25rem; height: 1.25rem; }
}
</style>

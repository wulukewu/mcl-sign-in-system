<script setup>
import { computed } from 'vue'
import { store } from '../store'
import Portal from '../components/Portal.vue'
import ShiftForm from '../components/ShiftForm.vue'
import Notifications from '../components/Notifications.vue'

const props = defineProps({ section: String })
const steps = ['測試登入', '排班', '通知']
const step = computed(() => {
  if (store.me.cred_error || !store.me.cred_mode) return 0
  if (props.section === 'notify' && store.schedule.shifts.length) return 2
  return props.section === 'schedule' ? 1 : 0
})
function proceed() {
  location.hash = '#setup/notify'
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
    <div class="surface pad stack">
      <Portal v-if="step === 0" setup />
      <template v-else-if="step === 1">
        <h2>加入班次</h2>
        <ShiftForm setup @saved="proceed" />
        <a v-if="store.schedule.shifts.length" href="#setup/notify">沿用目前班表，前往通知設定<Icon name="right" /></a>
      </template>
      <template v-else>
        <Notifications setup />
        <a class="button primary" href="#home">{{ store.me.has_webhook || store.me.has_discord ? '完成設定' : '暫不設定通知' }}，前往總覽<Icon name="right" /></a>
      </template>
    </div>
  </div>
</template>

<style>
.setup { width: min(100%, 610px); margin-inline: auto; }
.steps { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }
.steps li { display: flex; gap: 9px; align-items: center; font-size: .9375rem; white-space: nowrap; color: var(--muted); }
.steps li:not(:last-child) { flex: 1; }
.steps li:not(:last-child)::after { content: ""; height: 1px; background: var(--hair); flex: 1; }
.steps span { width: 30px; height: 30px; display: grid; place-items: center; font: bold .875rem var(--mono); border: 1px solid var(--control); border-radius: 50%; }
.steps [aria-current] { color: var(--ink); font-weight: 700; }
.steps [aria-current] span { background: var(--lime); color: #182507; border-color: #8dbd40; }
.steps li.passed { color: var(--green); }
@media (max-width: 450px) {
  .steps, .steps li { gap: 6px; }
  .steps li { font-size: .875rem; }
  .steps span { width: 25px; height: 25px; }
}
</style>

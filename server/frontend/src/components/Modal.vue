<script setup>
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'

defineProps({ title: String, busy: Boolean, confirm: Boolean, pinned: Boolean })
defineEmits(['close'])
const modal = ref(null)
const id = useId()
let opener
onMounted(() => {
  opener = document.activeElement
  modal.value.showModal()
})
onBeforeUnmount(() => {
  modal.value.close()
  if (opener?.isConnected) opener.focus({ preventScroll: true })
})
</script>

<template>
  <Teleport to="body">
    <dialog ref="modal" :class="{ pinned: pinned || $slots.footer }" :aria-labelledby="id" :aria-describedby="confirm ? `${id}-text` : undefined"
      @cancel.prevent="!busy && $emit('close')">
      <div class="spread">
        <h2 :id="id">{{ title }}</h2>
        <button v-if="!confirm" class="bare square" aria-label="關閉" :disabled="busy" @click="$emit('close')"><Icon name="cross" /></button>
      </div>
      <div :id="`${id}-text`" class="stack" :class="{ 'modal-scroll': $slots.footer }"
        :tabindex="$slots.footer ? 0 : undefined"><slot /></div>
      <slot name="footer" />
    </dialog>
  </Teleport>
</template>

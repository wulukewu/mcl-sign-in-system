<script setup>
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'

defineProps({ title: String, busy: Boolean, confirm: Boolean })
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
    <dialog ref="modal" :aria-labelledby="id" :aria-describedby="confirm ? `${id}-text` : undefined"
      @cancel.prevent="!busy && $emit('close')">
      <div class="spread">
        <h2 :id="id">{{ title }}</h2>
        <button v-if="!confirm" class="bare square" aria-label="關閉" :disabled="busy" @click="$emit('close')"><Icon name="cross" /></button>
      </div>
      <div :id="`${id}-text`" class="stack"><slot /></div>
    </dialog>
  </Teleport>
</template>

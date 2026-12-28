<script setup>
import { reactive } from 'vue'
import { change, store } from '../store'
import { useTask } from '../useTask'
import Modal from './Modal.vue'

const emit = defineEmits(['close'])
const off = reactive({ start: store.me.today, end: store.me.today, note: '' })
const { busy, error, run } = useTask()

function save() {
  run(async () => {
    await change('POST', '/days-off', off, '已加入請假日')
    emit('close')
  })
}
</script>

<template>
  <Modal title="新增請假日" :busy="busy" @close="emit('close')">
    <form class="stack" @submit.prevent="save">
      <div class="pair">
        <label>開始日期<input v-model="off.start" type="date" required :min="store.me.today" @change="off.end < off.start && (off.end = off.start)" /></label>
        <label>結束日期<input v-model="off.end" type="date" required :min="off.start" /></label>
      </div>
      <label>備註（選填）<input v-model.trim="off.note" maxlength="50" /></label>
      <p class="hint">請假日不安排新班。已簽到或執行中的班次，仍可能自動簽退。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions end">
        <button type="button" :disabled="busy" @click="emit('close')">取消</button>
        <button class="primary" :disabled="busy">{{ busy ? '儲存中…' : '加入請假日' }}</button>
      </div>
    </form>
  </Modal>
</template>

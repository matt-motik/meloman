<script setup lang="ts">
import { computed } from 'vue'

import { answerConfirm, confirmState } from '@/composables/useConfirm'
import Btn from './Btn.vue'
import Modal from './Modal.vue'

// Закрыть окно (Esc, клик по фону, крестик) — то же, что нажать «Отмена»
const open = computed({
  get: () => confirmState.open,
  set: (value) => {
    if (!value) answerConfirm(false)
  },
})
</script>

<template>
  <Modal v-model="open" :title="confirmState.options.title" width="max-w-md">
    <p v-if="confirmState.options.text" class="text-sm leading-relaxed text-sub">
      {{ confirmState.options.text }}
    </p>
    <template #footer>
      <Btn @click="answerConfirm(false)">Отмена</Btn>
      <Btn
        :variant="confirmState.options.danger ? 'danger' : 'primary'"
        @click="answerConfirm(true)"
      >
        {{ confirmState.options.confirmLabel ?? 'Подтвердить' }}
      </Btn>
    </template>
  </Modal>
</template>

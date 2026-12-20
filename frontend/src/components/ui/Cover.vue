<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import Logo from './Logo.vue'
import Modal from './Modal.vue'

// src — ссылка на картинку (thumb_url, cover_url или preview_url), full — крупнее для окна.
// Без ссылки или если картинка не загрузилась — заглушка с логотипом.
const props = defineProps<{
  src?: string | null
  full?: string | null
  alt?: string
  zoomable?: boolean
}>()

const failed = ref(false)
const viewing = ref(false)
watch(
  () => props.src,
  () => (failed.value = false),
)

const shown = computed(() => !!props.src && !failed.value)
const clickable = computed(() => props.zoomable && shown.value)
</script>

<template>
  <component
    :is="clickable ? 'button' : 'div'"
    :type="clickable ? 'button' : undefined"
    :aria-label="clickable ? 'Показать обложку крупно' : undefined"
    :class="[
      'relative block aspect-square w-full overflow-hidden rounded-md border border-line bg-soft',
      clickable && 'cursor-zoom-in',
    ]"
    @click="clickable && (viewing = true)"
  >
    <img
      v-if="shown"
      :src="src!"
      :alt="alt ?? ''"
      loading="lazy"
      decoding="async"
      class="h-full w-full object-cover"
      @error="failed = true"
    />
    <span v-else class="flex h-full w-full items-center justify-center opacity-40">
      <Logo :size="40" />
    </span>
    <Modal v-if="clickable" v-model="viewing" :title="alt || 'Обложка'" width="max-w-3xl">
      <img
        :src="full ?? src!"
        :alt="alt ?? ''"
        class="mx-auto max-h-[65dvh] rounded-md object-contain"
      />
    </Modal>
  </component>
</template>

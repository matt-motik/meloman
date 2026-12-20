<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'

import Btn from './Btn.vue'

// Поля ответа API: count, next и previous; номер страницы живёт в адресе (?page=2)
const props = withDefaults(
  defineProps<{
    count: number
    next: string | null
    previous: string | null
    pageSize?: number
  }>(),
  { pageSize: 50 },
)

const route = useRoute()
const router = useRouter()

const page = computed(() => Math.max(1, Number(route.query.page) || 1))
const pages = computed(() => Math.max(1, Math.ceil(props.count / props.pageSize)))

function go(target: number) {
  const query = { ...route.query, page: target > 1 ? String(target) : undefined }
  router.push({ query })
}
</script>

<template>
  <nav v-if="pages > 1" class="flex items-center justify-center gap-3 py-4" aria-label="Страницы">
    <Btn
      size="sm"
      :icon="ChevronLeft"
      :disabled="!previous"
      aria-label="Назад"
      @click="go(page - 1)"
    />
    <span class="font-mono text-[12.5px] text-sub">{{ page }} из {{ pages }}</span>
    <Btn
      size="sm"
      :icon="ChevronRight"
      :disabled="!next"
      aria-label="Вперёд"
      @click="go(page + 1)"
    />
  </nav>
</template>

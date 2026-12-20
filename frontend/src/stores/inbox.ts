import { ref } from 'vue'
import { defineStore } from 'pinia'

import { api } from '@/api/client'
import type { components } from '@/api/schema'

type CandidatePage = components['schemas']['PaginatedCandidateList']

export const useInboxStore = defineStore('inbox', () => {
  // Сколько кандидатов ждёт проверки: счётчик у вкладки «Входящие»
  const ready = ref(0)

  async function refreshReady() {
    try {
      const page = await api.get<CandidatePage>('candidates', { status: 'ready', page_size: 1 })
      ready.value = page.count
    } catch {
      // Счётчик не критичен: ошибка запроса не должна пугать уведомлением
    }
  }

  return { ready, refreshReady }
})

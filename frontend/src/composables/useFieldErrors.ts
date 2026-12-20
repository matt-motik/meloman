import { ref } from 'vue'

import { ApiError } from '@/api/client'
import { useToastsStore } from '@/stores/toasts'

/** Ошибки полей формы: ответ 400 с полями показывается под ними, остальное — уведомлением. */
export function useFieldErrors() {
  const toasts = useToastsStore()
  const errors = ref<Record<string, string[]>>({})

  function clear() {
    errors.value = {}
  }

  function fail(error: unknown) {
    if (error instanceof ApiError && error.status === 400 && Object.keys(error.fields).length) {
      errors.value = error.fields
    } else {
      toasts.apiError(error)
    }
  }

  return { errors, clear, fail }
}

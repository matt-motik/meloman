import { ref } from 'vue'
import { defineStore } from 'pinia'

import { ApiError } from '@/api/client'

export interface Toast {
  id: number
  kind: 'ok' | 'err' | 'info'
  text: string
}

export const useToastsStore = defineStore('toasts', () => {
  const items = ref<Toast[]>([])
  let lastId = 0

  function drop(id: number) {
    items.value = items.value.filter((toast) => toast.id !== id)
  }

  function show(kind: Toast['kind'], text: string) {
    const id = ++lastId
    items.value.push({ id, kind, text })
    // Ошибку читают дольше, чем «Готово»
    window.setTimeout(() => drop(id), kind === 'err' ? 8000 : 4500)
  }

  const ok = (text: string) => show('ok', text)
  const err = (text: string) => show('err', text)
  const info = (text: string) => show('info', text)

  /**
   * Показывает ошибку API. Бэкенд пишет `detail` по-русски и объясняет причину
   * (например, кто занял кандидата), поэтому для 403 и 409 берётся он.
   * Исключение — 401: это английский текст simplejwt.
   */
  function apiError(error: unknown, fallback = 'Не удалось выполнить действие') {
    if (!(error instanceof ApiError)) return err(fallback)
    err(error.status === 401 ? 'Сессия истекла, войдите заново' : error.detail)
  }

  return { items, drop, ok, err, info, apiError }
})

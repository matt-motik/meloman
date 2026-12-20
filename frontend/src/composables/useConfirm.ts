import { reactive } from 'vue'

export interface ConfirmOptions {
  title: string
  text?: string
  confirmLabel?: string
  // Опасное действие: кнопка красная
  danger?: boolean
}

// Одно окно на всё приложение: его рисует ConfirmDialog в App.vue
export const confirmState = reactive<{
  open: boolean
  options: ConfirmOptions
  resolve: ((answer: boolean) => void) | null
}>({ open: false, options: { title: '' }, resolve: null })

/** Спрашивает подтверждение: `if (await confirm({ title: 'Удалить?' })) …` */
export function confirm(options: ConfirmOptions): Promise<boolean> {
  confirmState.resolve?.(false)
  confirmState.options = options
  confirmState.open = true
  return new Promise((resolve) => {
    confirmState.resolve = resolve
  })
}

export function answerConfirm(answer: boolean) {
  confirmState.open = false
  confirmState.resolve?.(answer)
  confirmState.resolve = null
}

export function useConfirm() {
  return { confirm }
}

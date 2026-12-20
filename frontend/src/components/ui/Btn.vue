<script setup lang="ts">
import { computed, useSlots, type Component } from 'vue'
import { RouterLink } from 'vue-router'
import { LoaderCircle } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    variant?: 'primary' | 'ink' | 'ghost' | 'danger' | 'subtle'
    size?: 'sm' | 'md' | 'lg'
    icon?: Component
    loading?: boolean
    block?: boolean
    disabled?: boolean
    type?: 'button' | 'submit' | 'reset'
    // Адрес внутри приложения (RouterLink) или обычная ссылка
    to?: string
    href?: string
  }>(),
  { variant: 'ghost', size: 'md', type: 'button' },
)

const tag = computed(() => (props.to ? RouterLink : props.href ? 'a' : 'button'))
const slots = useSlots()
const iconOnly = computed(() => !slots.default)

const variants = {
  primary: 'bg-brand text-white hover:bg-deep shadow-[0_8px_20px_-8px_rgba(255,85,0,0.6)]',
  ink: 'bg-ink text-card hover:bg-black',
  ghost: 'border border-line2 bg-card text-sub hover:border-faint hover:bg-soft',
  danger: 'border border-err/30 bg-card text-err-ink hover:border-err/60 hover:bg-err/10',
  subtle: 'text-mut hover:bg-line/60 hover:text-ink',
}
const sizes = {
  sm: ['h-8 px-3 text-[13px]', 'h-8 w-8'],
  md: ['h-10 px-4 text-sm', 'h-10 w-10'],
  lg: ['h-11 px-5 text-sm', 'h-11 w-11'],
}
</script>

<template>
  <component
    :is="tag"
    :to="to"
    :href="href"
    :type="tag === 'button' ? type : undefined"
    :disabled="tag === 'button' ? disabled || loading : undefined"
    :aria-busy="loading || undefined"
    :class="[
      'inline-flex items-center justify-center gap-2 rounded-md font-bold whitespace-nowrap transition-all duration-200 select-none active:scale-[0.97]',
      'disabled:pointer-events-none disabled:opacity-40',
      variants[variant],
      iconOnly ? sizes[size][1] : sizes[size][0],
      block && 'w-full',
    ]"
  >
    <LoaderCircle v-if="loading" :size="16" class="spin" />
    <component :is="icon" v-else-if="icon" :size="16" />
    <slot />
  </component>
</template>

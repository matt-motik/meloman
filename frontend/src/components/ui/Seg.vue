<script setup lang="ts" generic="T extends string | number">
defineProps<{ options: { value: T; label: string }[] }>()
const model = defineModel<T>({ required: true })
</script>

<template>
  <div class="inline-flex flex-wrap gap-0.5 rounded-lg border border-line2 bg-card p-[3px]">
    <button
      v-for="option in options"
      :key="option.value"
      type="button"
      :aria-pressed="model === option.value"
      :class="[
        'h-8 rounded-md px-3 text-[12.5px] font-bold transition-all duration-200',
        model === option.value ? 'bg-ink text-card shadow-sm' : 'text-sub hover:text-ink',
      ]"
      @click="model = option.value"
    >
      {{ option.label }}
    </button>
  </div>
</template>

<script setup lang="ts">
defineProps<{ label?: string; disabled?: boolean }>()
const model = defineModel<boolean>({ required: true })
</script>

<template>
  <button
    type="button"
    role="switch"
    :aria-checked="model"
    :disabled="disabled"
    class="group inline-flex items-center gap-2.5 disabled:pointer-events-none disabled:opacity-40"
    @click="model = !model"
  >
    <span
      :class="[
        'relative h-[22px] w-10 rounded-full transition-colors duration-200',
        model ? 'bg-brand' : 'bg-line2',
      ]"
    >
      <span
        :class="[
          'absolute top-[3px] h-4 w-4 rounded-full bg-white shadow transition-all duration-200',
          model ? 'left-[21px]' : 'left-[3px]',
        ]"
      />
    </span>
    <span v-if="label" class="text-sm text-sub transition-colors group-hover:text-ink">{{
      label
    }}</span>
  </button>
</template>

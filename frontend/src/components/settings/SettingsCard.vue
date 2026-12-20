<script setup lang="ts">
import Card from '@/components/ui/Card.vue'

defineProps<{ title: string }>()
</script>

<template>
  <Card class="flex flex-col gap-3 p-5">
    <h2 class="font-display text-[15px] font-semibold tracking-[0.08em] uppercase">{{ title }}</h2>
    <slot />
  </Card>
</template>

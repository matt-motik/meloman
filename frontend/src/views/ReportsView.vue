<script setup lang="ts">
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
</script>

<template>
  <PageHead kicker="Ошибки в коллекции" title="Сообщения об ошибках" />
  <EmptyState title="Экран в работе" text="Здесь появятся сообщения об ошибках." />
</template>

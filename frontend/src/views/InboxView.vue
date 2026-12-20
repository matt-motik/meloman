<script setup lang="ts">
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
</script>

<template>
  <PageHead kicker="Incoming" title="Входящие" />
  <EmptyState title="Экран в работе" text="Здесь появится очередь кандидатов на проверку." />
</template>

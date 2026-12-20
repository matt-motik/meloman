<script setup lang="ts">
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHead from '@/components/ui/PageHead.vue'
</script>

<template>
  <PageHead kicker="Только для владельца" title="Пользователи" />
  <EmptyState title="Экран в работе" text="Здесь появится список пользователей." />
</template>

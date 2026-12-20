<script setup lang="ts">
import type { components } from '@/api/schema'
import Badge from '@/components/ui/Badge.vue'
import { formatDateTime, plural } from '@/utils/format'

defineProps<{ user: components['schemas']['User']; active?: boolean }>()

const AVATARS = ['bg-ink', 'bg-brand', 'bg-info', 'bg-ok', 'bg-mut']
</script>

<template>
  <button
    type="button"
    :class="[
      'row-hl grid w-full items-center gap-x-3.5 gap-y-1.5 border-t border-line px-4 py-2.5 text-left md:grid-cols-[150px_minmax(0,1fr)_140px_110px] md:px-[18px]',
      active && 'bg-brand/[0.06]',
    ]"
  >
    <span class="flex min-w-0 items-center gap-2.5">
      <span
        aria-hidden="true"
        :class="[
          'flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-full text-[12px] font-extrabold text-white uppercase',
          user.is_active ? AVATARS[user.id % AVATARS.length] : 'bg-faint',
        ]"
      >
        {{ user.username.slice(0, 1) }}
      </span>
      <b class="truncate text-sm">{{ user.username }}</b>
    </span>
    <span class="flex flex-wrap items-center gap-1.5">
      <Badge v-for="role in user.roles" :key="role">{{ role }}</Badge>
      <span v-if="!user.roles.length" class="text-[12px] text-mut-ink">без ролей</span>
      <span v-if="user.extra_permissions?.length" class="text-[12px] font-semibold text-brand-ink">
        + {{ user.extra_permissions.length }}
        {{ plural(user.extra_permissions.length, ['право', 'права', 'прав']) }}
      </span>
    </span>
    <span class="font-mono text-[12.5px] text-sub">
      {{ user.last_login ? formatDateTime(user.last_login) : 'не входил' }}
    </span>
    <span :class="['text-[12.5px] font-bold', user.is_active ? 'text-ok-ink' : 'text-err-ink']">
      {{ user.is_active ? 'Активен' : 'Заблокирован' }}
    </span>
  </button>
</template>

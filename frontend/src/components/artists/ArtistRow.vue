<script setup lang="ts">
import { GitMerge, Pencil, Trash2 } from 'lucide-vue-next'
import { RouterLink } from 'vue-router'

import type { components } from '@/api/schema'
import Btn from '@/components/ui/Btn.vue'
import { useAuthStore } from '@/stores/auth'
import { plural } from '@/utils/format'

defineProps<{ artist: components['schemas']['Artist']; active?: boolean }>()
defineEmits<{ edit: []; merge: []; remove: [] }>()

const auth = useAuthStore()
</script>

<template>
  <div
    :class="[
      'row-hl grid items-center gap-x-3.5 gap-y-1 border-t border-line px-4 py-2 md:grid-cols-[minmax(0,1fr)_170px_80px_116px] md:px-[18px]',
      active && 'bg-brand/[0.06]',
    ]"
  >
    <div class="min-w-0">
      <RouterLink
        :to="{ path: '/library', query: { artist: artist.id } }"
        class="text-[14.5px] font-bold hover:text-brand-ink"
      >
        {{ artist.name }}
      </RouterLink>
      <span v-if="artist.disambiguation" class="ml-1 text-[12.5px] text-mut-ink">
        ({{ artist.disambiguation }})
      </span>
      <p class="text-[12px] text-mut-ink md:hidden">
        {{ artist.album_count }} {{ plural(artist.album_count, ['альбом', 'альбома', 'альбомов']) }}
      </p>
    </div>
    <span class="hidden truncate font-mono text-[12.5px] text-sub md:block">
      {{ artist.sort_name || artist.name }}
    </span>
    <span class="hidden font-mono text-[13px] md:block">{{ artist.album_count }}</span>
    <div class="flex justify-end gap-1">
      <Btn
        v-if="auth.can('catalog.change_artist')"
        size="sm"
        :icon="Pencil"
        title="Изменить"
        aria-label="Изменить"
        @click="$emit('edit')"
      />
      <Btn
        v-if="auth.can('catalog.merge_artist')"
        size="sm"
        :icon="GitMerge"
        title="Слить с другим"
        aria-label="Слить с другим"
        @click="$emit('merge')"
      />
      <Btn
        v-if="auth.can('catalog.delete_artist')"
        size="sm"
        variant="danger"
        :icon="Trash2"
        title="Удалить"
        aria-label="Удалить"
        @click="$emit('remove')"
      />
    </div>
  </div>
</template>

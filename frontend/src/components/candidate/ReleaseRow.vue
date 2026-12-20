<script setup lang="ts">
import type { components } from '@/api/schema'
import { plural } from '@/utils/format'

defineProps<{
  release: components['schemas']['ReleaseVariant']
  selected?: boolean
  disabled?: boolean
  // У издания другое число треков, чем в папке — вероятно, не то издание
  tracks: number
}>()
defineEmits<{ choose: [] }>()
</script>

<template>
  <label
    :class="[
      'flex gap-3 rounded-md border p-3',
      selected ? 'border-brand bg-brand/5' : 'border-line',
    ]"
  >
    <input
      type="radio"
      name="release"
      class="mt-1 accent-brand"
      :checked="selected"
      :disabled="disabled"
      @change="$emit('choose')"
    />
    <span class="flex min-w-0 flex-col gap-0.5">
      <span class="text-[13.5px] font-bold">{{ release.title }}</span>
      <span class="text-[12.5px] text-sub">
        {{
          [
            release.date,
            release.country,
            release.label,
            `${release.track_count} ${plural(release.track_count, ['трек', 'трека', 'треков'])}`,
            release.media,
          ]
            .filter(Boolean)
            .join(' · ')
        }}
      </span>
      <span v-if="release.catalog_number" class="font-mono text-[12px] text-mut-ink">
        {{ release.catalog_number }}
      </span>
      <span v-if="release.track_count !== tracks" class="text-[12px] font-semibold text-brand-ink">
        Число треков не совпадает
      </span>
    </span>
  </label>
</template>

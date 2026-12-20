<script setup lang="ts">
import type { components } from '@/api/schema'

defineProps<{
  allRoles: string[]
  permissions: components['schemas']['Permission'][]
  errors: Record<string, string[]>
}>()
const picked = defineModel<string[]>('roles', { required: true })
const extra = defineModel<string[]>('extra', { required: true })

const HINTS: Record<string, string> = {
  Слушатель: 'смотреть, слушать, сообщать',
  Пополнение: 'принимать альбомы',
  Редактирование: 'править коллекцию',
  Удаление: 'корзина',
  Владелец: 'всё',
}
const legend = 'mb-1.5 text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase'
</script>

<template>
  <fieldset class="flex flex-col gap-0.5">
    <legend :class="legend">Роли</legend>
    <label
      v-for="role in allRoles"
      :key="role"
      class="flex min-h-8 items-center gap-2.5 text-[13.5px]"
    >
      <input v-model="picked" type="checkbox" :value="role" class="h-4 w-4 accent-brand" />
      <b>{{ role }}</b>
      <span class="text-[12.5px] text-mut-ink">{{ HINTS[role] }}</span>
    </label>
    <p v-if="errors.roles" class="text-[12px] font-bold text-err-ink" role="alert">
      {{ errors.roles.join(' ') }}
    </p>
  </fieldset>
  <fieldset class="flex flex-col gap-0.5">
    <legend :class="legend">Права сверх ролей</legend>
    <label
      v-for="permission in permissions"
      :key="permission.code"
      class="flex min-h-[30px] items-center gap-2.5 text-[13.5px]"
    >
      <input
        v-model="extra"
        type="checkbox"
        :value="permission.code"
        class="h-4 w-4 accent-brand"
      />
      {{ permission.name }}
    </label>
    <p v-if="errors.extra_permissions" class="text-[12px] font-bold text-err-ink" role="alert">
      {{ errors.extra_permissions.join(' ') }}
    </p>
  </fieldset>
</template>

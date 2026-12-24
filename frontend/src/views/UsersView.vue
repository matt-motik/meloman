<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Plus } from 'lucide-vue-next'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import UserPanel from '@/components/users/UserPanel.vue'
import UserRow from '@/components/users/UserRow.vue'
import Btn from '@/components/ui/Btn.vue'
import Card from '@/components/ui/Card.vue'
import PageHead from '@/components/ui/PageHead.vue'
import { useToastsStore } from '@/stores/toasts'

type User = components['schemas']['User']

const toasts = useToastsStore()

const users = ref<User[]>([])
const roles = ref<string[]>([])
const permissions = ref<components['schemas']['Permission'][]>([])
const selectedId = ref<number | null>(null)
const creating = ref(false)

const selected = computed(() => users.value.find((user) => user.id === selectedId.value) ?? null)
const panelOpen = computed(() => creating.value || selected.value !== null)

onMounted(async () => {
  try {
    // Пользователей немного, поэтому все загружаются одной страницей
    const [list, roleList, permissionList] = await Promise.all([
      api.get<components['schemas']['PaginatedUserList']>('users', { page_size: 200 }),
      api.get<components['schemas']['Role'][]>('roles'),
      api.get<components['schemas']['Permission'][]>('permissions'),
    ])
    users.value = list.results
    roles.value = roleList.map((role) => role.name)
    // Права «Can add …» повторяют роли; отдельно выдают только именованные
    permissions.value = permissionList.filter((permission) => !permission.name.startsWith('Can '))
  } catch (error) {
    toasts.apiError(error)
  }
})

function open(user: User | null) {
  selectedId.value = user?.id ?? null
  creating.value = user === null
}

function close() {
  selectedId.value = null
  creating.value = false
}

function saved(user: User) {
  const index = users.value.findIndex((item) => item.id === user.id)
  if (index >= 0) users.value[index] = user
  else users.value = [...users.value, user].sort((a, b) => a.username.localeCompare(b.username))
  open(user)
}
</script>

<template>
  <PageHead
    kicker="Только для владельца"
    title="Пользователи"
    sub="Роли складываются. Сверх ролей можно выдать отдельные права."
  >
    <Btn variant="primary" :icon="Plus" @click="open(null)">Новый пользователь</Btn>
  </PageHead>

  <div
    :class="[
      'grid items-start gap-5',
      panelOpen && 'lg:grid-cols-[minmax(0,2fr)_minmax(320px,1fr)]',
    ]"
  >
    <Card class="min-w-0 overflow-hidden">
      <div
        class="hidden h-10 grid-cols-[150px_minmax(0,1fr)_140px_110px] items-center gap-x-3.5 px-[18px] text-[10.5px] font-extrabold tracking-[0.12em] text-mut-ink uppercase md:grid"
      >
        <span>Логин</span><span>Роли и права</span><span>Последний вход</span><span>Статус</span>
      </div>
      <UserRow
        v-for="user in users"
        :key="user.id"
        :user="user"
        :active="user.id === selectedId"
        @click="open(user)"
      />
    </Card>
    <UserPanel
      v-if="panelOpen"
      class="order-first lg:order-none"
      :user="selected"
      :roles="roles"
      :permissions="permissions"
      @saved="saved"
      @close="close"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { api } from '@/api/client'
import type { components } from '@/api/schema'
import FolderField from '@/components/settings/FolderField.vue'
import SettingsCard from '@/components/settings/SettingsCard.vue'
import TemplateFields from '@/components/settings/TemplateFields.vue'
import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Field from '@/components/ui/Field.vue'
import PageHead from '@/components/ui/PageHead.vue'
import Seg from '@/components/ui/Seg.vue'
import Toggle from '@/components/ui/Toggle.vue'
import { useFieldErrors } from '@/composables/useFieldErrors'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { formatDateTime } from '@/utils/format'

type Settings = components['schemas']['ServiceSettings']

// Названия — для строки «Есть несохранённые изменения: …»
const LABELS = {
  incoming_path: 'папка Incoming',
  collection_path: 'папка коллекции',
  trash_path: 'папка корзины',
  backup_path: 'папка бэкапов',
  folder_template: 'шаблон папок',
  case_style: 'регистр имён',
  lms_url: 'адрес LMS',
  scan_interval_minutes: 'интервал сканирования',
  settle_minutes: 'выдержка',
  embed_cover: 'встраивание обложки',
}
type Key = keyof typeof LABELS
type Form = Required<Pick<Settings, Key>>

const FOLDERS = [
  ['incoming_path', 'incoming', 'Incoming'],
  ['collection_path', 'collection', 'Коллекция'],
  ['trash_path', 'trash', 'Корзина'],
  ['backup_path', 'backup', 'Бэкапы'],
] as const

const auth = useAuthStore()
const toasts = useToastsStore()
const { errors, clear, fail } = useFieldErrors()

const server = ref<Settings | null>(null)
const form = ref<Form | null>(null)
const busy = ref(false)

const canEdit = computed(() => auth.can('core.change_servicesettings'))
const changed = computed(() =>
  (Object.keys(LABELS) as Key[]).filter((key) => form.value?.[key] !== server.value?.[key]),
)

function apply(settings: Settings) {
  server.value = settings
  form.value = Object.fromEntries(
    (Object.keys(LABELS) as Key[]).map((key) => [key, settings[key]]),
  ) as Form
}

onMounted(async () => {
  try {
    apply(await api.get<Settings>('settings'))
  } catch (error) {
    toasts.apiError(error)
  }
})

async function save() {
  if (!form.value || !changed.value.length) return
  busy.value = true
  clear()
  const patch = Object.fromEntries(changed.value.map((key) => [key, form.value?.[key]]))
  try {
    apply(await api.patch<Settings>('settings', patch))
    toasts.ok('Настройки сохранены')
  } catch (error) {
    fail(error)
  } finally {
    busy.value = false
  }
}

function cancel() {
  if (server.value) apply(server.value)
  clear()
}
</script>

<template>
  <PageHead
    kicker="Только для владельца"
    title="Настройки"
    :sub="
      'Применяются сразу, перезапускать сервис не нужно.' +
      (server
        ? ` Последнее изменение: ${server.updated_by ? server.updated_by + ', ' : ''}${formatDateTime(server.updated_at)}.`
        : '')
    "
  />

  <form v-if="form && server" @submit.prevent="save">
    <Alert v-if="errors.non_field_errors" class="mb-5">
      <p v-for="text in errors.non_field_errors" :key="text">{{ text }}</p>
    </Alert>
    <fieldset
      :disabled="!canEdit"
      class="grid min-w-0 items-start gap-5 md:grid-cols-[repeat(auto-fit,minmax(min(100%,440px),1fr))]"
    >
      <SettingsCard title="Папки">
        <FolderField
          v-for="[key, folder, label] in FOLDERS"
          :key="key"
          v-model="form[key]"
          :label="label"
          :state="server.folders[folder]"
          :changed="form[key] !== server[key]"
          :error="errors[key]"
        />
      </SettingsCard>

      <SettingsCard title="Шаблон папок в коллекции">
        <TemplateFields v-model="form.folder_template" :error="errors.folder_template" />
      </SettingsCard>

      <SettingsCard title="Регистр имён">
        <Seg
          v-model="form.case_style"
          :options="[
            { value: 'title', label: 'Каждое Слово С Заглавной' },
            { value: 'sentence', label: 'Только первое слово' },
            { value: 'as_is', label: 'Как есть' },
          ]"
        />
        <p v-if="errors.case_style" class="text-[12px] font-bold text-err-ink" role="alert">
          {{ errors.case_style.join(' ') }}
        </p>
        <p class="text-[12.5px] leading-relaxed text-sub">
          Действует только на новых исполнителей. Если имя совпало с эталоном из словаря, берётся
          написание эталона.
        </p>
      </SettingsCard>

      <SettingsCard title="Сканирование">
        <div class="grid grid-cols-2 gap-3">
          <Field
            label="Интервал, минут"
            :error="errors.scan_interval_minutes"
            hint="0 — только по кнопке"
          >
            <input
              v-model.number="form.scan_interval_minutes"
              type="number"
              min="0"
              class="input"
            />
          </Field>
          <Field
            label="Выдержка, минут"
            :error="errors.settle_minutes"
            hint="Папку разбирают, когда она не менялась столько минут"
          >
            <input v-model.number="form.settle_minutes" type="number" min="0" class="input" />
          </Field>
        </div>
      </SettingsCard>

      <SettingsCard title="Lyrion Music Server">
        <Field label="Адрес LMS" :error="errors.lms_url">
          <input
            v-model="form.lms_url"
            type="url"
            class="input font-mono text-[13.5px]"
            placeholder="http://192.168.1.20:9000"
          />
        </Field>
        <p class="text-[12.5px] leading-relaxed text-sub">
          После добавления альбома Meloman просит LMS обновить библиотеку. Если LMS выключен, альбом
          всё равно добавится, а в журнале будет предупреждение.
        </p>
      </SettingsCard>

      <SettingsCard title="Обложки">
        <Toggle v-model="form.embed_cover" label="Встраивать обложку в файлы" />
        <p class="text-[12.5px] leading-relaxed text-sub">
          cover.jpg кладётся в папку альбома всегда. Встраивание действует для альбомов, добавленных
          после включения.
        </p>
      </SettingsCard>
    </fieldset>

    <div
      v-if="canEdit && changed.length"
      class="sticky bottom-20 z-20 mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg bg-ink px-[18px] py-3.5 text-white shadow-[0_20px_40px_-20px_rgba(23,21,15,0.6)] md:bottom-4"
    >
      <span class="text-sm font-semibold">
        Есть несохранённые изменения: {{ changed.map((key) => LABELS[key]).join(', ') }}
      </span>
      <div class="flex gap-2.5">
        <Btn size="sm" @click="cancel">Отмена</Btn>
        <Btn type="submit" size="sm" variant="primary" :loading="busy">Сохранить</Btn>
      </div>
    </div>
  </form>
</template>

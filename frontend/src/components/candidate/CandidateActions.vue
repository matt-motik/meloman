<script setup lang="ts">
import { ref } from 'vue'

import Alert from '@/components/ui/Alert.vue'
import Btn from '@/components/ui/Btn.vue'
import Modal from '@/components/ui/Modal.vue'
import { useConfirm } from '@/composables/useConfirm'
import { useCandidateCtx } from './useCandidate'

// bar — полоса внизу телефона с главными кнопками; в колонке на телефоне остаются
// «Вернуть в очередь» и «Разобрать заново»
const props = defineProps<{ bar?: boolean }>()
const ctx = useCandidateCtx()
const { confirm } = useConfirm()
const dialog = ref<'reject' | 'release' | null>(null)
const comment = ref('')

const reasons = {
  reject: { title: 'Отклонить кандидата', hint: 'Почему отклоняете', button: 'Отклонить' },
  release: { title: 'Вернуть в очередь', hint: 'Почему возвращаете кандидата', button: 'Вернуть' },
}

async function submit() {
  const text = comment.value.trim()
  const done = dialog.value === 'reject' ? await ctx.reject(text) : await ctx.release(text)
  if (done) {
    dialog.value = null
    comment.value = ''
  }
}

// Чужого кандидата возвращает владелец, и бэкенд просит пояснить, почему
const release = () => (ctx.mine ? ctx.release() : (dialog.value = 'release'))

async function reparse() {
  const text =
    'Папка прочитается ещё раз. Выбор по полям альбома останется, а свои значения у треков сбросятся.'
  if (await confirm({ title: 'Разобрать заново?', text, confirmLabel: 'Разобрать' })) ctx.reparse()
}

const main = props.bar ? 'flex-1' : 'max-md:hidden'
</script>

<template>
  <div :class="bar ? 'flex flex-col gap-2' : 'flex flex-col gap-3'">
    <Alert v-if="ctx.problems.length" :class="[bar ? 'max-h-36 overflow-y-auto' : 'max-md:hidden']">
      <p class="mb-1 font-bold">Подтвердить пока нельзя:</p>
      <ul class="list-disc pl-4 font-medium">
        <li v-for="(text, i) in ctx.problems" :key="i">{{ text }}</li>
      </ul>
    </Alert>
    <div class="flex flex-wrap gap-2">
      <Btn
        v-if="ctx.can.take"
        variant="primary"
        :size="bar ? 'lg' : 'md'"
        :class="main"
        :loading="ctx.busy"
        @click="ctx.take()"
      >
        Взять в работу
      </Btn>
      <Btn
        v-if="ctx.can.accept"
        variant="primary"
        :size="bar ? 'lg' : 'md'"
        :class="main"
        :loading="ctx.busy"
        @click="ctx.accept()"
      >
        Подтвердить
      </Btn>
      <Btn
        v-if="ctx.can.reject"
        variant="danger"
        :size="bar ? 'lg' : 'md'"
        :class="main"
        @click="dialog = 'reject'"
      >
        Отклонить…
      </Btn>
      <template v-if="!bar">
        <Btn v-if="ctx.can.release" :disabled="ctx.busy" @click="release">Вернуть в очередь</Btn>
        <Btn v-if="ctx.can.reparse" :disabled="ctx.busy" @click="reparse">Разобрать заново</Btn>
      </template>
    </div>
    <p v-if="!bar && ctx.editable" class="text-[12px] leading-relaxed text-mut-ink">
      Каждый выбор сохраняется сразу. После подтверждения альбом добавляется в фоне: нарезка образа,
      теги, обложка, перенос в коллекцию.
    </p>
    <Modal
      v-if="dialog"
      :model-value="true"
      :title="reasons[dialog].title"
      width="max-w-md"
      @update:model-value="dialog = null"
    >
      <label class="block">
        <span
          class="mb-1.5 block text-[10.5px] font-extrabold tracking-[0.14em] text-mut uppercase"
        >
          {{ reasons[dialog].hint }}
        </span>
        <textarea v-model="comment" class="input" maxlength="1000" />
      </label>
      <template #footer>
        <Btn @click="dialog = null">Отмена</Btn>
        <Btn
          :variant="dialog === 'reject' ? 'danger' : 'primary'"
          :loading="ctx.busy"
          @click="submit"
        >
          {{ reasons[dialog].button }}
        </Btn>
      </template>
    </Modal>
  </div>
</template>

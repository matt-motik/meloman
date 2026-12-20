import { computed, inject, provide, reactive, ref, type InjectionKey, type Ref } from 'vue'

import { api, ApiError } from '@/api/client'
import type { components } from '@/api/schema'
import { useAuthStore } from '@/stores/auth'
import { useInboxStore } from '@/stores/inbox'
import type { PlayerTrack } from '@/stores/player'
import { useToastsStore } from '@/stores/toasts'

export type Detail = components['schemas']['CandidateDetail']
export type Proposal = components['schemas']['Proposal']
export type FieldName = components['schemas']['FieldEnum']
export type Selection = components['schemas']['SelectionRequest']
type FieldChoice = components['schemas']['FieldChoiceRequest']

export const selectedOf = (list: Proposal[]) => list.find((p) => p.is_selected)
export const ofField = (list: Proposal[], field: FieldName) => list.filter((p) => p.field === field)
export const fileValue = (list: Proposal[]) =>
  list.map((p) => (p.current_value ?? '').trim()).find(Boolean) ?? ''
// Итог по полю считается как при подтверждении на бэкенде: выбранный вариант или «как в файле»
export const chosenValue = (list: Proposal[]) =>
  selectedOf(list)?.proposed_value.trim() ?? fileValue(list)

/** Тексты ошибок 400: коды полей (`fields.0.field`) в список не попадают. */
function messages(error: ApiError): string[] {
  const list = Object.entries(error.fields)
    .filter(([key]) => !key.endsWith('.field'))
    .flatMap(([, texts]) => texts)
  return list.length ? list : [error.detail]
}

export function useCandidate(id: number) {
  const auth = useAuthStore()
  const inbox = useInboxStore()
  const toasts = useToastsStore()

  const card = ref<Detail | null>(null)
  const pending = ref(0)
  // Причины, по которым подтвердить пока нельзя; поля подсвечиваются, пока подтверждение не прошло
  const problems = ref<string[]>([])
  const attempted = ref(false)
  // Правки идут по очереди: ответ старой не должен затереть карточку после новой
  let queue: Promise<unknown> = Promise.resolve()

  const mine = computed(() => !!card.value?.taken_by && card.value.taken_by.id === auth.user?.id)
  const can = computed(() => {
    const status = card.value?.status
    const take = auth.can('intake.take_candidate')
    const finish = auth.can('intake.finish_candidate')
    const open = status === 'ready' || status === 'error'
    const own = status === 'in_progress' && mine.value
    return {
      take: status === 'ready' && take,
      edit: own && take,
      accept: own && take && finish,
      reject: (open || own) && finish,
      reparse: (open || own) && take,
      release: status === 'in_progress' && (mine.value || auth.can('intake.release_any_candidate')),
    }
  })

  const album = computed(() => chosenValue(ofField(card.value?.proposals ?? [], 'album')))
  const artistName = computed(() => {
    const c = card.value
    if (!c) return ''
    return (
      c.chosen_artist?.name ||
      c.new_artist_name ||
      chosenValue(ofField(c.proposals, 'artist')) ||
      c.detected_artist ||
      ''
    )
  })
  const sources = computed(() => {
    const all = [
      ...(card.value?.proposals ?? []),
      ...(card.value?.tracks.flatMap((t) => t.proposals) ?? []),
    ]
    const map = new Map(
      all.filter((p) => p.source !== 'user').map((p) => [p.source, p.source_display]),
    )
    return [...map].map(([source, label]) => ({ source, label }))
  })

  const invalid = computed(() => {
    const c = card.value
    const titles = new Set<number>()
    const numbers = new Set<number>()
    const none = { artist: false, album: false, duplicate: false, titles, numbers }
    if (!c || !attempted.value) return none
    const count = new Map<string, number>()
    for (const t of c.tracks) {
      const key = `${t.disc_number}-${t.track_number}`
      count.set(key, (count.get(key) ?? 0) + 1)
    }
    for (const t of c.tracks) {
      if (!chosenValue(ofField(t.proposals, 'track_title'))) titles.add(t.id)
      if (!t.track_number || count.get(`${t.disc_number}-${t.track_number}`)! > 1) numbers.add(t.id)
    }
    return {
      artist: !c.chosen_artist && !c.new_artist_name,
      album: !album.value,
      duplicate: c.collection_albums.length > 0 && !c.duplicate_decision,
      titles,
      numbers,
    }
  })

  const playerTracks = computed<PlayerTrack[]>(() => {
    const c = card.value
    if (!c) return []
    const coverUrl = c.covers.find((x) => x.is_selected)?.preview_url ?? null
    return c.tracks.map((t) => ({
      key: `candidate-track:${t.id}`,
      title: chosenValue(ofField(t.proposals, 'track_title')) || t.path.split('/').pop() || '',
      artist: chosenValue(ofField(t.proposals, 'track_artist')) || artistName.value,
      album: album.value,
      coverUrl,
      audioUrl: t.audio_url,
      cueStartMs: t.cue_start_ms,
      cueEndMs: t.cue_end_ms,
      reload: async () => {
        await load()
        return card.value?.tracks.find((x) => x.id === t.id)?.audio_url ?? null
      },
    }))
  })

  async function load() {
    card.value = await api.get<Detail>(`candidates/${id}`)
  }

  /**
   * Показывает ошибку. Если дело не во введённых данных, перечитывает и карточку:
   * её могли изменить за это время.
   */
  function fail(error: unknown) {
    if (error instanceof ApiError && error.status === 400) toasts.err(messages(error).join(' '))
    else {
      toasts.apiError(error)
      load().catch(() => {})
    }
  }

  async function act(request: () => Promise<Detail>, done: string) {
    pending.value++
    try {
      card.value = await request()
      problems.value = []
      toasts.ok(done)
      void inbox.refreshReady()
      return true
    } catch (error) {
      fail(error)
      return false
    } finally {
      pending.value--
    }
  }

  const post = (action: string, body?: unknown) =>
    api.post<Detail>(`candidates/${id}/${action}`, body)
  const take = () => act(() => post('take'), 'Кандидат взят в работу')
  const release = (comment = '') =>
    act(() => post('return', { comment }), 'Кандидат возвращён в очередь')
  const reject = (comment = '') => act(() => post('reject', { comment }), 'Кандидат отклонён')
  const reparse = () => act(() => post('reparse'), 'Папка разбирается заново')
  const chooseRelease = (releaseId: string) =>
    act(() => post('musicbrainz-release', { release_id: releaseId }), 'Издание выбрано')

  function save(selection: Selection): Promise<boolean> {
    const run = queue.then(async () => {
      pending.value++
      try {
        card.value = await api.put<Detail>(`candidates/${id}/selection`, selection)
        problems.value = []
        return true
      } catch (error) {
        fail(error)
        return false
      } finally {
        pending.value--
      }
    })
    queue = run
    return run
  }

  /** Набор целиком из текущей карточки: то, что выбрано сейчас. */
  function fullSelection(): Selection {
    const c = card.value!
    const fields: FieldChoice[] = [
      ...c.proposals.filter((p) => p.is_selected).map((p) => ({ field: p.field, proposal: p.id })),
      ...c.tracks.flatMap((t) =>
        t.proposals
          .filter((p) => p.is_selected)
          .map((p) => ({ field: p.field, track: t.id, proposal: p.id })),
      ),
    ]
    const selection: Selection = { fields }
    if (c.chosen_artist) selection.artist = { id: c.chosen_artist.id }
    else if (c.new_artist_name) {
      selection.artist = {
        name: c.new_artist_name,
        disambiguation: c.new_artist_disambiguation ?? '',
      }
    }
    const cover = c.covers.find((x) => x.is_selected)
    if (cover) selection.cover = cover.id
    if (c.duplicate_decision) {
      const reject = c.duplicate_decision === 'reject'
      selection.duplicate = {
        decision: c.duplicate_decision,
        album: reject ? undefined : c.duplicate_album_id,
      }
    }
    return selection
  }

  async function accept() {
    pending.value++
    problems.value = []
    try {
      await queue
      card.value = await post('accept', fullSelection())
      attempted.value = false
      toasts.ok('Альбом отправлен на добавление')
      void inbox.refreshReady()
    } catch (error) {
      if (error instanceof ApiError && error.status === 400) {
        attempted.value = true
        problems.value = messages(error)
      } else fail(error)
    } finally {
      pending.value--
    }
  }

  /** «Взять всё из источника»: у каждого поля и трека берётся вариант этого источника. */
  function takeAll(source: string) {
    const c = card.value!
    const fields: FieldChoice[] = []
    const seen = new Set<string>()
    const add = (p: Proposal, track?: number) => {
      const key = `${p.field}:${track}`
      if (p.source !== source || seen.has(key)) return
      seen.add(key)
      fields.push({ field: p.field, track, proposal: p.id })
    }
    c.proposals.forEach((p) => add(p))
    c.tracks.forEach((t) => t.proposals.forEach((p) => add(p, t.id)))
    return save({ fields })
  }

  return reactive({
    // Дети карточки монтируются только после загрузки, поэтому для них она не null
    card: card as Ref<Detail>,
    loaded: computed(() => card.value !== null),
    busy: computed(() => pending.value > 0),
    editable: computed(() => can.value.edit),
    mine,
    can,
    album,
    artistName,
    sources,
    invalid,
    problems,
    attempted,
    playerTracks,
    load,
    fail,
    save,
    take,
    release,
    reject,
    reparse,
    chooseRelease,
    accept,
    takeAll,
  })
}

type Candidate = ReturnType<typeof useCandidate>
const KEY: InjectionKey<Candidate> = Symbol('candidate')

export function provideCandidate(id: number) {
  const ctx = useCandidate(id)
  provide(KEY, ctx)
  return ctx
}

export const useCandidateCtx = () => inject(KEY)!

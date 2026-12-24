import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

/** Трек в очереди плеера: из альбома коллекции или из кандидата. */
export interface PlayerTrack {
  /** Уникален во всём приложении: `album-track:12`, `candidate-track:34`. */
  key: string
  title: string
  artist: string
  album: string
  coverUrl: string | null
  audioUrl: string | null
  /** Трек из образа: его начало и конец внутри общего файла. */
  cueStartMs?: number | null
  cueEndMs?: number | null
  /** Перечитывает карточку и отдаёт свежую ссылку: подписанная ссылка живёт два часа. */
  reload?: () => Promise<string | null>
}

export const usePlayerStore = defineStore('player', () => {
  // Один <audio> на всё приложение: музыка не прерывается при переходах между экранами
  const audio = new Audio()
  audio.preload = 'metadata'

  const queue = ref<PlayerTrack[]>([])
  const index = ref(-1)
  const playing = ref(false)
  /** Секунды от начала трека, а не файла: у трека из образа это разные вещи. */
  const position = ref(0)
  const duration = ref(0)
  const volume = ref(1)
  let retried = false

  const current = computed(() => queue.value[index.value] ?? null)
  const hasNext = computed(() => index.value < queue.value.length - 1)
  const hasPrev = computed(() => index.value > 0)

  const startSec = () => (current.value?.cueStartMs ?? 0) / 1000
  const endSec = () => (current.value?.cueEndMs ? current.value.cueEndMs / 1000 : null)

  function load(i: number) {
    index.value = i
    position.value = 0
    duration.value = 0
    retried = false
    const track = current.value
    if (!track?.audioUrl) {
      // У трека нет ссылки: без остановки продолжал бы звучать прошлый трек
      audio.pause()
      audio.removeAttribute('src')
      audio.load()
      return
    }
    audio.src = track.audioUrl
    void audio.play().catch(() => {})
  }

  audio.addEventListener('loadedmetadata', () => {
    if (startSec() > 0) audio.currentTime = startSec()
    duration.value = (endSec() ?? audio.duration) - startSec()
  })
  audio.addEventListener('timeupdate', () => {
    position.value = Math.max(0, audio.currentTime - startSec())
    const end = endSec()
    // Следующий трек образа лежит в том же файле, поэтому граница проверяется вручную
    if (end !== null && audio.currentTime >= end) next()
  })
  audio.addEventListener('ended', () => next())
  audio.addEventListener('play', () => (playing.value = true))
  audio.addEventListener('pause', () => (playing.value = false))
  audio.addEventListener('error', async () => {
    const track = current.value
    playing.value = false
    if (!track?.reload || retried) return
    // Ссылка могла устареть: запрашивается новая, повтор только один
    retried = true
    const url = await track.reload()
    if (!url || current.value !== track) return
    track.audioUrl = url
    audio.src = url
    void audio.play().catch(() => {})
  })

  /** Ставит очередь и играет трек с номером `start`. */
  function play(tracks: PlayerTrack[], start: number) {
    queue.value = tracks
    load(start)
  }

  /** Кнопка ▶ у трека: свой трек — пауза или продолжение, чужой — играть с него. */
  function toggleTrack(tracks: PlayerTrack[], start: number) {
    if (current.value?.key === tracks[start]?.key) toggle()
    else play(tracks, start)
  }

  function toggle() {
    if (!current.value) return
    if (audio.paused) void audio.play().catch(() => {})
    else audio.pause()
  }

  function next() {
    if (hasNext.value) load(index.value + 1)
    else {
      audio.pause()
      // Трек из образа остановился на своей границе: следующий запуск должен начаться с начала
      seek(0)
      position.value = 0
    }
  }

  function prev() {
    // Как в обычных плеерах: в середине трека «назад» возвращает к его началу
    if (position.value > 3 || !hasPrev.value) seek(0)
    else load(index.value - 1)
  }

  function seek(sec: number) {
    audio.currentTime = startSec() + sec
  }

  function setVolume(value: number) {
    volume.value = value
    audio.volume = value
  }

  const isPlaying = (key: string) => playing.value && current.value?.key === key

  return {
    queue,
    index,
    playing,
    position,
    duration,
    volume,
    current,
    hasNext,
    hasPrev,
    play,
    toggleTrack,
    toggle,
    next,
    prev,
    seek,
    setVolume,
    isPlaying,
  }
})

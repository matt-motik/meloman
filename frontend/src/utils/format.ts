const NBSP = ' '

/** Длительность в миллисекундах: `3:07` или, от часа, `1:02:09`. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—'
  const total = Math.max(0, Math.round(ms / 1000))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const seconds = String(total % 60).padStart(2, '0')
  if (hours > 0) return `${hours}:${String(minutes).padStart(2, '0')}:${seconds}`
  return `${minutes}:${seconds}`
}

const sizeNumber = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })

/** Размер в байтах: `512 Б`, `1,5 КБ`, `34,2 МБ`, `1,2 ГБ`. */
export function formatSize(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return '—'
  const units = ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ']
  let value = Math.max(0, bytes)
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit++
  }
  return `${sizeNumber.format(unit === 0 ? Math.round(value) : value)}${NBSP}${units[unit]}`
}

/** Склонение по числу: `plural(5, ['трек', 'трека', 'треков'])` → `треков`. */
export function plural(n: number, forms: readonly [string, string, string]): string {
  const abs = Math.abs(Math.trunc(n))
  const last = abs % 10
  const lastTwo = abs % 100
  if (last === 1 && lastTwo !== 11) return forms[0]
  if (last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14)) return forms[1]
  return forms[2]
}

type DateInput = string | number | Date | null | undefined

function toDate(value: DateInput): Date | null {
  if (value === null || value === undefined || value === '') return null
  const date = value instanceof Date ? value : new Date(value)
  return Number.isNaN(date.getTime()) ? null : date
}

/** Дата и время: `20.12.2026, 21:30`. Часовой пояс — браузера, если не задан. */
export function formatDateTime(value: DateInput, timeZone?: string): string {
  const date = toDate(value)
  if (!date) return '—'
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone,
  }).format(date)
}

/** Дата без времени: `20.12.2026`. */
export function formatDate(value: DateInput, timeZone?: string): string {
  const date = toDate(value)
  if (!date) return '—'
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    timeZone,
  }).format(date)
}

/** Сколько прошло: `только что`, `5 мин назад`, `3 ч назад`, `2 дня назад`, дальше — дата. */
export function timeAgo(value: DateInput, now: number = Date.now()): string {
  const date = toDate(value)
  if (!date) return '—'
  const seconds = Math.round((now - date.getTime()) / 1000)
  if (seconds < 60) return 'только что'
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} мин назад`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} ч назад`
  const days = Math.floor(hours / 24)
  if (days < 7) return `${days} ${plural(days, ['день', 'дня', 'дней'])} назад`
  return formatDate(date)
}

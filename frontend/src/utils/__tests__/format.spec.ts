import { describe, expect, it } from 'vitest'

import { formatDate, formatDateTime, formatDuration, formatSize, plural, timeAgo } from '../format'

describe('formatDuration', () => {
  it('минуты и секунды', () => {
    expect(formatDuration(0)).toBe('0:00')
    expect(formatDuration(5_000)).toBe('0:05')
    expect(formatDuration(187_400)).toBe('3:07')
  })

  it('от часа добавляет часы', () => {
    expect(formatDuration(3_729_000)).toBe('1:02:09')
  })

  it('без значения — прочерк', () => {
    expect(formatDuration(null)).toBe('—')
    expect(formatDuration(undefined)).toBe('—')
  })
})

describe('formatSize', () => {
  it('байты, килобайты, мегабайты, гигабайты', () => {
    expect(formatSize(512)).toBe('512 Б')
    expect(formatSize(1536)).toBe('1,5 КБ')
    expect(formatSize(35_900_000)).toBe('34,2 МБ')
    expect(formatSize(1_288_490_189)).toBe('1,2 ГБ')
  })

  it('без значения — прочерк', () => {
    expect(formatSize(null)).toBe('—')
  })
})

describe('plural', () => {
  const tracks = ['трек', 'трека', 'треков'] as const

  it('выбирает форму по числу', () => {
    expect(plural(1, tracks)).toBe('трек')
    expect(plural(2, tracks)).toBe('трека')
    expect(plural(5, tracks)).toBe('треков')
    expect(plural(21, tracks)).toBe('трек')
    expect(plural(0, tracks)).toBe('треков')
  })

  it('числа 11–14 всегда с третьей формой', () => {
    for (const n of [11, 12, 13, 14, 111, 112]) expect(plural(n, tracks)).toBe('треков')
  })
})

describe('даты', () => {
  const iso = '2026-12-20T21:30:00Z'

  it('абсолютная дата и время', () => {
    expect(formatDateTime(iso, 'UTC')).toBe('20.12.2026, 21:30')
    expect(formatDate(iso, 'UTC')).toBe('20.12.2026')
    expect(formatDateTime(null)).toBe('—')
  })

  it('относительная дата', () => {
    const now = Date.parse(iso)
    expect(timeAgo('2026-12-20T21:29:40Z', now)).toBe('только что')
    expect(timeAgo('2026-12-20T21:25:00Z', now)).toBe('5 мин назад')
    expect(timeAgo('2026-12-20T18:30:00Z', now)).toBe('3 ч назад')
    expect(timeAgo('2026-12-18T21:30:00Z', now)).toBe('2 дня назад')
  })
})

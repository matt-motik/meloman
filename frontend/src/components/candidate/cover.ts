import type { components } from '@/api/schema'
import { formatSize } from '@/utils/format'

export type Cover = components['schemas']['CandidateCover']

export const SOURCES = {
  folder: 'папка альбома',
  embedded: 'теги трека',
  coverartarchive: 'Cover Art Archive',
}

export const SHORT = { folder: 'папка', embedded: 'теги', coverartarchive: 'архив' }

export const coverName = (cover: Cover) => cover.path || 'Cover Art Archive'

/** Размер картинки и файла; у Cover Art Archive их нет. */
export const coverSize = (cover: Cover) =>
  [
    cover.width && cover.height ? `${cover.width}×${cover.height}` : '',
    cover.file_size ? formatSize(cover.file_size) : '',
  ]
    .filter(Boolean)
    .join(' · ')

import type { RouteLocationRaw } from 'vue-router'

import type { components } from '@/api/schema'
import type { Tone } from '@/components/ui/Badge.vue'

type Action = components['schemas']['ActionEnum']

// Подписи — как в API (`action_display`), нужны для списка в фильтре
export const ACTIONS: Record<Action, string> = {
  login: 'Вход',
  login_failed: 'Неудачный вход',
  scan: 'Сканирование',
  candidate_take: 'Кандидат взят в работу',
  candidate_release: 'Кандидат возвращён в очередь',
  candidate_edit: 'Кандидат изменён',
  candidate_accept: 'Кандидат принят',
  candidate_reject: 'Кандидат отклонён',
  candidate_reparse: 'Повторный разбор',
  candidate_parsed: 'Кандидат разобран',
  candidate_parse_failed: 'Ошибка разбора кандидата',
  create: 'Создание',
  update: 'Изменение',
  delete: 'Удаление',
  merge: 'Слияние',
  tags_write: 'Запись тегов',
  files_move: 'Перенос файлов',
  trash: 'Перенос в корзину',
  restore: 'Восстановление из корзины',
  purge: 'Очистка корзины',
  lms_rescan: 'Обновление LMS',
  error: 'Ошибка',
}

const TONES: Partial<Record<Action, Tone>> = {
  scan: 'info',
  files_move: 'info',
  lms_rescan: 'info',
  tags_write: 'ok',
  candidate_accept: 'ok',
  candidate_parsed: 'ok',
  restore: 'ok',
  candidate_take: 'brand',
  candidate_release: 'brand',
  candidate_edit: 'brand',
  candidate_reparse: 'brand',
  login_failed: 'err',
  candidate_reject: 'err',
  candidate_parse_failed: 'err',
  delete: 'err',
  trash: 'err',
  purge: 'err',
  error: 'err',
}

export const actionTone = (action: Action): Tone => TONES[action] ?? 'mut'

/** Куда ведёт объект записи; для остальных типов ссылки нет. */
export function targetLink(type: string, id: number): RouteLocationRaw | null {
  if (type === 'catalog.album') return `/albums/${id}`
  if (type === 'catalog.artist') return { path: '/library', query: { artist: id } }
  if (type === 'intake.candidate') return `/inbox/${id}`
  return null
}

// Названия полей в «было — стало»; незнакомые показываются как есть
export const FIELDS: Record<string, string> = {
  artist: 'Исполнитель',
  title: 'Название',
  year: 'Год',
  genre: 'Жанр',
  edition: 'Издание',
  release_year: 'Год издания',
  country: 'Страна',
  label: 'Лейбл',
  catalog_number: 'Каталожный номер',
  name: 'Имя',
  disambiguation: 'Уточнение',
  sort_name: 'Имя для сортировки',
  first_name: 'Имя',
  last_name: 'Фамилия',
  email: 'Почта',
  is_active: 'Активен',
  roles: 'Роли',
  extra_permissions: 'Права сверх ролей',
  incoming_path: 'Папка Incoming',
  collection_path: 'Папка коллекции',
  trash_path: 'Папка корзины',
  backup_path: 'Папка бэкапов',
  folder_template: 'Шаблон папок',
  case_style: 'Регистр имён',
  lms_url: 'Адрес LMS',
  scan_interval_minutes: 'Интервал сканирования',
  settle_minutes: 'Выдержка',
  embed_cover: 'Встраивание обложки',
  path: 'Путь',
  from: 'Откуда',
  to: 'Куда',
  tracks: 'Треков',
  address: 'Адрес',
  error: 'Ошибка',
  status: 'Статус',
  resolution: 'Итог',
}

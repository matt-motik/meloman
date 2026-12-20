import type { Component } from 'vue'
import { Disc3, Flag, Inbox, Mic, ScrollText, SlidersHorizontal, Users } from 'lucide-vue-next'

// Право на просмотр каждого раздела — то же, что проверяет бэкенд для его списка
export const permissions = {
  inbox: 'intake.view_candidate',
  library: 'catalog.view_album',
  artists: 'catalog.view_artist',
  reports: 'reports.view_report',
  journal: 'audit.view_journalentry',
  users: 'users.manage_users',
  settings: 'core.view_servicesettings',
} as const

export interface NavItem {
  to: string
  label: string
  icon: Component
  permission: string
  // Другие адреса, на которых вкладка остаётся подсвеченной
  also?: string[]
  // На телефоне вкладка уходит в «Ещё»
  more?: boolean
}

export const navItems: NavItem[] = [
  { to: '/inbox', label: 'Входящие', icon: Inbox, permission: permissions.inbox },
  {
    to: '/library',
    label: 'Медиатека',
    icon: Disc3,
    permission: permissions.library,
    also: ['/albums', '/trash'],
  },
  { to: '/artists', label: 'Исполнители', icon: Mic, permission: permissions.artists },
  { to: '/reports', label: 'Сообщения', icon: Flag, permission: permissions.reports, more: true },
  { to: '/journal', label: 'Журнал', icon: ScrollText, permission: permissions.journal },
  { to: '/users', label: 'Пользователи', icon: Users, permission: permissions.users, more: true },
  {
    to: '/settings',
    label: 'Настройки',
    icon: SlidersHorizontal,
    permission: permissions.settings,
    more: true,
  },
]

export function isActive(item: NavItem, path: string): boolean {
  return [item.to, ...(item.also ?? [])].some((p) => path === p || path.startsWith(`${p}/`))
}

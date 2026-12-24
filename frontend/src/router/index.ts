import { createRouter, createWebHistory } from 'vue-router'

import { ApiError, tokens } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { useToastsStore } from '@/stores/toasts'
import { navItems, permissions } from './nav'

declare module 'vue-router' {
  interface RouteMeta {
    /** Страница доступна без входа. */
    public?: boolean
    /** Право на просмотр: без него пользователя уводят на первый доступный экран. */
    permission?: string
    /** Название раздела: в заголовке вкладки и в шапке на телефоне. */
    title?: string
    /** Нижние вкладки на телефоне скрыты: внизу экрана свои кнопки. */
    hideTabs?: boolean
  }
}

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true, title: 'Вход' },
    },
    { path: '/', redirect: '/inbox' },
    {
      path: '/inbox',
      name: 'inbox',
      component: () => import('@/views/InboxView.vue'),
      meta: { permission: permissions.inbox, title: 'Входящие' },
    },
    {
      path: '/inbox/:id',
      name: 'candidate',
      component: () => import('@/views/CandidateView.vue'),
      meta: { permission: permissions.inbox, title: 'Кандидат', hideTabs: true },
    },
    {
      path: '/library',
      name: 'library',
      component: () => import('@/views/LibraryView.vue'),
      meta: { permission: permissions.library, title: 'Медиатека' },
    },
    {
      path: '/albums/:id',
      name: 'album',
      component: () => import('@/views/AlbumView.vue'),
      meta: { permission: permissions.library, title: 'Альбом' },
    },
    {
      path: '/trash',
      name: 'trash',
      component: () => import('@/views/TrashView.vue'),
      meta: { permission: permissions.library, title: 'Корзина' },
    },
    {
      path: '/artists',
      name: 'artists',
      component: () => import('@/views/ArtistsView.vue'),
      meta: { permission: permissions.artists, title: 'Исполнители' },
    },
    {
      path: '/reports',
      name: 'reports',
      component: () => import('@/views/ReportsView.vue'),
      meta: { permission: permissions.reports, title: 'Сообщения' },
    },
    {
      path: '/journal',
      name: 'journal',
      component: () => import('@/views/JournalView.vue'),
      meta: { permission: permissions.journal, title: 'Журнал' },
    },
    {
      path: '/users',
      name: 'users',
      component: () => import('@/views/UsersView.vue'),
      meta: { permission: permissions.users, title: 'Пользователи' },
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('@/views/SettingsView.vue'),
      meta: { permission: permissions.settings, title: 'Настройки' },
    },
    {
      path: '/no-access',
      name: 'no-access',
      component: () => import('@/views/NoAccessView.vue'),
      meta: { title: 'Нет доступа' },
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (to.meta.public) {
    // Уже вошедшему экран входа не нужен
    return to.name === 'login' && auth.user ? { path: '/' } : true
  }

  if (!tokens.has()) {
    auth.reset()
    return { name: 'login', query: { next: to.fullPath } }
  }

  if (!auth.user) {
    try {
      await auth.loadProfile()
    } catch (error) {
      // 401 здесь означает, что обновить токены не удалось: клиент их уже удалил
      if (!(error instanceof ApiError && error.status === 401)) useToastsStore().apiError(error)
      auth.reset()
      return { name: 'login', query: { next: to.fullPath } }
    }
  }

  if (to.meta.permission && !auth.can(to.meta.permission)) {
    const first = navItems.find((item) => auth.can(item.permission))
    return first ? { path: first.to } : { name: 'no-access' }
  }
  return true
})

router.afterEach((to) => {
  document.title = to.meta.title ? `${to.meta.title} — Meloman` : 'Meloman'
})

export default router

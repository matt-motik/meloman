import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { api, tokens } from '@/api/client'
import type { components } from '@/api/schema'

type Profile = components['schemas']['Profile']
type TokenPair = components['schemas']['TokenPair']

export const useAuthStore = defineStore('auth', () => {
  const user = ref<Profile | null>(null)
  // Токены хранятся в localStorage и не реактивны, поэтому признак входа хранится отдельно.
  const signedIn = ref(tokens.has())

  const displayName = computed(() => {
    const u = user.value
    if (!u) return ''
    return [u.first_name, u.last_name].filter(Boolean).join(' ') || u.username
  })

  function can(code: string): boolean {
    return user.value?.permissions.includes(code) ?? false
  }

  async function loadProfile() {
    user.value = await api.get<Profile>('users/me')
    signedIn.value = true
  }

  async function login(username: string, password: string) {
    const pair = await api.post<TokenPair>('auth/token', { username, password }, { auth: false })
    tokens.save(pair)
    try {
      await loadProfile()
    } catch (error) {
      tokens.clear()
      throw error
    }
  }

  /** Забыть пользователя без запросов: токены уже стёрты или вход не нужен. */
  function reset() {
    user.value = null
    signedIn.value = false
  }

  async function logout() {
    const refresh = tokens.refresh()
    try {
      if (refresh) await api.post('auth/logout', { refresh })
    } catch {
      // Срок действия токена мог истечь: выход выполняется в любом случае
    }
    tokens.clear()
    reset()
  }

  async function changePassword(oldPassword: string, newPassword: string) {
    const pair = await api.post<TokenPair>('users/me/password', {
      old_password: oldPassword,
      new_password: newPassword,
    })
    tokens.save(pair)
  }

  return { user, signedIn, displayName, can, loadProfile, login, reset, logout, changePassword }
})

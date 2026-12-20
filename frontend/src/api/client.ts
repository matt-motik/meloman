import type { components } from '@/api/schema'

type TokenPair = components['schemas']['TokenPair']

const BASE = '/api/v1'
const ACCESS_KEY = 'meloman.access'
const REFRESH_KEY = 'meloman.refresh'

export type Query = Record<
  string,
  string | number | boolean | null | undefined | readonly (string | number)[]
>

interface Options {
  query?: Query
  body?: unknown
  // false — запрос без токена (вход и обновление): просроченный токен там только мешает
  auth?: boolean
}

// ---------- токены ----------

export const tokens = {
  access: () => localStorage.getItem(ACCESS_KEY),
  refresh: () => localStorage.getItem(REFRESH_KEY),
  has: () => localStorage.getItem(ACCESS_KEY) !== null,
  save(pair: TokenPair) {
    localStorage.setItem(ACCESS_KEY, pair.access)
    localStorage.setItem(REFRESH_KEY, pair.refresh)
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY)
    localStorage.removeItem(REFRESH_KEY)
  },
}

let onSignedOut: () => void = () => {}

/** Что делать, когда токены не удалось обновить: обычно — показать вход. */
export function setSignedOutHandler(handler: () => void) {
  onSignedOut = handler
}

// ---------- ошибки ----------

const FALLBACK_DETAIL: Record<number, string> = {
  0: 'Нет связи с сервером',
  400: 'Проверьте введённые данные',
  401: 'Сессия истекла, войдите заново',
  403: 'Недостаточно прав',
  404: 'Не найдено',
  409: 'Действие сейчас невозможно',
  429: 'Слишком много запросов, подождите минуту',
}

/**
 * Ошибка API. Бэкенд отвечает тремя видами тел:
 * `{"detail": "...", "code": "..."}`, `{"поле": ["ошибка"]}` и голым массивом строк.
 */
export class ApiError extends Error {
  status: number
  code: string
  /** Строка для показа пользователю. */
  detail: string
  /** Ошибки полей; вложенные ключи склеены точкой: `fields.title`, `tracks.0.title`. */
  fields: Record<string, string[]>
  /** Голый массив строк (так отвечает `block`). */
  messages: string[]

  constructor(status: number, body: unknown = null) {
    super(`HTTP ${status}`)
    this.name = 'ApiError'
    this.status = status
    this.code = ''
    this.fields = {}
    this.messages = []
    let detail = ''

    if (Array.isArray(body)) {
      this.messages = body.map(String)
      detail = this.messages.join(' ')
    } else if (body && typeof body === 'object') {
      const data = body as Record<string, unknown>
      if (typeof data.detail === 'string') {
        detail = data.detail
        if (typeof data.code === 'string') this.code = data.code
      } else {
        flatten(data, '', this.fields)
        detail = (this.fields.non_field_errors ?? []).join(' ')
      }
    }
    this.detail = detail || FALLBACK_DETAIL[status] || (status >= 500 ? 'Ошибка сервера' : 'Ошибка')
  }
}

function flatten(value: unknown, prefix: string, out: Record<string, string[]>) {
  if (typeof value === 'string') {
    ;(out[prefix] ??= []).push(value)
  } else if (Array.isArray(value)) {
    value.forEach((item, index) => {
      if (typeof item === 'string') flatten(item, prefix, out)
      else flatten(item, prefix ? `${prefix}.${index}` : String(index), out)
    })
  } else if (value && typeof value === 'object') {
    for (const [key, item] of Object.entries(value)) {
      flatten(item, prefix ? `${prefix}.${key}` : key, out)
    }
  }
}

// ---------- запросы ----------

export function buildUrl(path: string, query?: Query): string {
  let url = `${BASE}/${path.replace(/^\/+/, '').replace(/\/*$/, '')}/`
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query ?? {})) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item !== null && item !== undefined && item !== '') params.append(key, String(item))
    }
  }
  const qs = params.toString()
  if (qs) url += `?${qs}`
  return url
}

async function send(method: string, path: string, options: Options): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  const access = tokens.access()
  if (options.auth !== false && access) headers.Authorization = `Bearer ${access}`
  try {
    return await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
    })
  } catch {
    throw new ApiError(0)
  }
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text()
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

// Refresh-токен одноразовый: пока идёт одно обновление, остальные запросы ждут его же.
let refreshing: Promise<void> | null = null

function refreshTokens(): Promise<void> {
  refreshing ??= doRefresh().finally(() => {
    refreshing = null
  })
  return refreshing
}

async function doRefresh(): Promise<void> {
  const refresh = tokens.refresh()
  const response = refresh
    ? await send('POST', 'auth/token/refresh', { body: { refresh }, auth: false })
    : null
  if (response?.ok) {
    tokens.save((await readBody(response)) as TokenPair)
    return
  }
  const body = response ? await readBody(response) : null
  const error = new ApiError(response?.status ?? 401, body)
  // Сбой сети или сервера — не повод разлогинивать: refresh-токен при этом остался действующим.
  if (response && response.status >= 500) throw error
  tokens.clear()
  onSignedOut()
  throw error
}

async function request<T>(method: string, path: string, options: Options = {}): Promise<T> {
  const sentWith = tokens.access()
  let response = await send(method, path, options)
  let body = await readBody(response)

  if (
    response.status === 401 &&
    options.auth !== false &&
    sentWith !== null &&
    (body as { code?: string } | null)?.code === 'token_not_valid'
  ) {
    // Токен уже сменил другой запрос: второй раз обновлять не надо, refresh-токен одноразовый.
    if (tokens.access() === sentWith) await refreshTokens()
    response = await send(method, path, options)
    body = await readBody(response)
  }

  if (!response.ok) throw new ApiError(response.status, body)
  return body as T
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>('GET', path, { query }),
  post: <T = void>(path: string, body?: unknown, options?: { auth?: boolean }) =>
    request<T>('POST', path, { body, ...options }),
  put: <T>(path: string, body?: unknown) => request<T>('PUT', path, { body }),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, { body }),
  delete: <T = void>(path: string, query?: Query) => request<T>('DELETE', path, { query }),
}

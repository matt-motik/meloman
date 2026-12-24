import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError, api, setSignedOutHandler, tokens } from '../client'

const fetchMock = vi.fn<typeof fetch>()

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), { status })
}

const notValid = { detail: 'Token is invalid', code: 'token_not_valid' }

// Response читается один раз, поэтому на каждый вызов создаётся новый
function respond(status: number, body?: unknown) {
  fetchMock.mockImplementation(async () => json(status, body))
}

async function failure(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise
  } catch (error) {
    return error as ApiError
  }
  throw new Error('Запрос не упал')
}

function headersOf(init?: RequestInit): Record<string, string> {
  return (init?.headers ?? {}) as Record<string, string>
}

function authHeader(call: number): string | undefined {
  return headersOf(fetchMock.mock.calls[call]?.[1]).Authorization
}

beforeEach(() => {
  localStorage.clear()
  tokens.save({ access: 'old-access', refresh: 'old-refresh' })
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  setSignedOutHandler(() => {})
})

describe('запросы', () => {
  it('ставит токен, слэш в конце и выбрасывает пустые параметры', async () => {
    respond(200, { count: 0 })

    await api.get('candidates', {
      status: ['ready', 'new'],
      search: '',
      page: undefined,
      page_size: 1,
    })

    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/v1/candidates/?status=ready&status=new&page_size=1')
    expect(authHeader(0)).toBe('Bearer old-access')
    expect(init?.method).toBe('GET')
  })

  it('отправляет тело как JSON и возвращает разобранный ответ', async () => {
    respond(200, { id: 7 })

    const result = await api.put<{ id: number }>('/candidates/7/selection', { title: 'Help!' })

    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/v1/candidates/7/selection/')
    expect(init?.body).toBe('{"title":"Help!"}')
    expect(headersOf(init)['Content-Type']).toBe('application/json')
    expect(result).toEqual({ id: 7 })
  })

  it('на 204 отдаёт пустой результат', async () => {
    respond(204)

    await expect(api.post('auth/logout', { refresh: 'x' })).resolves.toBeNull()
  })

  it('вход идёт без токена', async () => {
    respond(200, { access: 'a', refresh: 'r' })

    await api.post('auth/token', { username: 'anna', password: 'x' }, { auth: false })

    expect(authHeader(0)).toBeUndefined()
  })
})

describe('обновление токена', () => {
  it('при двух одновременных 401 обновляет один раз и повторяет оба запроса', async () => {
    fetchMock.mockImplementation(async (input, init) => {
      const url = String(input)
      if (url.includes('auth/token/refresh')) {
        return json(200, { access: 'new-access', refresh: 'new-refresh' })
      }
      const header = headersOf(init).Authorization
      return header === 'Bearer new-access' ? json(200, { url }) : json(401, notValid)
    })

    const [first, second] = await Promise.all([api.get('users/me'), api.get('candidates')])

    expect(first).toEqual({ url: '/api/v1/users/me/' })
    expect(second).toEqual({ url: '/api/v1/candidates/' })
    const refreshCalls = fetchMock.mock.calls.filter(([url]) => String(url).includes('refresh'))
    expect(refreshCalls).toHaveLength(1)
    expect(refreshCalls[0]![1]?.body).toBe('{"refresh":"old-refresh"}')
    expect(authHeader(fetchMock.mock.calls.length - 1)).toBe('Bearer new-access')
  })

  it('сохраняет новую пару токенов', async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, notValid))
      .mockResolvedValueOnce(json(200, { access: 'new-access', refresh: 'new-refresh' }))
      .mockResolvedValueOnce(json(200, {}))

    await api.get('users/me')

    expect(tokens.access()).toBe('new-access')
    expect(tokens.refresh()).toBe('new-refresh')
  })

  it('повторяет запрос только один раз', async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, notValid))
      .mockResolvedValueOnce(json(200, { access: 'new-access', refresh: 'new-refresh' }))
      .mockResolvedValueOnce(json(401, notValid))

    await expect(api.get('users/me')).rejects.toMatchObject({ status: 401 })
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('если обновить не вышло, стирает токены и зовёт обработчик выхода', async () => {
    const signedOut = vi.fn<() => void>()
    setSignedOutHandler(signedOut)
    respond(401, notValid)

    await expect(Promise.all([api.get('users/me'), api.get('candidates')])).rejects.toBeInstanceOf(
      ApiError,
    )

    expect(tokens.has()).toBe(false)
    expect(tokens.refresh()).toBeNull()
    expect(signedOut).toHaveBeenCalledTimes(1)
  })

  it('401 с другим кодом не запускает обновление', async () => {
    fetchMock.mockResolvedValue(
      json(401, { detail: 'Нет учётных данных', code: 'not_authenticated' }),
    )

    await expect(api.get('users/me')).rejects.toMatchObject({ code: 'not_authenticated' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(tokens.has()).toBe(true)
  })

  it('сбой сервера при обновлении не разлогинивает', async () => {
    const signedOut = vi.fn<() => void>()
    setSignedOutHandler(signedOut)
    fetchMock.mockResolvedValueOnce(json(401, notValid)).mockResolvedValueOnce(json(502))

    await expect(api.get('users/me')).rejects.toMatchObject({ status: 502 })

    expect(tokens.refresh()).toBe('old-refresh')
    expect(signedOut).not.toHaveBeenCalled()
  })
})

describe('разбор ошибок', () => {
  it('detail и code', async () => {
    respond(409, { detail: 'Кандидат в работе у anna', code: 'conflict' })

    const error = await failure(api.post('candidates/1/take'))

    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({
      status: 409,
      code: 'conflict',
      detail: 'Кандидат в работе у anna',
    })
    expect(error.fields).toEqual({})
  })

  it('ошибки полей, вложенные и non_field_errors', async () => {
    fetchMock.mockResolvedValue(
      json(400, {
        artist: ['Укажите исполнителя'],
        fields: { title: ['Слишком длинное'] },
        tracks: [{}, { title: ['Пусто'] }],
        non_field_errors: ['Нельзя так'],
      }),
    )

    const error = await failure(api.put('candidates/1/selection', {}))

    expect(error.fields).toEqual({
      artist: ['Укажите исполнителя'],
      'fields.title': ['Слишком длинное'],
      'tracks.1.title': ['Пусто'],
      non_field_errors: ['Нельзя так'],
    })
    expect(error.detail).toBe('Нельзя так')
  })

  it('голый массив строк', async () => {
    respond(400, ['Нельзя заблокировать самого себя.'])

    const error = await failure(api.post('users/1/block'))

    expect(error.messages).toEqual(['Нельзя заблокировать самого себя.'])
    expect(error.detail).toBe('Нельзя заблокировать самого себя.')
    expect(error.fields).toEqual({})
  })

  it('ответ не в JSON и обрыв связи получают понятный текст', async () => {
    fetchMock.mockResolvedValueOnce(new Response('<html>Bad gateway</html>', { status: 502 }))
    await expect(api.get('users/me')).rejects.toMatchObject({
      status: 502,
      detail: 'Ошибка сервера',
    })

    fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await expect(api.get('users/me')).rejects.toMatchObject({
      status: 0,
      detail: 'Нет связи с сервером',
    })
  })
})

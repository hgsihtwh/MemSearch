// Клиент API MemSearch. fetch и хранилище передаются снаружи, поэтому проверяется в Node.
export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

/** Адрес сервера без пути; http — только для этого компьютера. */
export function serverOrigin(text) {
  let url
  try {
    url = new URL(text.trim())
  } catch {
    throw new Error('Введите адрес сервера полностью, например https://memsearch.example')
  }
  const local = url.hostname === 'localhost' || url.hostname === '127.0.0.1'
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && local)) {
    throw new Error('Адрес сервера должен начинаться с https://')
  }
  return url.origin
}

export function createApi({ fetch, storage }) {
  let refreshing = null

  async function request(server, path, { token, body } = {}) {
    let response
    try {
      response = await fetch(`${server}/api/v1${path}`, {
        method: 'POST',
        credentials: 'omit',
        headers: {
          ...(body && { 'Content-Type': 'application/json' }),
          ...(token && { Authorization: `Bearer ${token}` }),
        },
        ...(body && { body: JSON.stringify(body) }),
      })
    } catch {
      throw new ApiError(0, 'Сервер не отвечает. Проверьте адрес и подключение.')
    }
    const data = response.status === 204 ? null : await response.json().catch(() => null)
    if (!response.ok) throw new ApiError(response.status, data?.message ?? `Ошибка сервера (${response.status})`)
    return data
  }

  const save = (server, session) => storage.set({
    server,
    tokens: { access: session.access_token, refresh: session.refresh_token },
  })

  async function refresh() {
    const { server, tokens } = await storage.get(['server', 'tokens'])
    if (!tokens) throw new ApiError(401, 'Войдите в аккаунт')
    try {
      await save(server, await request(server, '/auth/refresh', { body: { refresh_token: tokens.refresh } }))
    } catch (error) {
      if (error.status === 401) {
        await storage.remove('tokens')
        throw new ApiError(401, 'Сессия закончилась. Войдите снова.')
      }
      throw error
    }
  }

  return {
    async login(server, email, password) {
      try {
        await save(server, await request(server, '/auth/login', { body: { email, password } }))
      } catch (error) {
        throw error.status === 401 ? new ApiError(401, 'Неверная почта или пароль') : error
      }
    },

    async logout() {
      const { server, tokens } = await storage.get(['server', 'tokens'])
      await storage.remove('tokens')
      if (tokens) await request(server, '/auth/logout', { token: tokens.access }).catch(() => {})
    },

    /** POST с токеном; при 401 один раз обновляет сессию и повторяет запрос. */
    async post(path, body) {
      const { server, tokens } = await storage.get(['server', 'tokens'])
      if (!tokens) throw new ApiError(401, 'Войдите в аккаунт')
      try {
        return await request(server, path, { token: tokens.access, body })
      } catch (error) {
        if (error.status !== 401) throw error
      }
      // Refresh-токен одноразовый: одновременные запросы ждут одно обновление.
      refreshing ??= refresh().finally(() => { refreshing = null })
      await refreshing
      const fresh = await storage.get('tokens')
      return request(server, path, { token: fresh.tokens.access, body })
    },
  }
}

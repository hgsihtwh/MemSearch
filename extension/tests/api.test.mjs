import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createApi, serverOrigin } from '../api.js'

function memory(data = {}) {
  return {
    data,
    get: async () => ({ ...data }),
    set: async (values) => { Object.assign(data, values) },
    remove: async (key) => { delete data[key] },
  }
}
const reply = (status, body) => ({ ok: status < 400, status, json: async () => body })
const session = (n) => ({ access_token: `a${n}`, refresh_token: `r${n}` })

test('адрес сервера: https или этот компьютер', () => {
  assert.equal(serverOrigin(' https://mem.example/login '), 'https://mem.example')
  assert.equal(serverOrigin('http://localhost:8000'), 'http://localhost:8000')
  assert.throws(() => serverOrigin('http://mem.example'), /https/)
  assert.throws(() => serverOrigin('mem'), /полностью/)
})

test('после входа сохраняются только токены', async () => {
  const storage = memory()
  const api = createApi({ storage, fetch: async () => reply(200, session(1)) })
  await api.login('http://localhost:8000', 'a@b.c', 'secret-pass')
  assert.deepEqual(storage.data, { server: 'http://localhost:8000', tokens: { access: 'a1', refresh: 'r1' } })
})

test('параллельные запросы обновляют сессию один раз', async () => {
  const storage = memory({ server: 'https://s', tokens: { access: 'a1', refresh: 'r1' } })
  let refreshes = 0
  const api = createApi({
    storage,
    fetch: async (url, { headers }) => {
      if (url.endsWith('/auth/refresh')) {
        refreshes += 1
        return reply(200, session(2))
      }
      return headers.Authorization === 'Bearer a2' ? reply(200, { id: 1 }) : reply(401, { message: 'нет' })
    },
  })
  await Promise.all([api.post('/imports', {}), api.post('/imports', {})])
  assert.equal(refreshes, 1)
})

test('отозванная сессия удаляется, сбой сети — нет', async () => {
  const tokens = { access: 'a1', refresh: 'r1' }
  const revoked = memory({ server: 'https://s', tokens })
  await assert.rejects(createApi({ storage: revoked, fetch: async () => reply(401, {}) }).post('/imports', {}), /Войдите снова/)
  assert.equal(revoked.data.tokens, undefined)
  const offline = memory({ server: 'https://s', tokens })
  await assert.rejects(createApi({ storage: offline, fetch: async () => { throw new TypeError() } }).post('/imports', {}), /не отвечает/)
  assert.deepEqual(offline.data.tokens, tokens)
})

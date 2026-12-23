// Сценарий страницы и фоновый сценарий вместе; Chrome, страница и сервер подменены.
import assert from 'node:assert/strict'
import { test } from 'node:test'
import '../collect.js'

const PAGE = 'https://www.tiktok.com/@me'
const listeners = { background: null, content: null }
const stored = { server: 'https://s', tokens: { access: 'a1', refresh: 'r1' } }
let visible = 0
let pauseAfter = Infinity
let onSaved = true
let requests = []
let server

const anchor = (n) => ({ href: `${PAGE}/video/${n}` })
globalThis.location = new URL(PAGE)
globalThis.window = { scrollTo: () => { visible = Math.min(visible + 30, 130) } }
globalThis.document = {
  hidden: false,
  documentElement: { scrollHeight: 0 },
  querySelector: () => null,
  querySelectorAll: (selector) => onSaved && selector.includes('favorites-item')
    ? Array.from({ length: visible }, (_, i) => ({ querySelectorAll: () => [anchor(i + 1)] })) : [],
}
const nativeTimeout = globalThis.setTimeout
globalThis.setTimeout = (run) => nativeTimeout(run, 0)

const deliver = (listener, message) => new Promise((resolve) => listener(message, { id: 'ext' }, resolve))
let loading = 'background'
globalThis.chrome = {
  runtime: {
    id: 'ext',
    onMessage: { addListener: (listener) => { listeners[loading] = listener } },
    sendMessage: (message) => deliver(listeners.background, structuredClone(message)),
  },
  storage: { local: {
    setAccessLevel: async () => {},
    get: async () => structuredClone(stored),
    set: async (values) => { Object.assign(stored, structuredClone(values)) },
    remove: async (key) => { delete stored[key] },
  } },
  tabs: { sendMessage: (_tab, message) => deliver(listeners.content, message) },
}
globalThis.fetch = async (url, { body }) => {
  const data = JSON.parse(body)
  requests.push([new URL(url).pathname, data])
  if (data.urls) {
    server.sent += data.urls.length
    server.cursor = data.cursor ?? server.cursor
    if (server.sent >= pauseAfter) await deliver(listeners.content, { type: 'stop' })
  } else server ??= { id: 'imp', platform: data.platform, scope: data.scope, sent: 0, cursor: null }
  return { ok: true, status: 200, json: async () => ({ ...server }) }
}
await import('../background.js')
loading = 'content'
await import('../content.js')

const start = (scope) => chrome.runtime.sendMessage({ type: 'start', tabId: 1, platform: 'tiktok', scope })
async function settled() {
  while (stored.transfer.status === 'running') await new Promise((resolve) => setImmediate(resolve))
  while ((await deliver(listeners.content, { type: 'check' })).running) await new Promise((r) => setImmediate(r))
  return stored.transfer
}

test('пауза и продолжение переносят каждый ролик один раз', async () => {
  visible = 30
  pauseAfter = 50
  assert.deepEqual(await start('all'), { ok: true })
  assert.equal((await settled()).status, 'paused')
  assert.equal(stored.transfer.sent, 50)
  pauseAfter = Infinity
  visible = 30
  await start('all')
  const done = await settled()
  assert.deepEqual([done.status, done.sent, done.found], ['done', 130, 130])
  const urls = requests.flatMap(([, data]) => data.urls ?? [])
  assert.equal(new Set(urls).size, 130)
  assert.equal(urls.length, 130)
  assert.ok(requests.every(([, data]) => (data.urls ?? []).length <= 100))
  assert.deepEqual(requests.at(-1), ['/api/v1/imports/imp/batches', { urls: [], finished: true }])
})

test('на чужой странице перенос не завершается пустым', async () => {
  onSaved = false
  server = undefined
  requests = []
  await start('all')
  const result = await settled()
  assert.equal(result.status, 'paused')
  assert.match(result.message, /не нашлось/)
  assert.equal(requests.length, 1)
})

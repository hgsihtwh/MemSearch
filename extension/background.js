import { createApi } from './api.js'

const storage = chrome.storage.local
// Страницы сайтов и сценарии на них не должны видеть токены.
void storage.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' })
const api = createApi({ fetch: (...args) => fetch(...args), storage })
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

async function update(changes) {
  const { transfer } = await storage.get('transfer')
  await storage.set({ transfer: { ...transfer, ...changes } })
}

/** Временный сбой повторяем: сервер не создаёт дубликаты. */
async function sendBatch(importId, body) {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await api.post(`/imports/${importId}/batches`, body)
    } catch (error) {
      const temporary = error.status === 0 || error.status === 429 || error.status >= 500
      if (!temporary || attempt === 2) throw error
      await wait(2000 * 2 ** attempt)
    }
  }
}

const handlers = {
  login: ({ server, email, password }) => api.login(server, email, password),
  logout: () => api.logout(),

  async start({ tabId, platform, scope }) {
    const session = await api.post('/imports', { platform, scope })
    await storage.set({
      transfer: {
        tabId, platform, scope: session.scope, sent: session.sent, found: session.sent,
        status: 'running', message: '',
      },
    })
    const answer = await chrome.tabs.sendMessage(tabId, { type: 'start', session })
    if (!answer?.ok) throw new Error('Перенос на этой странице уже идёт.')
  },

  async batch({ importId, urls, cursor, found }) {
    const { sent } = await sendBatch(importId, { urls, cursor })
    await update({ sent, found })
  },

  async finish({ importId, found }) {
    const { sent } = await sendBatch(importId, { urls: [], finished: true })
    await update({ sent, found, status: 'done', message: '' })
  },

  paused: ({ message = '' }) => update({ status: 'paused', message }),
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  const handler = handlers[message.type]
  if (sender.id !== chrome.runtime.id || !handler) return false
  handler(message).then(
    () => reply({ ok: true }),
    (error) => reply({ ok: false, message: error.message }),
  )
  return true
})

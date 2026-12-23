import { serverOrigin } from './api.js'

const $ = (id) => document.getElementById(id)
const { platformOf } = globalThis.MemSearchCollect
const LOCAL = 'http://localhost:8000'
let tab = null
let page = { platform: null, saved: false, running: false }

const showError = (text = '') => { $('error').textContent = text }

async function ask(message) {
  const answer = await chrome.runtime.sendMessage(message)
  if (!answer?.ok) throw new Error(answer?.message ?? 'Расширение не ответило')
}

async function inspectPage() {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  const platform = platformOf(tab?.url ?? '')
  if (!platform) return { platform: null, saved: false, running: false }
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['collect.js', 'content.js'] })
  return { platform, ...await chrome.tabs.sendMessage(tab.id, { type: 'check' }) }
}

/** Вкладку могли закрыть или обновить: тогда перенос стоит, хотя пометка осталась. */
async function isAlive(transfer) {
  try {
    return (await chrome.tabs.sendMessage(transfer.tabId, { type: 'check' })).running
  } catch {
    return false
  }
}

async function render() {
  const { tokens, server, transfer } = await chrome.storage.local.get(['tokens', 'server', 'transfer'])
  $('login').hidden = Boolean(tokens)
  $('transfer').hidden = !tokens
  if (!tokens) {
    const field = $('login').elements.server
    if (!field.value) field.value = server ?? LOCAL
    return
  }
  const running = transfer?.status === 'running' && await isAlive(transfer)
  const paused = Boolean(transfer) && !running && transfer.status !== 'done'
  $('page').textContent = running ? 'Перенос идёт. Не закрывайте и не сворачивайте вкладку с роликами.'
    : !page.platform ? 'Откройте «Избранное» в TikTok или сохранённые клипы VK.'
      : !page.saved ? 'Это не страница с сохранёнными роликами. Откройте «Избранное» и нажмите на значок расширения снова.'
        : `Можно переносить из ${page.platform === 'vk' ? 'VK' : 'TikTok'}.`
  $('scope').hidden = running || paused
  // В ссылке VK нет даты, поэтому отобрать ролики за год нельзя.
  const year = document.querySelector('[value="year"]')
  year.disabled = page.platform === 'vk'
  if (year.disabled && year.checked) document.querySelector('[value="last200"]').checked = true
  $('progress').hidden = !transfer
  if (transfer) {
    const total = Math.max(transfer.found, transfer.sent)
    $('bar').max = Math.max(total, 1)
    $('bar').value = transfer.sent
    const state = running ? '' : transfer.status === 'done' ? ' Готово.' : ' Перенос остановлен.'
    $('count').textContent = `Перенесено ${transfer.sent} из ${total}.${state}`
    if (paused && transfer.message) showError(transfer.message)
  }
  $('start').hidden = running
  $('start').disabled = !page.saved
  $('start').textContent = paused ? 'Продолжить' : 'Перенести'
  $('pause').hidden = !running
}

/** Выполнить действие кнопки, показать ошибку и обновить окно. */
async function act(button, action) {
  button.disabled = true
  showError()
  try {
    await action()
  } catch (error) {
    showError(error.message)
  }
  button.disabled = false
  await render()
}

$('login').addEventListener('submit', (event) => {
  event.preventDefault()
  const form = event.currentTarget
  void act(form.querySelector('button'), async () => {
    const server = serverOrigin(form.elements.server.value)
    // Первый вызов в обработчике: Chrome разрешает запрос прав только сразу после нажатия.
    if (!await chrome.permissions.request({ origins: [`${new URL(server).protocol}//${new URL(server).hostname}/*`] })) {
      throw new Error('Без доступа к серверу перенос не работает.')
    }
    await ask({ type: 'login', server, email: form.elements.email.value.trim(), password: form.elements.password.value })
    form.elements.password.value = ''
  })
})
$('start').addEventListener('click', (event) => void act(event.currentTarget, () => ask({
  type: 'start', tabId: tab.id, platform: page.platform,
  scope: document.querySelector('[name="scope"]:checked').value,
})))
$('pause').addEventListener('click', (event) => void act(event.currentTarget, async () => {
  const { transfer } = await chrome.storage.local.get('transfer')
  await chrome.tabs.sendMessage(transfer.tabId, { type: 'stop' })
}))
$('logout').addEventListener('click', (event) => void act(event.currentTarget, async () => {
  const { transfer } = await chrome.storage.local.get('transfer')
  if (transfer) await chrome.tabs.sendMessage(transfer.tabId, { type: 'stop' }).catch(() => {})
  await ask({ type: 'logout' })
  await chrome.storage.local.remove('transfer')
}))
chrome.storage.onChanged.addListener(() => void render())

try {
  page = await inspectPage()
} catch {
  showError('Не удалось прочитать страницу. Обновите её и попробуйте снова.')
}
await render()

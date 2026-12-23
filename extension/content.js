// Прокручивает «Избранное» и передаёт ссылки фоновому сценарию. Токенов и доступа к API здесь нет.
(() => {
  if (globalThis.memSearchTransfer) return
  const { createQueue, parseLink, platformOf } = globalThis.MemSearchCollect
  const BATCH = 50
  const PAUSE_MS = 1500
  const IDLE_LIMIT = 8
  const SAVED = /избранн|сохран[её]нн|закладк|favou?rites|saved|bookmarks/i
  const state = { running: false, stop: false }
  globalThis.memSearchTransfer = state
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

  /** Область с сохранёнными роликами или null, если открыта другая страница. */
  function savedArea() {
    if (platformOf(location.href) === 'tiktok') {
      const items = document.querySelectorAll('[data-e2e="favorites-item"]')
      if (items.length) return [...items]
    }
    const active = document.querySelectorAll('[role="tab"][aria-selected="true"], [aria-current="page"], h1, h2')
    const titled = [...active].some((node) => SAVED.test(node.textContent ?? ''))
    return titled || SAVED.test(location.pathname + location.search) ? [document.body] : null
  }

  function visibleLinks() {
    return (savedArea() ?? []).flatMap((area) =>
      [...area.querySelectorAll('a[href]')].map((a) => parseLink(a.href, location.href)).filter(Boolean))
  }

  async function send(message) {
    const answer = await chrome.runtime.sendMessage(message)
    if (!answer?.ok) throw new Error(answer?.message ?? 'Расширение не ответило. Продолжите перенос ещё раз.')
    return answer
  }

  async function transfer(session) {
    const queue = createQueue(session)
    async function flush(force) {
      for (let batch = queue.take(BATCH, force); batch && !state.stop; batch = queue.take(BATCH, force)) {
        await send({ type: 'batch', importId: session.id, found: queue.found(), ...batch })
      }
    }
    let idle = 0
    while (!state.stop && !queue.full() && idle < IDLE_LIMIT) {
      if (document.querySelector('[class*="captcha" i], [id*="captcha" i]')) {
        throw new Error('Сайт просит подтвердить, что вы не робот. Пройдите проверку и продолжите перенос.')
      }
      // В скрытой вкладке список не подгружается: ждём, а не считаем его законченным.
      if (!document.hidden) {
        idle = queue.add(visibleLinks()) ? 0 : idle + 1
        await flush(false)
        window.scrollTo({ top: document.documentElement.scrollHeight })
      }
      await sleep(PAUSE_MS)
    }
    if (state.stop) return send({ type: 'paused' })
    if (!queue.found()) throw new Error('На странице не нашлось роликов.')
    queue.endOfList()
    await flush(true)
    if (state.stop) return send({ type: 'paused' })
    return send({ type: 'finish', importId: session.id, found: queue.found() })
  }

  chrome.runtime.onMessage.addListener((message, _sender, reply) => {
    if (message.type === 'check') reply({ saved: savedArea() !== null, running: state.running })
    if (message.type === 'stop') {
      state.stop = true
      reply({ ok: true })
    }
    if (message.type === 'start') {
      reply({ ok: !state.running })
      if (state.running) return
      state.running = true
      state.stop = false
      transfer(message.session)
        .catch((error) => chrome.runtime.sendMessage({ type: 'paused', message: error.message }))
        .catch(() => {}) // расширение обновили или выключили
        .finally(() => { state.running = false })
    }
  })
})()

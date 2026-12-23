// Чистые функции: разбор ссылок и очередь отправки. Без доступа к странице и сети.
// Обычный скрипт (не модуль): его подключают и на страницу, и в тесты Node.
globalThis.MemSearchCollect = (() => {
  const YEAR_MS = 365 * 24 * 60 * 60 * 1000
  const LAST_LIMIT = 200
  const VK_HOSTS = new Set(['vk.com', 'vk.ru', 'vkvideo.ru'])

  function platformOf(address) {
    try {
      const host = new URL(address).hostname.replace(/^(www|m)\./, '')
      if (host === 'tiktok.com') return 'tiktok'
      if (VK_HOSTS.has(host)) return 'vk'
    } catch { /* не адрес */ }
    return null
  }

  /** Ссылка на ролик в едином виде или null. */
  function parseLink(href, base) {
    let url
    try {
      url = new URL(href, base)
    } catch {
      return null
    }
    const platform = platformOf(url.href)
    if (platform === 'tiktok') {
      const found = url.pathname.match(/^\/@([^/]+)\/video\/(\d+)\/?$/)
      return found && { id: found[2], url: `https://www.tiktok.com/@${found[1]}/video/${found[2]}` }
    }
    if (platform === 'vk') {
      for (const part of [url.pathname, url.searchParams.get('z') ?? '']) {
        const found = part.match(/(?:^|\/)clip(-?\d+_\d+)/)
        if (found) return { id: found[1], url: `https://vk.com/clip${found[1]}` }
      }
    }
    return null
  }

  /** Время публикации TikTok: старшие 32 бита ID — секунды Unix. */
  function tiktokPublishedAt(id) {
    return Number(BigInt(id) >> 32n) * 1000
  }

  /**
   * Очередь отправки. Ролики идут в порядке страницы: сначала недавно сохранённые.
   * cursor — ID последнего отправленного ролика; всё до него включительно пропускается.
   */
  function createQueue({ platform, scope, cursor = null, sent = 0, now = Date.now() }) {
    const seen = new Set()
    let skipped = [] // ролики до cursor; понадобятся, если его больше нет на странице
    let waiting = []
    let resuming = Boolean(cursor)
    let room = scope === 'last200' ? Math.max(LAST_LIMIT - sent, 0) : Infinity

    function add(links) {
      let fresh = 0
      for (const link of links) {
        if (seen.has(link.id)) continue
        seen.add(link.id)
        fresh += 1
        if (scope === 'year' && platform === 'tiktok' && tiktokPublishedAt(link.id) < now - YEAR_MS) continue
        if (resuming) {
          if (link.id === cursor) {
            resuming = false
            skipped = []
          } else skipped.push(link)
        } else waiting.push(link)
      }
      return fresh
    }

    /** Список закончился, а cursor не встретился: отправляем всё, сервер отсеет повторы. */
    function endOfList() {
      if (!resuming) return
      resuming = false
      waiting = skipped
      skipped = []
    }

    /** Следующая пачка; неполная — только при force. */
    function take(size, force = false) {
      const count = Math.min(size, room, waiting.length)
      if (!count || (count < size && count < room && !force)) return null
      const batch = waiting.splice(0, count)
      room -= count
      return { urls: batch.map(({ url }) => url), cursor: batch.at(-1).id }
    }

    return { add, endOfList, take, found: () => seen.size, full: () => room === 0 }
  }

  return { createQueue, parseLink, platformOf, tiktokPublishedAt }
})()

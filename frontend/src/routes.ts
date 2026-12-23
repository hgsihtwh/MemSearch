import type { Group } from './api'

export function searchHref(query: string, spaceId?: string) {
  const params = new URLSearchParams({ q: query })
  if (spaceId) params.set('space', spaceId)
  return `/search?${params}`
}

/** Номер темы и UUID подборки различаются приставкой: auto-12, manual-<uuid>. */
export function groupKey(group: Pick<Group, 'kind' | 'id'>) {
  return `${group.kind}-${group.id}`
}

export function spaceFilter(spaceId?: string | null): { topic_id?: number; playlist_id?: string } {
  if (spaceId?.startsWith('auto-')) return { topic_id: Number(spaceId.slice(5)) }
  if (spaceId?.startsWith('manual-')) return { playlist_id: spaceId.slice(7) }
  return {}
}

export function spaceHref(id: string) {
  return `/spaces/${encodeURIComponent(id)}`
}

export function videoHref(id: number, { query, spaceId }: { query?: string; spaceId?: string } = {}) {
  const params = new URLSearchParams()
  if (query) params.set('q', query)
  if (spaceId) params.set('space', spaceId)
  return params.size ? `/videos/${id}?${params}` : `/videos/${id}`
}

export function idFromPath(pathname: string, collection: 'videos' | 'spaces') {
  const [base, id, ...extra] = pathname.replace(/\/$/, '').slice(1).split('/')
  if (base !== collection || !id || extra.length) return ''
  try {
    return decodeURIComponent(id)
  } catch {
    return ''
  }
}

/** Только внутренний адрес: иначе после входа можно было бы увести на чужой сайт. */
export function safeNext(value: string | null) {
  if (!value) return '/'
  try {
    const url = new URL(value, window.location.origin)
    return url.origin === window.location.origin && value.startsWith('/') ? url.pathname + url.search : '/'
  } catch {
    return '/'
  }
}

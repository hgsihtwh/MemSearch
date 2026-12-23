import { useCallback, useState } from 'react'
import { errorText, type Page } from './api'
import { useLoad } from './useLoad'

type LoadPage<T> = (cursor: string | null, signal?: AbortSignal) => Promise<Page<T>>

/** Список с догрузкой по курсору. */
export function usePages<T>(loadPage: LoadPage<T>) {
  const first = useLoad(useCallback((signal: AbortSignal) => loadPage(null, signal), [loadPage]))
  const [extra, setExtra] = useState<{ first?: Page<T>; items: T[]; cursor?: string | null }>({ items: [] })
  const [pending, setPending] = useState(false)
  const [moreError, setMoreError] = useState('')

  const mine = first.data && extra.first === first.data
  const cursor = mine ? extra.cursor : first.data?.next_cursor
  const items = [...(first.data?.items ?? []), ...(mine ? extra.items : [])]

  async function more() {
    if (!cursor || pending) return
    setPending(true)
    setMoreError('')
    try {
      const page = await loadPage(cursor)
      setExtra({ first: first.data, items: [...(mine ? extra.items : []), ...page.items], cursor: page.next_cursor })
    } catch (failure) {
      setMoreError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  return { ...first, items, total: first.data?.total, hasMore: Boolean(cursor), more, pending, moreError }
}

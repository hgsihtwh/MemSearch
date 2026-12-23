import { useCallback } from 'react'
import { api, getAllGroups, type Page, type SearchHit, type SearchResponse } from '../api'
import { SearchBar } from '../components/SearchBar'
import { LoadError, LoadMore } from '../components/Status'
import { VideoCard } from '../components/VideoCard'
import { VideoGrid } from '../components/VideoGrid'
import { useVideoColumns } from '../components/useVideoColumns'
import { chipTone, videosCount } from '../format'
import { groupKey, searchHref, spaceFilter } from '../routes'
import { useLoad } from '../useLoad'
import { usePages } from '../usePages'
import './SearchResultsPage.css'

export function SearchResultsPage({ query, spaceId }: { query: string; spaceId?: string }) {
  const columns = useVideoColumns()
  const spaces = useLoad(useCallback((signal: AbortSignal) => spaceId ? getAllGroups(signal) : Promise.resolve([]), [spaceId]))
  const space = spaces.data?.find((item) => groupKey(item) === spaceId)
  const list = usePages<SearchHit>(useCallback((cursor, signal): Promise<Page<SearchHit> & Pick<SearchResponse, 'suggestions'>> => {
    if (!query) return Promise.resolve({ items: [], total: 0 })
    return api<SearchResponse>('/search', {
      method: 'POST',
      body: { q: query, limit: 20, ...spaceFilter(spaceId), ...(cursor && { cursor }) },
      signal,
    })
  }, [query, spaceId]))
  const suggestions = (list.data as Partial<SearchResponse> | undefined)?.suggestions ?? []
  const total = list.total ?? list.items.length

  return (
    <main className="home search-results">
      <header className="search-results__heading">
        <div className="search-results__title">
          <h1>Результаты</h1>
          {total > 0 && <span className="tag tag--brand">{videosCount(total)}</span>}
        </div>
        <p className="search-results__status" role="status">
          {!query ? 'Опишите ролик, который хотите найти.'
            : list.loading ? 'Ищем…'
              : list.data && (total ? `По запросу «${query}», сначала самые похожие` : `По запросу «${query}» ничего не нашли`)}
        </p>
      </header>
      <SearchBar query={query} spaceId={spaceId} />
      {spaceId && (
        <div className="search-results__scope">
          <span className={space ? `space-chip space-chip--${chipTone(space.name)}` : 'space-chip'}>
            {space?.name ?? (spaces.loading ? 'Подборка' : 'Подборка не найдена')}
          </span>
          <a href={searchHref(query)}>Искать во всех роликах</a>
        </div>
      )}
      <section className="search-results__list" aria-label="Найденные ролики">
        {list.error && <LoadError message={list.error} onRetry={list.reload} />}
        {query && list.data && !list.items.length && (
          <div className="state">
            <p>Попробуйте описать ролик другими словами или искать во всей коллекции.</p>
            {suggestions.length > 0 && (
              <ul className="chips">
                {suggestions.map((text) => <li key={text}><a className="space-chip" href={searchHref(text, spaceId)}>{text}</a></li>)}
              </ul>
            )}
          </div>
        )}
        {list.items.length > 0 && (
          <VideoGrid columns={columns}>
            {list.items.map(({ clip, match }) => (
              <VideoCard key={clip.id} video={clip} match={match} query={query} spaceId={spaceId} />
            ))}
          </VideoGrid>
        )}
        <LoadMore list={list} />
      </section>
    </main>
  )
}

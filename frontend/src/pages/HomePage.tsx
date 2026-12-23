import { useCallback, useEffect, useRef, useState } from 'react'
import { api, getAllGroups, type Clip, type Page, type Platform } from '../api'
import { SearchBar } from '../components/SearchBar'
import { LoadError, Loading, LoadMore } from '../components/Status'
import { VideoCard } from '../components/VideoCard'
import { VideoGrid } from '../components/VideoGrid'
import { useVideoColumns } from '../components/useVideoColumns'
import { chipTone, platformNames, videosCount } from '../format'
import { groupKey, spaceFilter } from '../routes'
import { useLoad } from '../useLoad'
import { usePages } from '../usePages'

const platforms = ['vk', 'tiktok'] as const
const sorts = { newest: 'Сначала новые', oldest: 'Сначала старые', updated: 'Недавно обновлённые' }
type Sort = keyof typeof sorts

const loadGroups = (signal: AbortSignal) => getAllGroups(signal)
const loadRecent = (signal: AbortSignal) => api<Page<Clip>>('/clips', { params: { sort: 'updated', limit: 6 }, signal })

export function HomePage() {
  const filters = useRef<HTMLDivElement>(null)
  const columns = useVideoColumns()
  const [sort, setSort] = useState<Sort>('newest')
  const [sources, setSources] = useState<readonly Platform[]>(platforms)
  const [spaceId, setSpaceId] = useState('')
  const spaces = useLoad(loadGroups)
  const recent = useLoad(loadRecent)
  const list = usePages<Clip>(useCallback((cursor, signal) => api('/clips', {
    params: {
      sort,
      platforms: sources.length < platforms.length ? sources : undefined,
      ...spaceFilter(spaceId),
      cursor,
      limit: 30,
    },
    signal,
  }), [sort, sources, spaceId]))

  useEffect(() => {
    function closeOutsideDropdown(event: PointerEvent) {
      const target = event.target
      if (!(target instanceof Node)) return
      filters.current?.querySelectorAll<HTMLDetailsElement>('details[open]').forEach((dropdown) => {
        if (!dropdown.contains(target)) dropdown.open = false
      })
    }

    document.addEventListener('pointerdown', closeOutsideDropdown)
    return () => document.removeEventListener('pointerdown', closeOutsideDropdown)
  }, [])

  const filtered = Boolean(spaceId) || sources.length < platforms.length
  const sourceLabel = platforms.filter((platform) => sources.includes(platform)).map((platform) => platformNames[platform]).join(', ')

  return (
    <main className="home">
      <header className="home__heading">
        <h1>Все ролики</h1>
        <p>{list.data ? videosCount(list.total ?? list.items.length) : ' '}</p>
      </header>
      <SearchBar spaceId={spaceId} />
      <div ref={filters} className="home-filters" role="group" aria-label="Фильтры коллекции">
        <div className="home-filters__selects">
          <details className="home-dropdown">
            <summary>{sorts[sort]}</summary>
            <div className="home-dropdown__panel" role="group" aria-label="Порядок">
              {(Object.keys(sorts) as Sort[]).map((value) => (
                <button key={value} type="button" aria-pressed={sort === value} onClick={(event) => {
                  setSort(value)
                  event.currentTarget.closest('details')?.removeAttribute('open')
                }}>{sorts[value]}</button>
              ))}
            </div>
          </details>
          <details className="home-dropdown">
            <summary>Источник: {sourceLabel}</summary>
            <div className="home-dropdown__panel" role="group" aria-label="Источники">
              {platforms.map((platform) => (
                <label key={platform}>
                  <input
                    type="checkbox"
                    checked={sources.includes(platform)}
                    disabled={sources.length === 1 && sources.includes(platform)}
                    onChange={(event) => {
                      const checked = event.target.checked
                      setSources((current) => checked ? [...current, platform] : current.filter((item) => item !== platform))
                    }}
                  />
                  {platformNames[platform]}
                </label>
              ))}
            </div>
          </details>
        </div>
        {Boolean(spaces.data?.length) && (
          <div className="home-filters__spaces" role="group" aria-label="Подборки">
            <button type="button" className="space-chip" aria-pressed={!spaceId} onClick={() => setSpaceId('')}>Все</button>
            {spaces.data?.map((space) => {
              const key = groupKey(space)
              return (
                <button
                  type="button"
                  key={key}
                  className={`space-chip space-chip--${chipTone(space.name)}`}
                  aria-pressed={spaceId === key}
                  onClick={() => setSpaceId(key)}
                >
                  {space.name}
                </button>
              )
            })}
          </div>
        )}
      </div>
      {!filtered && sort === 'newest' && Boolean(recent.data?.items.length) && (
        <section className="recent" aria-labelledby="recent-title">
          <h2 id="recent-title">Недавно обновлённые</h2>
          <div className="recent__track">
            {recent.data?.items.map((video) => <VideoCard key={video.id} video={video} />)}
          </div>
        </section>
      )}
      <section className="collection" aria-labelledby="collection-title">
        <h2 id="collection-title">Все ролики</h2>
        {list.loading && <Loading />}
        {list.error && <LoadError message={list.error} onRetry={list.reload} />}
        {list.data && !list.items.length && (filtered
          ? <p className="state" role="status">По этим фильтрам роликов нет.</p>
          : (
            <div className="state">
              <h2>Здесь появятся ваши ролики</h2>
              <p>Вставьте ссылку на ролик TikTok или VK, и его можно будет найти по описанию.</p>
              <a className="button" href="/add">Добавить ролик</a>
            </div>
          ))}
        {list.items.length > 0 && (
          <VideoGrid columns={columns}>
            {list.items.map((video) => <VideoCard key={video.id} video={video} spaceId={spaceId || undefined} />)}
          </VideoGrid>
        )}
        <LoadMore list={list} />
      </section>
    </main>
  )
}

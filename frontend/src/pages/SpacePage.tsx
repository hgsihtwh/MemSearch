import { useCallback, useState, type FormEvent } from 'react'
import { api, errorText, getAllGroups, getTags, type Clip } from '../api'
import { SearchBar } from '../components/SearchBar'
import { LoadError, Loading, LoadMore } from '../components/Status'
import { TagBadges } from '../components/TagBadges'
import { VideoCard } from '../components/VideoCard'
import { VideoGrid } from '../components/VideoGrid'
import { useVideoColumns } from '../components/useVideoColumns'
import { videosCount } from '../format'
import { groupKey, spaceFilter } from '../routes'
import { useLoad } from '../useLoad'
import { usePages } from '../usePages'
import './SpacesPage.css'

export function SpacePage({ id }: { id: string }) {
  const columns = useVideoColumns()
  const group = useLoad(useCallback(async (signal: AbortSignal) => {
    const [groups, tags] = await Promise.all([getAllGroups(signal), getTags(signal)])
    const space = groups.find((item) => groupKey(item) === id)
    return { space, tags: tags.filter((tag) => space?.tag_ids.includes(tag.id)) }
  }, [id]))
  const space = group.data?.space
  const known = Boolean(space)
  const list = usePages<Clip>(useCallback((cursor, signal) => known
    ? api('/clips', { params: { ...spaceFilter(id), cursor, limit: 30 }, signal })
    : Promise.resolve({ items: [] }), [id, known]))
  const [mode, setMode] = useState<'view' | 'rename' | 'delete'>('view')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  if (!space) return (
    <main className="home">
      {group.loading && <Loading />}
      {group.error && <LoadError message={group.error} onRetry={group.reload} />}
      {group.data && <div className="state"><h1>Подборка не найдена</h1><a className="button" href="/spaces">Все подборки</a></div>}
    </main>
  )

  const path = space.kind === 'auto' ? `/topics/${space.id}` : `/playlists/${space.id}`

  async function run(action: () => Promise<unknown>) {
    setPending(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  function rename(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = String(new FormData(event.currentTarget).get('name')).trim()
    if (name) void run(async () => {
      await api(path, { method: 'PATCH', body: { name } })
      setMode('view')
      group.reload()
    })
  }

  return (
    <main className="home">
      <header className="spaces-heading">
        <div className="spaces-heading__title">
          <a className="spaces-heading__back" href="/spaces" aria-label="Ко всем подборкам">
            <img src="/assets/video-back.svg" alt="" />
          </a>
          <h1>{space.name}</h1>
        </div>
        <p>{videosCount(space.clips)}</p>
        <TagBadges tags={group.data?.tags ?? []} />
      </header>
      <div className="spaces-create">
        {mode === 'view' && (
          <div className="actions">
            <button className="button button--secondary" type="button" onClick={() => setMode('rename')}>Переименовать</button>
            {space.kind === 'manual' && <button className="button button--secondary" type="button" onClick={() => setMode('delete')}>Удалить подборку</button>}
          </div>
        )}
        {mode === 'rename' && (
          <form className="inline-form" onSubmit={rename}>
            <input className="field" name="name" aria-label="Название подборки" defaultValue={space.name} maxLength={60} required autoFocus disabled={pending} />
            <button className="button" type="submit" disabled={pending}>Сохранить</button>
            <button className="button button--secondary" type="button" disabled={pending} onClick={() => setMode('view')}>Отмена</button>
          </form>
        )}
        {mode === 'delete' && (
          <div className="confirm" role="group" aria-label="Удаление подборки">
            <p>Удалить подборку «{space.name}»? Ролики останутся в коллекции.</p>
            <div className="actions">
              <button className="button button--danger" type="button" disabled={pending} onClick={() => run(async () => {
                await api(path, { method: 'DELETE' })
                window.location.replace('/spaces')
              })}>Удалить</button>
              <button className="button button--secondary" type="button" disabled={pending} onClick={() => setMode('view')}>Отмена</button>
            </div>
          </div>
        )}
        {error && <p className="form-error" role="alert">{error}</p>}
      </div>
      <SearchBar spaceId={id} />
      <section className="collection" aria-label="Ролики подборки">
        {list.loading && <Loading />}
        {list.error && <LoadError message={list.error} onRetry={list.reload} />}
        {list.data && !list.items.length && <p className="spaces-empty">В подборке пока нет роликов. Добавить ролик можно на его странице.</p>}
        {list.items.length > 0 && (
          <VideoGrid columns={columns}>
            {list.items.map((video) => (
              <VideoCard key={video.id} video={video} spaceId={id}>
                <button className="link-button" type="button" disabled={pending} onClick={() => run(async () => {
                  await api(`${path}/clips/${video.id}`, { method: 'DELETE' })
                  group.reload()
                  list.reload()
                })}>{space.kind === 'auto' ? 'Убрать из темы' : 'Убрать из подборки'}</button>
              </VideoCard>
            ))}
          </VideoGrid>
        )}
        <LoadMore list={list} />
      </section>
    </main>
  )
}

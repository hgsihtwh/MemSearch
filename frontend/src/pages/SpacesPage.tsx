import { useState, type FormEvent } from 'react'
import { api, errorText, getAllGroups, getTags, type Playlist } from '../api'
import { SpaceCard } from '../components/SpaceCard'
import { LoadError, Loading } from '../components/Status'
import { chipTone, plural } from '../format'
import { groupKey, spaceHref } from '../routes'
import { useLoad } from '../useLoad'
import './SpacesPage.css'

const load = async (signal: AbortSignal) => {
  const [spaces, tags] = await Promise.all([getAllGroups(signal), getTags(signal)])
  return { spaces, tags }
}

export function SpacesPage() {
  const { data, error, loading, reload } = useLoad(load)
  const [selected, setSelected] = useState<readonly number[]>([])
  const [creating, setCreating] = useState(false)
  const [pending, setPending] = useState(false)
  const [formError, setFormError] = useState('')

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = String(new FormData(event.currentTarget).get('name')).trim()
    if (!name) return
    setPending(true)
    setFormError('')
    try {
      const playlist = await api<Playlist>('/playlists', { method: 'POST', body: { name } })
      window.location.assign(spaceHref(groupKey(playlist)))
    } catch (failure) {
      setFormError(errorText(failure))
      setPending(false)
    }
  }

  const usage = (id: number) => data?.spaces.filter((space) => space.tag_ids.includes(id)).length ?? 0
  const tags = data?.tags ?? []
  const usedTags = tags.filter(({ id }) => usage(id)).sort((a, b) => usage(b.id) - usage(a.id))
  const shown = data?.spaces.filter((space) => !selected.length || selected.some((id) => space.tag_ids.includes(id))) ?? []

  return (
    <main className="home">
      <header className="spaces-heading">
        <h1>Подборки</h1>
        {data && <p>{plural(data.spaces.length, ['подборка', 'подборки', 'подборок'])}</p>}
      </header>
      <div className="spaces-create">
        {creating ? (
          <form className="inline-form" onSubmit={create}>
            <input className="field" name="name" aria-label="Название подборки" placeholder="Название подборки" maxLength={60} required autoFocus disabled={pending} />
            <button className="button" type="submit" disabled={pending}>{pending ? 'Создаём…' : 'Создать'}</button>
            <button className="button button--secondary" type="button" disabled={pending} onClick={() => setCreating(false)}>Отмена</button>
          </form>
        ) : <button className="button button--secondary" type="button" onClick={() => setCreating(true)}>Новая подборка</button>}
        {formError && <p className="form-error" role="alert">{formError}</p>}
      </div>
      {loading && <Loading />}
      {error && <LoadError message={error} onRetry={reload} />}
      {data && !data.spaces.length && (
        <p className="spaces-empty">Темы появятся сами, когда в коллекции наберётся достаточно роликов. Свою подборку можно создать уже сейчас.</p>
      )}
      {usedTags.length > 0 && (
        <div className="home-filters__spaces spaces-tags" role="group" aria-label="Фильтр по тегам">
          <button type="button" className="space-chip" aria-pressed={!selected.length} onClick={() => setSelected([])}>Все</button>
          {usedTags.map(({ id, name }) => (
            <button
              type="button"
              key={id}
              className={`space-chip space-chip--${chipTone(name)}`}
              aria-pressed={selected.includes(id)}
              onClick={() => setSelected((old) => old.includes(id) ? old.filter((item) => item !== id) : [...old, id])}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <div className="spaces-grid">
        {shown.map((space) => <SpaceCard key={groupKey(space)} space={space} tags={tags} />)}
      </div>
    </main>
  )
}

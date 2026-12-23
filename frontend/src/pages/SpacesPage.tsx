import { useState, type FormEvent } from 'react'
import { api, errorText, getAllGroups, getTags, type Playlist } from '../api'
import { SpaceCard } from '../components/SpaceCard'
import { LoadError, Loading } from '../components/Status'
import { plural } from '../format'
import { groupKey, spaceHref } from '../routes'
import { useLoad } from '../useLoad'
import './SpacesPage.css'

const load = async (signal: AbortSignal) => {
  const [spaces, tags] = await Promise.all([getAllGroups(signal), getTags(signal)])
  return { spaces, tags }
}

export function SpacesPage() {
  const { data, error, loading, reload } = useLoad(load)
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
      <div className="spaces-grid">
        {data?.spaces.map((space) => <SpaceCard key={groupKey(space)} space={space} tags={data.tags} />)}
      </div>
    </main>
  )
}

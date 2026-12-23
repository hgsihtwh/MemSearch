import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { api, errorText, getAllGroups, type ClipDetail, type Highlight } from '../api'
import { Cover } from '../components/Cover'
import { LoadError, Loading } from '../components/Status'
import { chipTone, formatTimestamp, isProcessing, platformNames, sourceNames, statusNames, toneOf } from '../format'
import { groupKey, searchHref, spaceHref } from '../routes'
import { useLoad } from '../useLoad'
import './VideoPage.css'

const reasons: Record<string, string> = {
  removed: 'Оригинал удалён автором.',
  private: 'Автор закрыл доступ к ролику.',
  region_blocked: 'Ролик недоступен в вашем регионе.',
  embed_blocked: 'Платформа не разрешает смотреть этот ролик на других сайтах. Откройте оригинал.',
  network_error: 'Не удалось проверить, доступен ли ролик.',
}

function marked(text: string, highlights: Highlight[]): ReactNode {
  if (!highlights.length) return <span>{text}</span>
  const chars = Array.from(text)
  const parts: ReactNode[] = []
  let position = 0
  for (const { start_char, end_char } of [...highlights].sort((a, b) => a.start_char - b.start_char)) {
    const start = Math.max(position, start_char)
    if (end_char <= start) continue
    parts.push(chars.slice(position, start).join(''), <mark key={start}>{chars.slice(start, end_char).join('')}</mark>)
    position = end_char
  }
  return <span>{parts}{chars.slice(position).join('')}</span>
}

function safeUrl(value: string | null) {
  return value?.startsWith('https://') ? value : undefined
}

function Player({ video }: { video: ClipDetail }) {
  const [playing, setPlaying] = useState(false)
  const embed = video.playback.status === 'unavailable' ? undefined : safeUrl(video.playback.embed_url)
  return (
    <div className="video-player">
      {playing && embed ? (
        <iframe className="video-details__cover video-player__frame" src={embed} title="Плеер платформы" allow="autoplay; encrypted-media; fullscreen; picture-in-picture" allowFullScreen />
      ) : (
        <>
          <Cover className="video-details__cover" src={video.thumbnail_url} />
          {embed && <button type="button" className="video-player__play" onClick={() => setPlaying(true)}>Смотреть здесь</button>}
        </>
      )}
      {video.playback.reason && reasons[video.playback.reason] && <p className="video-player__note">{reasons[video.playback.reason]}</p>}
    </div>
  )
}

type View = 'matches' | 'transcript' | 'frames'

export function VideoPage({ id, query, spaceId }: { id: string; query: string; spaceId?: string }) {
  const { data: video, error, loading, reload } = useLoad(useCallback(
    (signal: AbortSignal) => api<ClipDetail>(`/clips/${encodeURIComponent(id || '0')}`, { params: { q: query }, signal }), [id, query]))
  const spaces = useLoad(getAllGroups)
  const [selectedView, setView] = useState<View>()
  const [pending, setPending] = useState(false)
  const [notice, setNotice] = useState('')
  const [actionError, setActionError] = useState('')
  const [deleting, setDeleting] = useState(false)

  useEffect(() => {
    if (!video || !isProcessing(video.status)) return
    const timer = window.setTimeout(reload, 4000)
    return () => window.clearTimeout(timer)
  }, [video, reload])

  const from = spaces.data?.find((space) => groupKey(space) === spaceId)
  const backHref = query ? searchHref(query, spaceId) : from ? spaceHref(groupKey(from)) : '/'
  const backLabel = query ? 'К результатам' : from ? from.name : 'На главную'
  const back = <a className="video-page__back" href={backHref}><img src="/assets/video-back.svg" alt="" />{backLabel}</a>

  if (!video) return (
    <main className="home video-page">
      {back}
      {loading && <Loading />}
      {error && <LoadError message={error} onRetry={reload} />}
    </main>
  )

  async function run(action: () => Promise<unknown>, message = '') {
    setPending(true)
    setActionError('')
    setNotice('')
    try {
      await action()
      setNotice(message)
    } catch (failure) {
      setActionError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  function addTag(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const name = String(new FormData(form).get('tag')).trim()
    if (name) void run(async () => {
      await api(`/clips/${video!.id}/tags`, { method: 'POST', body: { name } })
      form.reset()
      reload()
    })
  }

  function addToPlaylist(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const playlist = String(new FormData(event.currentTarget).get('playlist'))
    if (playlist) void run(() => api(`/playlists/${playlist}/clips/${video!.id}`, { method: 'PUT' }), 'Ролик добавлен в подборку.')
  }

  const playlists = spaces.data?.filter((space) => space.kind === 'manual') ?? []
  const views = ([
    ['matches', 'Совпадения', video.matches.length],
    ['transcript', 'Речь', video.transcript.length],
    ['frames', 'Текст в кадре', video.frame_texts.length],
  ] as const).filter(([, , count]) => count > 0)
  const view = views.some(([name]) => name === selectedView) ? selectedView : views[0]?.[0]
  const highlights = (source: Highlight['source'], index: number) =>
    video.highlights.filter((item) => item.source === source && item.segment_index === index)
  const original = safeUrl(video.url)

  return (
    <main className="home video-page">
      {back}
      <article className="video-details">
        <Player video={video} />
        <div className="video-details__body">
          <header className="video-details__header">
            <h1>{video.title || video.author || 'Ролик без названия'}</h1>
            <dl className="video-details__meta">
              {video.author && <div><dt>Автор</dt><dd>{video.author}</dd></div>}
              <div><dt>Источник</dt><dd>{platformNames[video.platform]}</dd></div>
              {video.duration != null && <div><dt>Длина</dt><dd>{formatTimestamp(video.duration)}</dd></div>}
              <div><dt>Добавлен</dt><dd>{new Date(video.added_at).toLocaleDateString('ru')}</dd></div>
            </dl>
          </header>
          {isProcessing(video.status) && (
            <p className="notice" role="status">
              {statusNames[video.status]}{video.progress.percent != null ? `, ${video.progress.percent} %` : '…'}
              {video.searchable && ' Ролик уже можно найти поиском.'}
            </p>
          )}
          {video.status === 'failed' && (
            <div className="notice notice--error" role="alert">
              <p>Не удалось обработать ролик.{video.error ? ` ${video.error}` : ''}</p>
              <button className="button button--secondary" type="button" disabled={pending} onClick={() => run(async () => {
                await api(`/clips/${video.id}/retry`, { method: 'POST' })
                reload()
              })}>Повторить</button>
            </div>
          )}
          <div className="video-tags">
            <ul className="tag-badges" aria-label="Теги">
              {video.tags.map((tag) => (
                <li key={tag.id} className={`tag tag--${toneOf(tag.name)}`}>
                  {tag.name}
                  <button type="button" disabled={pending} aria-label={`Убрать тег ${tag.name}`} onClick={() => run(async () => {
                    await api(`/clips/${video.id}/tags/${tag.id}`, { method: 'DELETE' })
                    reload()
                  })}>×</button>
                </li>
              ))}
            </ul>
            <form className="inline-form" onSubmit={addTag}>
              <input className="field field--small" name="tag" aria-label="Новый тег" placeholder="Новый тег" maxLength={24} required disabled={pending} />
              <button className="button button--secondary button--small" type="submit" disabled={pending}>Добавить тег</button>
            </form>
          </div>
          {(video.summary || video.caption) && (
            <section className="video-details__summary" aria-labelledby="video-summary-title">
              <h2 id="video-summary-title"><img src="/assets/video-summary.svg" alt="" />{video.summary ? 'Кратко' : 'Подпись автора'}</h2>
              <p>{video.summary || video.caption}</p>
            </section>
          )}
          {original && (
            <a className="video-details__original" href={original} target="_blank" rel="noopener noreferrer">
              Открыть оригинал
              <img src="/assets/video-external.svg" alt="" />
            </a>
          )}
          <section className="video-spaces" aria-labelledby="video-spaces-title">
            <h2 id="video-spaces-title">Подборки</h2>
            {video.topic && (
              <ul><li><a className={`space-chip space-chip--${chipTone(video.topic.name)}`} href={spaceHref(`auto-${video.topic.id}`)}>{video.topic.name}</a></li></ul>
            )}
            {playlists.length > 0 ? (
              <form className="inline-form" onSubmit={addToPlaylist}>
                <select className="field field--small" name="playlist" aria-label="Подборка" disabled={pending}>
                  {playlists.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
                </select>
                <button className="button button--secondary button--small" type="submit" disabled={pending}>В подборку</button>
              </form>
            ) : spaces.data && <a className="text-link" href="/spaces">Создать подборку</a>}
          </section>
          {notice && <p className="notice" role="status">{notice}</p>}
          {actionError && <p className="form-error" role="alert">{actionError}</p>}
          {view ? (
            <section className="video-transcript" aria-label="Содержание ролика">
              <div className="video-transcript__controls" role="group" aria-label="Что показать">
                {views.map(([name, label, count]) => (
                  <button key={name} type="button" aria-pressed={view === name} onClick={() => setView(name)}>
                    {label}{name === 'matches' ? ` (${Math.max(count, video.matches_total)})` : ''}
                  </button>
                ))}
              </div>
              <ol className="video-transcript__segments">
                {view === 'matches' && video.matches.map((match, index) => (
                  <li key={index}>
                    {match.start !== null && <time dateTime={`PT${match.start}S`}>{formatTimestamp(match.start)}</time>}
                    <span><b>{sourceNames[match.source]}</b>{match.quote && ` ${match.quote}`}</span>
                  </li>
                ))}
                {view === 'transcript' && video.transcript.map(({ start, text }, index) => (
                  <li key={index}><time dateTime={`PT${start}S`}>{formatTimestamp(start)}</time>{marked(text, highlights('speech', index))}</li>
                ))}
                {view === 'frames' && video.frame_texts.map(({ t, text }, index) => (
                  <li key={index}><time dateTime={`PT${t}S`}>{formatTimestamp(t)}</time>{marked(text, highlights('ocr', index))}</li>
                ))}
              </ol>
            </section>
          ) : video.status === 'ready' && <p className="muted">В ролике нет речи и текста в кадре.</p>}
          {deleting ? (
            <div className="confirm" role="group" aria-label="Удаление ролика">
              <p>Удалить ролик из коллекции? Его описание, теги и расшифровка тоже удалятся.</p>
              <div className="actions">
                <button className="button button--danger" type="button" disabled={pending} onClick={() => run(async () => {
                  await api(`/clips/${video.id}`, { method: 'DELETE' })
                  window.location.replace(backHref)
                })}>Удалить</button>
                <button className="button button--secondary" type="button" disabled={pending} onClick={() => setDeleting(false)}>Отмена</button>
              </div>
            </div>
          ) : <button className="link-button link-button--danger" type="button" onClick={() => setDeleting(true)}>Удалить из коллекции</button>}
        </div>
      </article>
    </main>
  )
}

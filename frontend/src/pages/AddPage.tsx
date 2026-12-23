import { useEffect, useState, type FormEvent } from 'react'
import { api, errorText, type ClipStatusItem, type LinkResult } from '../api'
import { isProcessing, plural, statusNames } from '../format'
import { videoHref } from '../routes'
import './AddPage.css'

const BATCH = 10

function linksFrom(text: string) {
  return [...new Set(text.split(/\s+/).map((part) => part.replace(/^[«"'(<]+|[»"')>,;]+$/g, '')).filter((part) =>
    /^https?:\/\//i.test(part) || /^(www\.|m\.|vm\.|vt\.)?(tiktok\.com|vk\.com|vk\.ru|vkvideo\.ru)\//i.test(part)))]
}

const resultText = { valid: 'Можно добавить', added: 'Добавлен', duplicate: 'Уже в коллекции', error: 'Не подходит' }

export function AddPage({ shared }: { shared: string }) {
  const [text, setText] = useState(() => linksFrom(shared).join('\n'))
  const [results, setResults] = useState<LinkResult[]>([])
  const [statuses, setStatuses] = useState<Record<number, ClipStatusItem>>({})
  const [pending, setPending] = useState<'' | 'validate' | 'add'>('')
  const [error, setError] = useState('')
  const links = linksFrom(text)

  const waiting = results.flatMap(({ result, clip_id }) =>
    clip_id && (result === 'added' || result === 'duplicate') && (!statuses[clip_id] || isProcessing(statuses[clip_id].status)) ? [clip_id] : [])
  const waitingKey = [...new Set(waiting)].slice(0, 200).join(',')

  useEffect(() => {
    if (!waitingKey) return
    const controller = new AbortController()
    let timer = 0
    async function poll() {
      try {
        const items = await api<ClipStatusItem[]>('/clips/statuses', { params: { ids: waitingKey }, signal: controller.signal })
        setStatuses((old) => ({ ...old, ...Object.fromEntries(items.map((item) => [item.id, item])) }))
      } catch {
        // Временный сбой: следующий опрос попробует снова.
      }
      if (!controller.signal.aborted) timer = window.setTimeout(poll, 3000)
    }
    void poll()
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [waitingKey])

  async function submit(kind: 'validate' | 'add') {
    if (!links.length) {
      setError('Вставьте ссылку на ролик TikTok или VK.')
      return
    }
    setPending(kind)
    setError('')
    setResults([])
    try {
      for (let index = 0; index < links.length; index += BATCH) {
        const { items } = await api<{ items: LinkResult[] }>(kind === 'add' ? '/clips' : '/clips/validate', {
          method: 'POST',
          body: { urls: links.slice(index, index + BATCH), ...(kind === 'add' && { source: shared ? 'share' : 'paste' }) },
        })
        setResults((old) => [...old, ...items])
      }
      if (kind === 'add') setText('')
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setPending('')
    }
  }

  return (
    <main className="home add-page">
      <header className="home__title">
        <h1>Добавить ролики</h1>
        <p>Вставьте одну или несколько ссылок на TikTok или VK, каждую с новой строки.</p>
      </header>
      <form className="add-form" onSubmit={(event: FormEvent) => {
        event.preventDefault()
        void submit('add')
      }}>
        <textarea
          aria-label="Ссылки на ролики"
          placeholder={'https://www.tiktok.com/@author/video/…\nhttps://vk.com/clip-…'}
          rows={5}
          value={text}
          disabled={Boolean(pending)}
          onChange={(event) => setText(event.target.value)}
        />
        <div className="actions">
          <button className="button" type="submit" disabled={Boolean(pending)}>
            {pending === 'add' ? 'Добавляем…' : links.length > 1 ? `Добавить ${plural(links.length, ['ролик', 'ролика', 'роликов'])}` : 'Добавить'}
          </button>
          <button className="button button--secondary" type="button" disabled={Boolean(pending)} onClick={() => submit('validate')}>
            {pending === 'validate' ? 'Проверяем…' : 'Проверить ссылки'}
          </button>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
      </form>
      {results.length > 0 && (
        <ul className="add-results" aria-label="Результат" aria-live="polite">
          {results.map((item, index) => {
            const status = item.clip_id ? statuses[item.clip_id] : undefined
            return (
              <li key={index}>
                <span className={`tag ${item.result === 'error' ? 'tag--error' : item.result === 'duplicate' ? '' : 'tag--brand'}`}>{resultText[item.result]}</span>
                <span className="add-results__url">{item.url}</span>
                {item.error && <p className="form-error">{item.error.message}</p>}
                {status && (
                  <p className={status.status === 'failed' ? 'form-error' : 'muted'}>
                    {statusNames[status.status]}
                    {isProcessing(status.status) && status.progress.percent != null && `, ${status.progress.percent} %`}
                    {status.status === 'failed' && status.error && `: ${status.error}`}
                    {isProcessing(status.status) && status.searchable && '. Уже можно найти поиском'}
                  </p>
                )}
                {item.clip_id && <a className="text-link" href={videoHref(item.clip_id)}>Открыть ролик</a>}
              </li>
            )
          })}
        </ul>
      )}
    </main>
  )
}

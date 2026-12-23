import { useEffect, useState, type FormEvent } from 'react'
import { api, errorText, saveSession, TELEGRAM_ENABLED, type Collection, type User } from '../api'
import lock from '../assets/profile-lock.svg'
import { LoadError, Loading } from '../components/Status'
import { useLoad } from '../useLoad'
import styles from './profile.module.css'

const load = async (signal: AbortSignal) => {
  const [user, collection] = await Promise.all([
    api<User>('/me', { signal }), api<Collection>('/collection', { signal }),
  ])
  return { user, collection }
}

type LinkCode = { code: string; url: string; expires_at: string }

export function ProfilePage() {
  const { data, error, loading, reload } = useLoad(load)
  const [mode, setMode] = useState<'view' | 'name' | 'delete'>('view')
  const [link, setLink] = useState<LinkCode | null>(null)
  const [emailSent, setEmailSent] = useState('')
  const [pending, setPending] = useState(false)
  const [actionError, setActionError] = useState('')
  const connected = data?.collection.connections.telegram.connected

  useEffect(() => {
    if (!link || connected) return
    const timer = window.setInterval(() => {
      if (Date.now() > Date.parse(link.expires_at)) setLink(null)
      else reload()
    }, 3000)
    return () => window.clearInterval(timer)
  }, [link, connected, reload])

  async function run(action: () => Promise<unknown>) {
    setPending(true)
    setActionError('')
    try {
      await action()
    } catch (failure) {
      setActionError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  function saveName(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const name = String(new FormData(event.currentTarget).get('name')).trim()
    if (name) void run(async () => {
      await api('/me', { method: 'PATCH', body: { display_name: name } })
      setMode('view')
      reload()
    })
  }

  const user = data?.user
  const stats = data?.collection.stats
  const telegram = data?.collection.connections.telegram
  const lastImport = data?.collection.connections.extension.last_import_at

  return (
    <main className={styles.profile} aria-labelledby="profile-title">
      <header className={styles.header}>
        <h1 id="profile-title">Профиль</h1>
        <span className={styles.private}><img src={lock} alt="" />Только для вас</span>
      </header>
      {loading && <Loading />}
      {error && <LoadError message={error} onRetry={reload} />}
      {user && stats && telegram && (
        <>
          <section className={styles.card} aria-label="Аккаунт">
            <div className={styles.avatar} aria-hidden="true">
              {Array.from(user.display_name.trim())[0]?.toLocaleUpperCase() || 'M'}
            </div>
            {mode === 'name' ? (
              <form className="inline-form" onSubmit={saveName}>
                <input className="field" name="name" aria-label="Имя" defaultValue={user.display_name} maxLength={60} required autoFocus disabled={pending} />
                <button className="button" type="submit" disabled={pending}>Сохранить</button>
                <button className="button button--secondary" type="button" disabled={pending} onClick={() => setMode('view')}>Отмена</button>
              </form>
            ) : (
              <div className={styles.identity}>
                <p className={styles.name}>{user.display_name}</p>
                {user.email && <p className={styles.email}>{user.email}</p>}
                <button className="link-button" type="button" onClick={() => setMode('name')}>Изменить имя</button>
              </div>
            )}
          </section>
          {!user.email && (
            <section className={styles.block} aria-labelledby="email-title">
              <h2 id="email-title">Вход по почте</h2>
              <p className="muted" role="status">
                {emailSent || 'Добавьте почту, чтобы входить и без Telegram. Пришлём ссылку для подтверждения.'}
              </p>
              <form className="inline-form" onSubmit={(event) => {
                event.preventDefault()
                const email = String(new FormData(event.currentTarget).get('email')).trim()
                void run(async () => {
                  await api('/me/email-code', { method: 'POST', body: { email } })
                  setEmailSent(`Письмо отправлено на ${email}. Ссылка действует 30 минут.`)
                })
              }}>
                <input className="field" type="email" name="email" aria-label="Почта" placeholder="you@example.com" autoComplete="email" maxLength={254} required disabled={pending} />
                <button className="button button--secondary" type="submit" disabled={pending}>Отправить ссылку</button>
              </form>
            </section>
          )}
          <section className={styles.block} aria-labelledby="stats-title">
            <h2 id="stats-title">Коллекция</h2>
            <dl className={styles.stats}>
              <div><dt>Роликов</dt><dd>{stats.clips}</dd></div>
              <div><dt>Обработано</dt><dd>{stats.processed}</dd></div>
              <div><dt>В обработке</dt><dd>{stats.processing}</dd></div>
              <div><dt>С ошибкой</dt><dd>{stats.failed}</dd></div>
              <div><dt>Тем</dt><dd>{stats.topics}</dd></div>
              <div><dt>Своих подборок</dt><dd>{stats.playlists}</dd></div>
            </dl>
          </section>
          {(TELEGRAM_ENABLED || telegram.connected) && (
            <section className={styles.block} aria-labelledby="telegram-title">
              <h2 id="telegram-title">Telegram-бот</h2>
              {telegram.connected ? (
                <>
                  <p className="muted">Подключён{telegram.username ? `: @${telegram.username}` : ''}. Пересылайте боту ссылки, и ролики появятся в коллекции.</p>
                  <button className="button button--secondary" type="button" disabled={pending} onClick={() => run(async () => {
                    await api('/telegram/link', { method: 'DELETE' })
                    setLink(null)
                    reload()
                  })}>Отключить</button>
                </>
              ) : link ? (
                <>
                  <p className="muted" role="status">Откройте бота и нажмите «Запустить». Ссылка действует 10 минут.</p>
                  <a className="button" href={link.url} target="_blank" rel="noopener noreferrer">Открыть Telegram</a>
                </>
              ) : (
                <>
                  <p className="muted">Подключите бота, чтобы добавлять ролики с телефона через «Поделиться».</p>
                  <button className="button button--secondary" type="button" disabled={pending} onClick={() => run(async () => {
                    setLink(await api<LinkCode>('/telegram/link-code', { method: 'POST' }))
                  })}>Подключить</button>
                </>
              )}
            </section>
          )}
          <section className={styles.block} aria-labelledby="extension-title">
            <h2 id="extension-title">Расширение браузера</h2>
            <p className="muted">
              {lastImport ? `Последний перенос «Избранного»: ${new Date(lastImport).toLocaleString('ru')}.` : '«Избранное» ещё не переносили.'}
            </p>
          </section>
          <button type="button" className={styles.signOut} disabled={pending} onClick={() => run(async () => {
            await api('/auth/logout', { method: 'POST' })
            saveSession(null)
            window.location.replace('/login')
          })}>Выйти</button>
          {mode === 'delete' ? (
            <div className="confirm" role="group" aria-label="Удаление данных">
              <p>Удалить все ролики, теги, темы и подборки? Вернуть их будет нельзя. Аккаунт останется.</p>
              <div className="actions">
                <button className="button button--danger" type="button" disabled={pending} onClick={() => run(async () => {
                  await api('/collection', { method: 'DELETE', body: { confirm: true } })
                  setMode('view')
                  reload()
                })}>Удалить всё</button>
                <button className="button button--secondary" type="button" disabled={pending} onClick={() => setMode('view')}>Отмена</button>
              </div>
            </div>
          ) : <button className="link-button link-button--danger" type="button" onClick={() => setMode('delete')}>Удалить все данные</button>}
        </>
      )}
      {actionError && <p className={styles.error} role="alert">{actionError}</p>}
    </main>
  )
}

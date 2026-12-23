import { useEffect, useState, type FormEvent } from 'react'
import { ApiError, errorText, saveSession, TELEGRAM_ENABLED, type AuthSession } from '../api'
import { authenticate, pollTelegram, startTelegram, type AuthMode, type TelegramChallenge } from './api'
import { AuthLayout } from './AuthLayout'
import styles from './auth.module.css'

const copy = {
  login: {
    title: 'С возвращением', description: 'Войдите в свою коллекцию.', action: 'Войти',
    alternatePrompt: 'Нет аккаунта?', alternateLabel: 'Создать', alternatePath: '/register',
  },
  register: {
    title: 'Создать аккаунт', description: 'Коллекция будет и на ноутбуке, и на телефоне.', action: 'Создать аккаунт',
    alternatePrompt: 'Уже есть аккаунт?', alternateLabel: 'Войти', alternatePath: '/login',
  },
}

function errorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Неверная почта или пароль'
    if (error.status === 409) return 'Аккаунт с такой почтой уже существует'
    if (error.status === 422) return 'Проверьте почту и пароль'
  }
  return errorText(error)
}

export function AuthPage({ mode, next }: { mode: AuthMode; next: string }) {
  const text = copy[mode]
  const isRegistration = mode === 'register'
  const [passwordVisible, setPasswordVisible] = useState(false)
  const [hasPassword, setHasPassword] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [challenge, setChallenge] = useState<TelegramChallenge | null>(null)

  function finish(session: AuthSession) {
    saveSession(session)
    window.location.replace(next)
  }

  useEffect(() => {
    if (!challenge) return
    const controller = new AbortController()
    let timer = 0
    async function poll() {
      try {
        const answer = await pollTelegram(challenge!, controller.signal)
        if (controller.signal.aborted) return
        if (answer.status === 'approved') {
          saveSession(answer.session)
          window.location.replace(next)
          return
        }
        if (answer.status !== 'pending') {
          setChallenge(null)
          setError('Время входа через Telegram вышло. Попробуйте ещё раз.')
          return
        }
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status !== 429 && failure.status < 500) {
          setChallenge(null)
          setError(errorText(failure))
          return
        }
      }
      timer = window.setTimeout(poll, challenge!.poll_after * 1000 + 200)
    }
    timer = window.setTimeout(poll, challenge.poll_after * 1000)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
    }
  }, [challenge, next])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    setPending(true)
    try {
      finish(await authenticate(mode, {
        email: String(form.get('email')).trim(),
        password: String(form.get('password')),
      }))
    } catch (failure) {
      setError(errorMessage(failure))
      setPending(false)
    }
  }

  async function telegram() {
    setError('')
    setPending(true)
    try {
      setChallenge(await startTelegram())
    } catch (failure) {
      setError(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <AuthLayout>
      <header className={styles.intro}>
        <h1>{text.title}</h1>
        <p>{text.description}</p>
      </header>

      <form className={styles.form} onSubmit={submit} aria-busy={pending}>
        <div className={styles.fields}>
          <label htmlFor="email" className={styles.fieldLabel}>Почта</label>
          <input
            id="email"
            className={styles.input}
            name="email"
            type="email"
            placeholder="you@example.com"
            autoComplete="username"
            autoCapitalize="none"
            maxLength={254}
            required
            disabled={pending}
          />
          <label htmlFor="password" className={styles.fieldLabel}>Пароль</label>
          <div className={styles.passwordField}>
            <input
              id="password"
              className={styles.input}
              name="password"
              type={passwordVisible ? 'text' : 'password'}
              placeholder={isRegistration ? 'Пароль, минимум 8 символов' : 'Пароль'}
              autoComplete={isRegistration ? 'new-password' : 'current-password'}
              minLength={isRegistration ? 8 : undefined}
              maxLength={128}
              onChange={(event) => setHasPassword(event.currentTarget.value !== '')}
              required
              disabled={pending}
            />
            {hasPassword && (
              <button className={styles.passwordToggle} type="button" onClick={() => setPasswordVisible(!passwordVisible)}>
                {passwordVisible ? 'Скрыть' : 'Показать'}
              </button>
            )}
          </div>
        </div>
        {error && <p className={styles.error} role="alert">{error}</p>}
        {!isRegistration && <a className={styles.forgot} href="/forgot-password">Забыли пароль?</a>}
        <button className={styles.primary} type="submit" disabled={pending}>
          {pending ? 'Подождите…' : text.action}
        </button>
      </form>

      {challenge ? (
        <>
          <a className={`${styles.secondary} auth-link`} href={challenge.url} target="_blank" rel="noopener noreferrer">Открыть Telegram</a>
          <p className="muted" role="status">Подтвердите вход в боте и вернитесь на эту страницу.</p>
        </>
      ) : TELEGRAM_ENABLED && <button className={styles.secondary} type="button" disabled={pending} onClick={telegram}>Войти через Telegram</button>}

      <p className={styles.alternate}>
        {text.alternatePrompt}{' '}
        <a href={next === '/' ? text.alternatePath : `${text.alternatePath}?${new URLSearchParams({ next })}`}>{text.alternateLabel}</a>
      </p>
    </AuthLayout>
  )
}

import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import backIcon from '../assets/back.svg'
import mailMobileIcon from '../assets/mail-mobile.svg'
import mailDesktopIcon from '../assets/mail-desktop.svg'
import { api, ApiError, errorText, getSession, saveSession } from '../api'
import { requestPasswordReset, resetPassword } from './api'
import { AuthLayout } from './AuthLayout'
import styles from './auth.module.css'

type EmailDelivery = {
  email: string
  retryAt: number
  expiresIn: number
}

const DELIVERY_KEY = 'memsearch.recovery'

function readDelivery(): unknown {
  try {
    return JSON.parse(sessionStorage.getItem(DELIVERY_KEY) ?? 'null')
  } catch {
    return null
  }
}

const inboxUrl = import.meta.env.VITE_MAIL_INBOX_URL ||
  (import.meta.env.DEV ? 'http://127.0.0.1:8025/' : undefined)

async function sendLink(email: string): Promise<EmailDelivery> {
  const receipt = await requestPasswordReset(email)
  return {
    email,
    retryAt: Date.now() + receipt.retry_after * 1000,
    expiresIn: receipt.expires_in,
  }
}

function BackLink({ to }: { to: string }) {
  return (
    <a className={styles.recoveryBack} href={to}>
      <img src={backIcon} alt="" />
      <span className={styles.visuallyHidden}>
        Назад
      </span>
    </a>
  )
}

function RecoveryTitle({ title, description }: {
  title: string
  description: string
}) {
  return (
    <header className={styles.intro}>
      <h1>{title}</h1>
      <p>{description}</p>
    </header>
  )
}

function RecoveryError({ children }: { children: ReactNode }) {
  return <p className={styles.error} role="alert">{children}</p>
}

function SignInLink() {
  return (
    <p className={styles.alternate}>
      Вспомнили?{' '}
      <a href="/login">Войти</a>
    </p>
  )
}

export function ForgotPasswordPage() {
  const email = deliveryFrom(readDelivery())?.email ?? ''
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setFailed('')
    setPending(true)
    try {
      const delivery = await sendLink(String(form.get('email')).trim())
      sessionStorage.setItem(DELIVERY_KEY, JSON.stringify(delivery))
      window.location.assign('/check-email')
    } catch (failure) {
      setFailed(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <AuthLayout recovery>
      <BackLink to="/login" />
      <RecoveryTitle
        title="Забыли пароль?"
        description={'Укажите почту, на которую регистрировались, — пришлём ссылку для сброса.'}
      />
      <form className={styles.form} onSubmit={submit} aria-busy={pending}>
        <div className={styles.fields}>
          <label className={styles.fieldLabel} htmlFor="recovery-email">
            Почта
          </label>
          <input
            id="recovery-email"
            className={styles.input}
            type="email"
            name="email"
            placeholder="you@example.com"
            defaultValue={email}
            autoComplete="email"
            autoCapitalize="none"
            maxLength={254}
            disabled={pending}
            required
          />
        </div>
        {failed && <RecoveryError>{failed}</RecoveryError>}
        <button type="submit" className={styles.primary} disabled={pending}>
          {pending ? 'Отправляем…' : 'Отправить ссылку'}
        </button>
      </form>
      <SignInLink />
    </AuthLayout>
  )
}

function secondsUntil(deadline: number) {
  return Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
}

function deliveryFrom(state: unknown): EmailDelivery | null {
  if (!state || typeof state !== 'object') return null
  if (
    !('email' in state) || typeof state.email !== 'string' ||
    !('retryAt' in state) || typeof state.retryAt !== 'number' ||
    !('expiresIn' in state) || typeof state.expiresIn !== 'number'
  ) return null
  return { email: state.email, retryAt: state.retryAt, expiresIn: state.expiresIn }
}

export function CheckEmailPage() {
  const [delivery, setDelivery] = useState(() => deliveryFrom(readDelivery()))
  const [remaining, setRemaining] = useState(() => secondsUntil(delivery?.retryAt ?? 0))
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState('')
  const deadline = delivery?.retryAt ?? 0

  useEffect(() => {
    function tick() {
      const seconds = secondsUntil(deadline)
      setRemaining(seconds)
      if (seconds === 0) window.clearInterval(interval)
    }

    const interval = window.setInterval(tick, 250)
    tick()
    return () => window.clearInterval(interval)
  }, [deadline])

  useEffect(() => {
    if (!delivery) window.location.replace('/forgot-password')
  }, [delivery])

  if (!delivery) return null

  const { email, expiresIn } = delivery
  const countdown = `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, '0')}`

  async function resend() {
    if (pending || Date.now() < deadline) return
    setFailed('')
    setPending(true)
    try {
      const next = await sendLink(email)
      setRemaining(secondsUntil(next.retryAt))
      setDelivery(next)
      sessionStorage.setItem(DELIVERY_KEY, JSON.stringify(next))
    } catch (failure) {
      setFailed(errorText(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <AuthLayout recovery>
      <div className={styles.mobileText}><BackLink to="/forgot-password" /></div>
      <div className={styles.mailBadge} aria-hidden="true">
        <img className={styles.mobileText} src={mailMobileIcon} alt="" />
        <img className={styles.desktopText} src={mailDesktopIcon} alt="" />
      </div>
      <RecoveryTitle
        title="Проверьте почту"
        description={`Если аккаунт для ${email} существует, на эту почту придёт ссылка. Она действует ${expiresIn / 60} минут.`}
      />
      {inboxUrl && (
        <a className={styles.primary} href={inboxUrl} target="_blank" rel="noreferrer">
          Открыть почту
        </a>
      )}
      <button className={styles.secondary} type="button" disabled={pending || remaining > 0} onClick={resend}>
        {pending ? 'Отправляем…' : remaining > 0 ? `Отправить снова через ${countdown}` : 'Отправить снова'}
      </button>
      {failed && <RecoveryError>{failed}</RecoveryError>}
      <p className={styles.alternate}>
        Не та почта?{' '}
        <a href="/forgot-password">
          Изменить
        </a>
      </p>
    </AuthLayout>
  )
}

function PasswordField({ name, label, disabled }: {
  name: string
  label: string
  disabled: boolean
}) {
  const [visible, setVisible] = useState(false)
  return (
    <>
      <label className={styles.fieldLabel} htmlFor={name}>
        {label}
      </label>
      <div className={styles.passwordField}>
        <input
          id={name}
          name={name}
          className={styles.input}
          type={visible ? 'text' : 'password'}
          autoComplete="new-password"
          minLength={8}
          maxLength={128}
          disabled={disabled}
          required
        />
        <button type="button" className={styles.passwordToggle} onClick={() => setVisible(!visible)} aria-controls={name}>
          {visible ? 'Скрыть' : 'Показать'}
        </button>
      </div>
    </>
  )
}

function linkToken(hash: string) {
  return new URLSearchParams(hash.slice(1)).get('token')
}

export function ResetPasswordPage() {
  const [token, setToken] = useState(() => linkToken(window.location.hash))
  const [complete, setComplete] = useState(false)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<'mismatch' | 'request' | null>(null)

  useEffect(() => {
    // Токен не должен оставаться в адресе и истории браузера.
    if (window.location.hash) window.history.replaceState(null, '', '/reset-password')
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!token) return
    const form = new FormData(event.currentTarget)
    const password = String(form.get('password'))
    if (password !== form.get('confirmation')) {
      setError('mismatch')
      return
    }

    setError(null)
    setPending(true)
    try {
      await resetPassword(token, password)
      setComplete(true)
      setToken(null)
      saveSession(null)
      sessionStorage.removeItem(DELIVERY_KEY)
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 400) {
        setToken(null)
      } else {
        setError('request')
      }
    } finally {
      setPending(false)
    }
  }

  if (complete) return (
    <AuthLayout recovery>
      <RecoveryTitle
        title="Пароль обновлён"
        description="Теперь можно войти с новым паролем."
      />
      <a className={styles.primary} href="/login">
        Перейти ко входу
      </a>
    </AuthLayout>
  )

  if (!token) return (
    <AuthLayout recovery>
      <RecoveryTitle
        title="Ссылка недействительна"
        description={'Срок действия ссылки мог истечь, или её уже использовали.'}
      />
      <a className={styles.primary} href="/forgot-password">
        Запросить новую ссылку
      </a>
    </AuthLayout>
  )

  return (
    <AuthLayout recovery>
      <BackLink to="/login" />
      <RecoveryTitle
        title="Новый пароль"
        description="Придумайте пароль для следующего входа."
      />
      <form className={styles.form} onSubmit={submit} aria-busy={pending}>
        <div className={styles.fields}>
          <PasswordField name="password" label="Новый пароль" disabled={pending} />
          <p className={styles.hint}>
            Минимум 8 символов.
          </p>
          <PasswordField name="confirmation" label="Повторите пароль" disabled={pending} />
        </div>
        {error === 'mismatch' && <RecoveryError>
          Пароли не совпадают.
        </RecoveryError>}
        {error === 'request' && <RecoveryError>
          Не удалось сохранить пароль. Попробуйте ещё раз.
        </RecoveryError>}
        <button className={styles.primary} type="submit" disabled={pending}>
          {pending ? 'Сохраняем…' : 'Сохранить пароль'}
        </button>
      </form>
      <SignInLink />
    </AuthLayout>
  )
}

/** Вход по почте для аккаунта, созданного через Telegram: ссылка приходит после запроса в профиле. */
export function ConfirmEmailPage() {
  const [token] = useState(() => linkToken(window.location.hash))
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const signedIn = Boolean(getSession())

  useEffect(() => {
    // Без входа ссылка ещё понадобится, поэтому токен убираем только у вошедшего пользователя.
    if (signedIn && window.location.hash) window.history.replaceState(null, '', '/confirm-email')
  }, [signedIn])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    setPending(true)
    try {
      await api('/me/password', {
        method: 'POST',
        body: { email: String(form.get('email')).trim(), password: String(form.get('password')), token },
      })
      window.location.replace('/profile')
    } catch (failure) {
      setError(errorText(failure))
      setPending(false)
    }
  }

  if (!token || !signedIn) return (
    <AuthLayout recovery>
      <RecoveryTitle
        title={token ? 'Сначала войдите' : 'Ссылка недействительна'}
        description={token
          ? 'Войдите через Telegram в этом браузере и откройте ссылку из письма ещё раз.'
          : 'Запросите новую ссылку в профиле.'}
      />
      <a className={styles.primary} href={token ? '/login' : '/profile'}>{token ? 'Войти' : 'Открыть профиль'}</a>
    </AuthLayout>
  )

  return (
    <AuthLayout recovery>
      <BackLink to="/profile" />
      <RecoveryTitle title="Вход по почте" description="Укажите почту, на которую пришло письмо, и придумайте пароль." />
      <form className={styles.form} onSubmit={submit} aria-busy={pending}>
        <div className={styles.fields}>
          <label className={styles.fieldLabel} htmlFor="confirm-email">Почта</label>
          <input id="confirm-email" className={styles.input} type="email" name="email" autoComplete="email" maxLength={254} disabled={pending} required />
          <PasswordField name="password" label="Пароль" disabled={pending} />
          <p className={styles.hint}>Минимум 8 символов.</p>
        </div>
        {error && <RecoveryError>{error}</RecoveryError>}
        <button className={styles.primary} type="submit" disabled={pending}>{pending ? 'Сохраняем…' : 'Сохранить'}</button>
      </form>
    </AuthLayout>
  )
}

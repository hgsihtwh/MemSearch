import { api, type AuthSession } from '../api'

export type AuthMode = 'login' | 'register'
export type PasswordResetReceipt = { retry_after: number; expires_in: number }
export type TelegramChallenge = { id: string; url: string; poll_token: string; expires_at: string; poll_after: number }
export type TelegramAnswer =
  | { status: 'pending' | 'expired' | 'consumed' }
  | { status: 'approved'; session: AuthSession }

const post = <T = void>(path: string, body?: object) => api<T>(path, { method: 'POST', body, anonymous: true })

export const authenticate = (mode: AuthMode, credentials: { email: string; password: string }) =>
  post<AuthSession>(`/auth/${mode}`, credentials)
export const requestPasswordReset = (email: string) => post<PasswordResetReceipt>('/auth/password/forgot', { email })
export const resetPassword = (token: string, password: string) => post('/auth/password/reset', { token, password })
export const startTelegram = () => post<TelegramChallenge>('/auth/telegram')
export const pollTelegram = (challenge: TelegramChallenge, signal: AbortSignal) =>
  api<TelegramAnswer>(`/auth/telegram/${challenge.id}`, {
    headers: { 'X-Telegram-Login-Token': challenge.poll_token }, signal, anonymous: true,
  })

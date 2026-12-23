export type Platform = 'tiktok' | 'vk'
export type ClipStatus = 'queued' | 'downloading' | 'transcribing' | 'indexing' | 'enriching' | 'ready' | 'failed'
export type MatchSource = 'speech' | 'caption' | 'title' | 'ocr' | 'scene'

export type User = { id: string; display_name: string; email: string | null; created_at: string }
export type AuthSession = {
  user: User
  access_token: string
  token_type: 'Bearer'
  expires_in: number
  refresh_token: string
  refresh_expires_in: number
}
export type Tag = { id: number; name: string }
export type ClipTag = Tag & { source: 'auto' | 'user' }
export type Progress = { stage: ClipStatus; percent: number | null }
export type Topic = {
  kind: 'auto'
  id: number
  name: string
  clips: number
  created_at: string
  tag_ids: number[]
  preview_urls?: string[]
}
export type Playlist = {
  kind: 'manual'
  id: string
  name: string
  clips: number
  created_at: string
  updated_at: string
  tag_ids: number[]
  preview_urls?: string[]
}
export type Group = Topic | Playlist
export type Clip = {
  id: number
  platform: Platform
  url: string
  title?: string | null
  author?: string | null
  thumbnail_url?: string | null
  duration?: number | null
  status: ClipStatus
  searchable: boolean
  summary?: string | null
  added_at: string
  updated_at: string
  tags: ClipTag[]
  topic: Topic | null
  progress: Progress
}
export type Segment = { start: number; end: number; text: string }
export type Highlight = { source: 'speech' | 'ocr'; segment_index: number; start_char: number; end_char: number }
export type ClipMatch = { source: MatchSource; start: number | null; end: number | null; quote: string }
export type ClipDetail = Clip & {
  caption?: string | null
  published_at?: string | null
  error?: string | null
  transcript: Segment[]
  frame_texts: { t: number; text: string }[]
  highlights: Highlight[]
  playback: { status: 'available' | 'unavailable' | 'unknown'; embed_url: string | null; reason: string | null }
  matches: ClipMatch[]
  matches_total: number
}
export type SearchHit = {
  clip: Clip
  score: number
  position: number
  match: { source: MatchSource; quote: string; start: number | null; end: number | null }
}
export type SearchResponse = {
  query_id: string
  total: number
  items: SearchHit[]
  suggestions?: string[]
  next_cursor?: string | null
}
export type Page<T> = { items: T[]; next_cursor?: string | null; total?: number }
export type ClipStatusItem = {
  id: number
  status: ClipStatus
  searchable: boolean
  error?: string | null
  progress: Progress
}
type ApiProblem = { code: string; message: string }
export type LinkResult = {
  url: string
  result: 'valid' | 'added' | 'duplicate' | 'error'
  clip_id?: number
  error?: ApiProblem
}
export type Collection = {
  id: string
  onboarding_done: boolean
  stats: {
    clips: number
    ready: number
    processing: number
    failed: number
    topics: number
    searchable: number
    playlists: number
    processed: number
  }
  connections: {
    telegram: { connected: boolean; username: string | null; linked_at: string | null }
    extension: { last_import_at: string | null }
  }
}

export class ApiError extends Error {
  readonly status: number
  readonly code: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Не удалось подключиться к MemSearch. Попробуйте ещё раз.'
}

/** Вход и привязка Telegram показываются, только когда бот настроен (VITE_TELEGRAM_ENABLED=true при сборке). */
export const TELEGRAM_ENABLED = import.meta.env.VITE_TELEGRAM_ENABLED === 'true'

const SESSION_KEY = 'memsearch.session'

export function getSession(): AuthSession | null {
  try {
    return JSON.parse(localStorage.getItem(SESSION_KEY) ?? 'null')
  } catch {
    return null
  }
}

export function saveSession(session: AuthSession | null) {
  if (session) localStorage.setItem(SESSION_KEY, JSON.stringify(session))
  else localStorage.removeItem(SESSION_KEY)
}

let demo: Promise<boolean> | null = null

/** Сессия общей демо-коллекции; false, если она выключена или сервер не ответил. */
export function startDemo(): Promise<boolean> {
  demo ??= api<AuthSession>('/auth/demo', { method: 'POST', anonymous: true })
    .then((session) => { saveSession(session); return true }, () => false)
    .finally(() => { demo = null })
  return demo
}

type Params = Record<string, string | number | readonly (string | number)[] | null | undefined>
type Options = {
  method?: string
  body?: object
  params?: Params
  signal?: AbortSignal
  headers?: Record<string, string>
  anonymous?: boolean
}

async function send(path: string, { method = 'GET', body, params, signal, headers }: Options, token?: string) {
  const query = new URLSearchParams()
  for (const [name, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== '') query.set(name, String(value))
  }
  return fetch(`/api/v1${path}${query.size ? `?${query}` : ''}`, {
    method,
    signal,
    headers: {
      ...(body && { 'Content-Type': 'application/json' }),
      ...(token && { Authorization: `Bearer ${token}` }),
      ...headers,
    },
    body: body && JSON.stringify(body),
  })
}

async function read<T>(response: Response): Promise<T> {
  if (response.ok) return response.status === 204 ? (undefined as T) : response.json()
  const problem: Partial<ApiProblem> = await response.json().catch(() => ({}))
  throw new ApiError(
    response.status,
    problem.code ?? 'http_error',
    problem.message ?? 'Сервис временно недоступен. Попробуйте ещё раз.',
  )
}

let refreshing: Promise<string | null> | null = null

/** Refresh-токен одноразовый: обновляет его один запрос на все вкладки, остальные берут готовую пару. */
function refreshToken(failedToken: string): Promise<string | null> {
  async function refresh() {
    const session = getSession()
    if (!session) return null
    if (session.access_token !== failedToken) return session.access_token
    const response = await send('/auth/refresh', { method: 'POST', body: { refresh_token: session.refresh_token } })
    if (response.status === 401) {
      saveSession(null)
      return null
    }
    const renewed = await read<AuthSession>(response)
    saveSession(renewed)
    return renewed.access_token
  }

  refreshing ??= (navigator.locks ? navigator.locks.request('memsearch-refresh', refresh) : refresh())
    .finally(() => { refreshing = null })
  return refreshing
}

function toLogin() {
  const next = window.location.pathname + window.location.search
  window.location.replace(`/login?${new URLSearchParams({ next })}`)
}

export async function api<T = void>(path: string, options: Options = {}): Promise<T> {
  if (options.anonymous) return read<T>(await send(path, options))
  const token = getSession()?.access_token
  let response = token ? await send(path, options, token) : null
  if (token && response?.status === 401) {
    const renewed = await refreshToken(token)
    response = renewed ? await send(path, options, renewed) : null
  }
  if (!response || response.status === 401) {
    saveSession(null)
    toLogin()
    throw new ApiError(401, 'unauthorized', 'Войдите в аккаунт.')
  }
  return read<T>(response)
}

export async function getAllGroups(signal?: AbortSignal, kind?: Group['kind']): Promise<Group[]> {
  const groups: Group[] = []
  let cursor: string | null | undefined
  do {
    const page: Page<Group> = await api('/groups', { params: { limit: 100, kind, cursor }, signal })
    groups.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return groups
}

export const getTags = (signal?: AbortSignal) => api<Tag[]>('/tags', { signal })

import type { ClipStatus, MatchSource, Platform } from './api'

export function formatTimestamp(seconds: number) {
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}

const rules = new Intl.PluralRules('ru')
/** forms: одно, два, пять. */
export function plural(count: number, [one, few, many]: [string, string, string]) {
  const rule = rules.select(count)
  return `${count.toLocaleString('ru')} ${rule === 'one' ? one : rule === 'few' ? few : many}`
}
export const videosCount = (count: number) => plural(count, ['ролик', 'ролика', 'роликов'])

const tones = ['pink', 'violet', 'blue', 'dark'] as const
export function toneOf(name: string) {
  let hash = 0
  for (const char of name) hash = (hash * 31 + char.codePointAt(0)!) >>> 0
  return tones[hash % tones.length]
}
export function chipTone(name: string) {
  const tone = toneOf(name)
  return tone === 'dark' ? 'neutral' : tone
}

export const platformNames: Record<Platform, string> = { tiktok: 'TikTok', vk: 'VK' }
export const sourceNames: Record<MatchSource, string> = {
  speech: 'Речь', caption: 'Описание', title: 'Название', ocr: 'Текст в кадре', scene: 'Кадр',
}
export const statusNames: Record<ClipStatus, string> = {
  queued: 'В очереди',
  downloading: 'Скачиваем',
  transcribing: 'Распознаём',
  indexing: 'Готовим к поиску',
  enriching: 'Составляем описание',
  ready: 'Готов',
  failed: 'Ошибка',
}
export const isProcessing = (status: ClipStatus) => status !== 'ready' && status !== 'failed'

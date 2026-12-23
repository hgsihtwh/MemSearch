import assert from 'node:assert/strict'
import { test } from 'node:test'
import '../collect.js'

const { createQueue, parseLink, platformOf, tiktokPublishedAt } = globalThis.MemSearchCollect
const links = (...ids) => ids.map((id) => ({ id: String(id), url: `u${id}` }))
const range = (n) => links(...Array.from({ length: n }, (_, i) => i + 1))

test('ссылки приводятся к единому виду', () => {
  assert.deepEqual(parseLink('/@a.b/video/123?lang=ru', 'https://www.tiktok.com/@me'),
    { id: '123', url: 'https://www.tiktok.com/@a.b/video/123' })
  assert.equal(parseLink('https://vk.com/clips?z=clip-5_77').url, 'https://vk.com/clip-5_77')
  assert.equal(parseLink('https://vkvideo.ru/clip9_8').id, '9_8')
})

test('чужие сайты, фото и обычные видео VK не берутся', () => {
  for (const href of ['https://tiktok.com.evil.ru/@a/video/1', 'https://www.tiktok.com/@a/photo/1',
    'https://vk.com/video-1_2', 'https://youtube.com/x', 'javascript:void 0']) {
    assert.equal(parseLink(href), null, href)
  }
  assert.equal(platformOf('chrome://extensions'), null)
})

test('пачка ограничена размером, неполная уходит только в конце', () => {
  const queue = createQueue({ platform: 'tiktok', scope: 'all' })
  assert.equal(queue.add(range(120)), 120)
  assert.equal(queue.add(range(120)), 0)
  assert.equal(queue.take(100).urls.length, 100)
  assert.equal(queue.take(100), null)
  assert.deepEqual(queue.take(100, true).cursor, '120')
  assert.equal(queue.take(100, true), null)
})

test('последние 200 учитывают уже отправленные', () => {
  const queue = createQueue({ platform: 'vk', scope: 'last200', sent: 150, cursor: '150' })
  queue.add(range(400))
  assert.equal(queue.take(100).urls.length, 50)
  assert.equal(queue.full(), true)
  assert.equal(queue.take(100, true), null)
})

test('продолжение начинается после cursor', () => {
  const queue = createQueue({ platform: 'vk', scope: 'all', cursor: '3', sent: 3 })
  queue.add(range(5))
  queue.endOfList()
  assert.deepEqual(queue.take(100, true).urls, ['u4', 'u5'])
})

test('если ролика cursor больше нет, отправляется весь список', () => {
  const queue = createQueue({ platform: 'vk', scope: 'all', cursor: '99' })
  queue.add(range(3))
  assert.equal(queue.take(100, true), null)
  queue.endOfList()
  assert.equal(queue.take(100, true).urls.length, 3)
})

test('за год: дата берётся из ID TikTok', () => {
  const now = Date.UTC(2026, 11, 23)
  const id = (ms) => String(BigInt(ms / 1000) << 32n)
  const recent = id(Date.UTC(2026, 5, 1))
  assert.equal(tiktokPublishedAt(recent), Date.UTC(2026, 5, 1))
  const queue = createQueue({ platform: 'tiktok', scope: 'year', now })
  queue.add(links(id(Date.UTC(2024, 0, 1)), recent))
  assert.equal(queue.take(100, true).cursor, recent)
})

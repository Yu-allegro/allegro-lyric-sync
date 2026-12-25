import { afterEach, expect, it, vi } from 'vitest'
import type { LyricProject } from '../types/project'
import type { Draft } from './drafts'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.resetModules()
})

function mockDatabase(firstEvent: 'onerror' | 'onblocked' | 'onsuccess' = 'onsuccess') {
  const rows = new Map<string, Draft>()
  const db = {
    close: vi.fn(),
    onclose: vi.fn(),
    onversionchange: vi.fn(),
    transaction() {
      const tx = {
        oncomplete: vi.fn(),
        objectStore: () => ({
          get: (key: string) => ({ result: rows.get(key) }),
          put: (value: Draft, key: string) => rows.set(key, value),
          delete: (key: string) => rows.delete(key),
        }),
      }
      queueMicrotask(() => tx.oncomplete())
      return tx
    },
  }
  const open = vi.fn(() => {
    const request = { result: db, onsuccess: vi.fn(), onerror: vi.fn(),
      onblocked: vi.fn(), error: new Error('open failed') }
    const event = firstEvent
    firstEvent = 'onsuccess'
    queueMicrotask(() => request[event]())
    return request
  })
  vi.stubGlobal('indexedDB', { open })
  return { db, open }
}

it('normalizes Windows paths for put, get and delete', async () => {
  mockDatabase()
  const { draftFor } = await import('./drafts')
  const draft = { base: '', savedAt: 1, project: {} as LyricProject }
  const path = 'C:\\Foo\\a.lyric.json'
  await draftFor(path, draft)
  expect(await draftFor('c:/foo/a.lyric.json')).toEqual(draft)
  await draftFor('c:/foo/a.lyric.json', null)
  expect(await draftFor(path)).toBeUndefined()
})

it.each(['onerror', 'onblocked'] as const)('retries after %s', async event => {
  const { open } = mockDatabase(event)
  const { draftFor } = await import('./drafts')
  const first = draftFor('')
  await expect(first).rejects.toThrow()
  await expect(draftFor('')).resolves.toBeUndefined()
  expect(open).toHaveBeenCalledTimes(2)
})

it('reopens after a close or version change', async () => {
  const { db, open } = mockDatabase()
  const { draftFor } = await import('./drafts')
  await draftFor('')
  db.onclose()
  await draftFor('')
  db.onversionchange()
  expect(db.close).toHaveBeenCalledOnce()
  await draftFor('')
  expect(open).toHaveBeenCalledTimes(3)
})

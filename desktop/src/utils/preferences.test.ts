import { beforeEach, describe, expect, it } from 'vitest'
import {
  DEFAULT_ALIGN_PREFS,
  loadAlignPrefs,
  loadRecentProjects,
  recordRecentProject,
  removeRecentProject,
  saveAlignPrefs,
} from './preferences'

function installMockStorage() {
  const map = new Map<string, string>()
  const storage = {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => {
      map.set(k, v)
    },
    removeItem: (k: string) => {
      map.delete(k)
    },
    clear: () => map.clear(),
    key: (i: number) => Array.from(map.keys())[i] ?? null,
    get length() {
      return map.size
    },
  } as Storage
  Object.defineProperty(globalThis, 'localStorage', {
    value: storage,
    configurable: true,
    writable: true,
  })
}

describe('preferences persistence', () => {
  beforeEach(() => {
    installMockStorage()
  })

  it('saves and restores alignment preferences with safe fallbacks', () => {
    expect(loadAlignPrefs()).toEqual(DEFAULT_ALIGN_PREFS)
    saveAlignPrefs({
      depth: 'auto',
      tracks: '日中',
      formats: ['kass', 'srt', 'lrc', 'elrc'],
      outdir: 'D:/subs',
      spectralSnap: true,
      qwenRescue: false,
      mmsEnabled: false,
      autoExport: false,
      openWhenDone: false,
    })
    expect(loadAlignPrefs()).toEqual({
      depth: 'auto',
      tracks: '日中',
      formats: ['kass', 'srt', 'lrc', 'elrc'],
      outdir: 'D:/subs',
      spectralSnap: true,
      qwenRescue: false,
      mmsEnabled: false,
      autoExport: false,
      openWhenDone: false,
    })
  })

  it('enables MMS for existing preferences without changing Qwen', () => {
    localStorage.setItem('allegro.alignPrefs.v1', '{"qwenRescue":false}')
    expect(loadAlignPrefs()).toMatchObject({ mmsEnabled: true, qwenRescue: false })
  })

  it('deduplicates, caps at 6, and removes recent projects', () => {
    for (let i = 1; i <= 8; i++) {
      recordRecentProject(`D:/songs/song${i}.lyric.json`, i * 100)
    }
    const list = loadRecentProjects()
    expect(list).toHaveLength(6)
    expect(list[0].name).toBe('song8.lyric.json')

    const bumped = recordRecentProject('D:/songs/song4.lyric.json', 9999)
    expect(bumped[0].name).toBe('song4.lyric.json')
    expect(bumped).toHaveLength(6)

    const removed = removeRecentProject('D:/songs/song4.lyric.json')
    expect(removed.some((r) => r.name === 'song4.lyric.json')).toBe(false)
  })
})

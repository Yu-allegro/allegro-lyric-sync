import { describe, expect, it } from 'vitest'
import { inferTrackKindFromPath, isMediaFile, isProjectFile, isTextFile } from './dropRouting'

describe('drop routing helpers', () => {
  it('detects file categories accurately', () => {
    expect(isProjectFile('D:/songs/星を探して.lyric.json')).toBe(true)
    expect(isProjectFile('D:/songs/demo.pjsk.json')).toBe(true)
    expect(isMediaFile('D:/songs/pv.mp4')).toBe(true)
    expect(isTextFile('D:/songs/yiden_zh.txt')).toBe(true)
  })

  it('infers specific track kinds from explicit filenames', () => {
    expect(inferTrackKindFromPath('D:/lyrics/yiden_zh.txt')).toBe('zh')
    expect(inferTrackKindFromPath('D:/lyrics/中文翻译.txt')).toBe('zh')
    expect(inferTrackKindFromPath('D:/lyrics/song.romaji.txt')).toBe('romaji')
    expect(inferTrackKindFromPath('D:/lyrics/手工罗马音.txt')).toBe('romaji')
    expect(inferTrackKindFromPath('D:/lyrics/song_en.txt')).toBe('en')
    expect(inferTrackKindFromPath('D:/lyrics/yiden_lyrics.txt')).toBe('ja')
    expect(inferTrackKindFromPath('D:/lyrics/日文原文.txt')).toBe('ja')
  })

  it('returns null for ambiguous filenames instead of assuming japanese', () => {
    expect(inferTrackKindFromPath('D:/lyrics/星を探して.txt')).toBeNull()
    expect(inferTrackKindFromPath('D:/lyrics/notes.txt')).toBeNull()
    expect(inferTrackKindFromPath('D:/lyrics/track1.txt')).toBeNull()
  })
})

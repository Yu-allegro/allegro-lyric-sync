import { describe, expect, it } from 'vitest'
import { formatElapsedSeconds, validateAlignForm } from './alignValidation'

const baseInput = {
  mediaPath: 'D:/songs/test.mp4',
  lyricsPath: 'D:/songs/ja.txt',
  lyricsCount: 24,
  lyricsError: '',
  romajiPath: '',
  romajiCount: null,
  romajiError: '',
  zhPath: '',
  zhCount: null,
  zhError: '',
  enPath: '',
  enCount: null,
  enError: '',
  tracks: '日罗中英',
  formats: ['srt', 'ass'] as Array<'srt' | 'ass'>,
  runtimeReady: true,
}

describe('align form validation', () => {
  it('allows start when required media, lyrics, and runtime are ready', () => {
    const res = validateAlignForm(baseInput)
    expect(res.canStart).toBe(true)
    expect(res.blockingReason).toBe('')
  })

  it('blocks when optional translation line count mismatches japanese lyrics', () => {
    const res = validateAlignForm({
      ...baseInput,
      zhPath: 'D:/songs/zh.txt',
      zhCount: 23,
    })
    expect(res.canStart).toBe(false)
    expect(res.trackErrors.zh).toContain('23 行')
    expect(res.blockingReason).toContain('23 行')
  })

  it('blocks when runtime is not ready', () => {
    const res = validateAlignForm({ ...baseInput, runtimeReady: false })
    expect(res.canStart).toBe(false)
    expect(res.blockingReason).toContain('环境体检')
  })

  it('formats elapsed seconds as mm:ss', () => {
    expect(formatElapsedSeconds(0)).toBe('00:00')
    expect(formatElapsedSeconds(65)).toBe('01:05')
  })
})

import type { ExportFormatKey } from '../types/project'

export interface AlignValidationInput {
  mediaPath: string
  lyricsPath: string
  lyricsCount: number
  lyricsError: string
  romajiPath: string
  romajiCount: number | null
  romajiError: string
  zhPath: string
  zhCount: number | null
  zhError: string
  enPath: string
  enCount: number | null
  enError: string
  tracks: string
  formats: ExportFormatKey[]
  runtimeReady: boolean
}

export interface AlignValidationResult {
  canStart: boolean
  blockingReason: string
  trackErrors: {
    romaji: string
    zh: string
    en: string
  }
}

export function validateAlignForm(input: AlignValidationInput): AlignValidationResult {
  const trackErrors = { romaji: '', zh: '', en: '' }

  const checkOpt = (
    key: 'romaji' | 'zh' | 'en',
    label: string,
    path: string,
    count: number | null,
    err: string,
  ) => {
    if (err) {
      trackErrors[key] = err
      return
    }
    if (path.trim() && count !== null && input.lyricsCount > 0 && count !== input.lyricsCount) {
      trackErrors[key] = `${label}共 ${count} 行，与日文歌词（${input.lyricsCount} 行）不一致`
    }
  }

  checkOpt('romaji', '手工罗马音', input.romajiPath, input.romajiCount, input.romajiError)
  checkOpt('zh', '中文字幕', input.zhPath, input.zhCount, input.zhError)
  checkOpt('en', '英文字幕', input.enPath, input.enCount, input.enError)

  if (!input.runtimeReady) {
    return {
      canStart: false,
      blockingReason: '推理环境尚未就绪，请先点击「环境体检」检查路径',
      trackErrors,
    }
  }
  if (!input.mediaPath.trim()) {
    return { canStart: false, blockingReason: '请先选择音视频文件', trackErrors }
  }
  if (!input.lyricsPath.trim() || input.lyricsError || input.lyricsCount <= 0) {
    return {
      canStart: false,
      blockingReason: input.lyricsError || '请先选择日文歌词文件',
      trackErrors,
    }
  }
  const firstTrackErr = trackErrors.romaji || trackErrors.zh || trackErrors.en
  if (firstTrackErr) {
    return { canStart: false, blockingReason: firstTrackErr, trackErrors }
  }
  if (!input.tracks.trim()) {
    return { canStart: false, blockingReason: '请至少选择一条输出轨道', trackErrors }
  }
  if (!input.formats.length) {
    return { canStart: false, blockingReason: '请至少选择一种输出格式', trackErrors }
  }

  return { canStart: true, blockingReason: '', trackErrors }
}

export function formatElapsedSeconds(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

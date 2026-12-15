export type DropTargetKey = 'media' | 'ja' | 'romaji' | 'zh' | 'en'
export type TrackDropKind = 'ja' | 'romaji' | 'zh' | 'en'

const MEDIA_EXTS = ['.mp4', '.mkv', '.mov', '.webm', '.wav', '.mp3', '.m4a', '.flac', '.aac', '.ogg', '.opus']

export function isProjectFile(path: string): boolean {
  const lower = path.toLowerCase()
  return lower.endsWith('.lyric.json') || lower.endsWith('.pjsk.json') || lower.endsWith('.json')
}

export function isMediaFile(path: string): boolean {
  const lower = path.toLowerCase()
  return MEDIA_EXTS.some((ext) => lower.endsWith(ext))
}

export function isTextFile(path: string): boolean {
  const lower = path.toLowerCase()
  return lower.endsWith('.txt') || lower.endsWith('.lrc')
}

export function inferTrackKindFromPath(path: string): TrackDropKind | null {
  const base = path.replace(/\\/g, '/').split('/').pop() ?? ''
  const stem = base.replace(/\.[^.]+$/, '').toLowerCase()
  if (!stem) return null

  const tokens = stem.split(/[^a-z0-9\u4e00-\u9fff]+/).filter(Boolean)

  if (
    stem.includes('romaji') ||
    stem.includes('罗马音') ||
    stem.includes('羅馬音') ||
    tokens.includes('roma') ||
    tokens.includes('ro')
  ) {
    return 'romaji'
  }

  if (
    stem.includes('中文') ||
    stem.includes('中字') ||
    stem.includes('中译') ||
    stem.includes('汉化') ||
    stem.includes('翻译') ||
    stem.includes('译文') ||
    tokens.includes('zh') ||
    tokens.includes('cn') ||
    tokens.includes('chs') ||
    tokens.includes('cht')
  ) {
    return 'zh'
  }

  if (
    stem.includes('英文') ||
    stem.includes('英语') ||
    stem.includes('english') ||
    tokens.includes('en') ||
    tokens.includes('eng')
  ) {
    return 'en'
  }

  if (
    stem.includes('日文') ||
    stem.includes('日语') ||
    stem.includes('原文') ||
    tokens.includes('lyrics') ||
    tokens.includes('lyric') ||
    tokens.includes('ja') ||
    tokens.includes('jp') ||
    tokens.includes('jpn')
  ) {
    return 'ja'
  }

  return null
}

export function findDropTargetAt(position?: { x: number; y: number }): DropTargetKey | null {
  if (!position || typeof document === 'undefined') return null
  const dpr = typeof window !== 'undefined' && window.devicePixelRatio > 0 ? window.devicePixelRatio : 1
  const x = position.x / dpr
  const y = position.y / dpr

  const nodes = document.querySelectorAll<HTMLElement>('[data-drop-target]')
  for (const el of nodes) {
    const rect = el.getBoundingClientRect()
    if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) {
      const key = el.dataset.dropTarget
      if (key === 'media' || key === 'ja' || key === 'romaji' || key === 'zh' || key === 'en') {
        return key
      }
    }
  }
  return null
}

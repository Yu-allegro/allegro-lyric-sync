import type { AlignDepth, ExportFormatKey } from '../types/project'

export interface AlignPreferences {
  depth: AlignDepth
  tracks: string
  formats: ExportFormatKey[]
  outdir: string
  spectralSnap: boolean
  qwenRescue: boolean
  mmsEnabled: boolean
  autoExport: boolean
  openWhenDone: boolean
}

export interface RecentProjectItem {
  path: string
  name: string
  openedAt: number
}

const ALIGN_PREFS_KEY = 'allegro.alignPrefs.v1'
const RECENT_PROJECTS_KEY = 'allegro.recentProjects.v1'
const MAX_RECENT_PROJECTS = 6

export const DEFAULT_ALIGN_PREFS: AlignPreferences = {
  depth: 'heavy',
  tracks: '日罗中英',
  formats: ['srt', 'ass'],
  outdir: '',
  spectralSnap: false,
  qwenRescue: true,
  mmsEnabled: true,
  autoExport: true,
  openWhenDone: true,
}

function getStorage(): Storage | null {
  try {
    if (typeof globalThis !== 'undefined' && 'localStorage' in globalThis && globalThis.localStorage) {
      return globalThis.localStorage
    }
  } catch {
    return null
  }
  return null
}

export function loadAlignPrefs(): AlignPreferences {
  const storage = getStorage()
  if (!storage) return { ...DEFAULT_ALIGN_PREFS, formats: [...DEFAULT_ALIGN_PREFS.formats] }
  try {
    const raw = storage.getItem(ALIGN_PREFS_KEY)
    if (!raw) return { ...DEFAULT_ALIGN_PREFS, formats: [...DEFAULT_ALIGN_PREFS.formats] }
    const parsed = JSON.parse(raw) as Partial<AlignPreferences>
    const depth =
      parsed.depth === 'heavy' || parsed.depth === 'auto' || parsed.depth === 'fast'
        ? parsed.depth
        : DEFAULT_ALIGN_PREFS.depth
    const validFormats = Array.isArray(parsed.formats)
      ? parsed.formats.filter((f): f is ExportFormatKey =>
          f === 'srt' || f === 'ass' || f === 'kass' || f === 'lrc' || f === 'elrc' || f === 'json',
        )
      : []
    return {
      depth,
      tracks: typeof parsed.tracks === 'string' && parsed.tracks.trim() ? parsed.tracks : DEFAULT_ALIGN_PREFS.tracks,
      formats: validFormats.length ? validFormats : [...DEFAULT_ALIGN_PREFS.formats],
      outdir: typeof parsed.outdir === 'string' ? parsed.outdir : '',
      spectralSnap: typeof parsed.spectralSnap === 'boolean' ? parsed.spectralSnap : DEFAULT_ALIGN_PREFS.spectralSnap,
      qwenRescue: typeof parsed.qwenRescue === 'boolean' ? parsed.qwenRescue : DEFAULT_ALIGN_PREFS.qwenRescue,
      mmsEnabled: typeof parsed.mmsEnabled === 'boolean' ? parsed.mmsEnabled : DEFAULT_ALIGN_PREFS.mmsEnabled,
      autoExport: typeof parsed.autoExport === 'boolean' ? parsed.autoExport : DEFAULT_ALIGN_PREFS.autoExport,
      openWhenDone: typeof parsed.openWhenDone === 'boolean' ? parsed.openWhenDone : DEFAULT_ALIGN_PREFS.openWhenDone,
    }
  } catch {
    return { ...DEFAULT_ALIGN_PREFS, formats: [...DEFAULT_ALIGN_PREFS.formats] }
  }
}

export function saveAlignPrefs(prefs: AlignPreferences): void {
  const storage = getStorage()
  if (!storage) return
  try {
    storage.setItem(ALIGN_PREFS_KEY, JSON.stringify(prefs))
  } catch {
    // Ignore storage quota errors
  }
}

export function loadRecentProjects(): RecentProjectItem[] {
  const storage = getStorage()
  if (!storage) return []
  try {
    const raw = storage.getItem(RECENT_PROJECTS_KEY)
    if (!raw) return []
    const arr = JSON.parse(raw) as unknown
    if (!Array.isArray(arr)) return []
    return arr
      .filter(
        (x): x is RecentProjectItem =>
          Boolean(x) &&
          typeof x === 'object' &&
          typeof (x as RecentProjectItem).path === 'string' &&
          typeof (x as RecentProjectItem).name === 'string' &&
          typeof (x as RecentProjectItem).openedAt === 'number',
      )
      .slice(0, MAX_RECENT_PROJECTS)
  } catch {
    return []
  }
}

export function recordRecentProject(path: string, now = Date.now()): RecentProjectItem[] {
  const trimmed = path.trim()
  if (!trimmed) return loadRecentProjects()
  const name = trimmed.replace(/\\/g, '/').split('/').pop() || trimmed
  const existing = loadRecentProjects().filter(
    (item) => item.path.toLowerCase() !== trimmed.toLowerCase(),
  )
  const next = [{ path: trimmed, name, openedAt: now }, ...existing].slice(0, MAX_RECENT_PROJECTS)
  const storage = getStorage()
  if (storage) {
    try {
      storage.setItem(RECENT_PROJECTS_KEY, JSON.stringify(next))
    } catch {
      // Ignore storage quota errors
    }
  }
  return next
}

export function removeRecentProject(path: string): RecentProjectItem[] {
  const next = loadRecentProjects().filter(
    (item) => item.path.toLowerCase() !== path.trim().toLowerCase(),
  )
  const storage = getStorage()
  if (storage) {
    try {
      storage.setItem(RECENT_PROJECTS_KEY, JSON.stringify(next))
    } catch {
      // Ignore storage quota errors
    }
  }
  return next
}

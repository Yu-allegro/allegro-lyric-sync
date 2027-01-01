import { extensions } from '../../../allegro_lyric_sync/subtitle_contract.json'

export type TrackKey = 'ja' | 'romaji' | 'zh' | 'en'
export type ExportFormatKey = 'srt' | 'ass' | 'kass' | 'lrc' | 'elrc' | 'json'

export interface WordSpan {
  word?: string
  text?: string
  start: number
  end: number
  confidence?: number
  [key: string]: unknown
}

export interface Segment {
  text: string
  start: number
  end: number
  confidence?: number | null
  words?: WordSpan[]
  pron_segments?: WordSpan[] | null
  pron?: {
    romaji?: string
    [key: string]: string | undefined
  } | null
  pron_segs?: {
    romaji?: WordSpan[]
    [key: string]: WordSpan[] | undefined
  } | null
  [key: string]: unknown
}

export interface RealignLineRequest {
  segment: Segment
  mediaPath: string
  floorSec: number
  ceilSec?: number | null
  language?: string | null
}

export interface RealignLineResult {
  status: 'ok' | 'unavailable' | 'failed' | 'error'
  message: string
  candidate?: Segment | null
  audioSource?: 'vocals' | 'mix' | null
  oldStart?: number | null
  oldEnd?: number | null
  newStart?: number | null
  newEnd?: number | null
  windowStart?: number | null
  windowEnd?: number | null
  wordCount?: number | null
  pronPreserved?: boolean | null
}

export interface LineRealignCandidate {
  lineIndex: number
  baseRevision: number
  original: Segment
  candidate: Segment
  audioSource: RealignLineResult['audioSource']
  oldStart: number
  oldEnd: number
  newStart: number
  newEnd: number
  windowStart: RealignLineResult['windowStart']
  windowEnd: RealignLineResult['windowEnd']
  wordCount: number
  pronPreserved: RealignLineResult['pronPreserved']
}

export type DiagnosticSegmentInput = Pick<Segment, 'start' | 'end' | 'confidence' | 'words'>
export type DiagnosticSeverity = 'error' | 'warning' | 'info'
export type DiagnosticKind = 'reversedBounds' | 'collapsedDuration' | 'overlap' | 'outsideLine'
  | 'unusuallyLongWord' | 'lowConfidence' | 'vocalSilence' | 'lateVocalOnset'
export type AcousticStatus = 'vocalCacheChecked' | 'unavailableNoAudio'
  | 'unavailableNoVocals' | 'unavailableUnreadable'
export type DiagnosticsFilter = 'all' | 'issues' | 'errors' | 'lowConfidence'

export interface DiagnosticFinding {
  id: string
  lineIndex: number
  wordIndex?: number
  kind: DiagnosticKind
  severity: DiagnosticSeverity
  title: string
  detail: string
  measuredMs?: number
}

export interface DiagnosticSummary {
  totalFindings: number
  errorCount: number
  warningCount: number
  affectedLineCount: number
  flaggedLineIndices: number[]
}

export interface DiagnosticReport {
  acousticStatus: AcousticStatus
  acousticNote: string
  summary: DiagnosticSummary
  findings: DiagnosticFinding[]
}

export interface SyncOutcome {
  segments: Segment[]
  depth: string
  engine: string
  alignment_text: string
  quality_score?: number | null
  key?: Record<string, unknown> | null
  tempo?: Record<string, unknown> | null
  vad_regions?: Array<[number, number]> | null
  routing?: Record<string, unknown>
  [key: string]: unknown
}

export interface ProjectPaths {
  media: string
  lyrics: string
  romaji: string
  zh: string
  en: string
}

export interface ProjectTexts {
  ja: string[]
  romaji: string[] | null
  zh: string[] | null
  en: string[] | null
}

export interface LyricProject {
  paths: ProjectPaths
  texts: ProjectTexts
  tracks: string
  formats: ExportFormatKey[]
  depth: string
  outdir: string
  open_when_done: boolean
  outcome: SyncOutcome | null
  aligned_media: Record<string, unknown>
  aligned_lyrics: string
}

export interface OpenProjectResult {
  path: string
  project: LyricProject
  mediaExists: boolean
  reuseError: string
}

export interface MediaStatusResult {
  exists: boolean
  identity: Record<string, unknown>
}

export interface WaveformPayload {
  wavPath: string
  duration: number
  binSec: number
  peaks: number[]
  vocals?: WaveformPayload | null
}

export interface GapFillReport {
  filledCount: number
  skippedLongCount: number
  skippedOverlapCount: number
  totalFilledSeconds: number
  maxFilledGap: number
  affectedIndices: number[]
}

export const TRACK_OPTIONS: Array<{ key: TrackKey; char: string; label: string }> = [
  { key: 'ja', char: '日', label: '日文原文' },
  { key: 'romaji', char: '罗', label: '罗马音' },
  { key: 'zh', char: '中', label: '中文字幕' },
  { key: 'en', char: '英', label: '英文字幕' },
]

export const FORMAT_OPTIONS: Array<{ key: ExportFormatKey; label: string; ext: string; hint: string }> = [
  { key: 'srt', label: 'SRT 字幕', ext: '.' + extensions.srt, hint: '剪映 / PR / 通用播放器' },
  { key: 'ass', label: 'ASS 字幕', ext: '.' + extensions.ass, hint: '带样式的多轨合块字幕' },
  { key: 'kass', label: '卡拉 OK 走字', ext: '.' + extensions.kass, hint: '含逐字扫色标签（\\kf）' },
  { key: 'lrc', label: 'LRC 歌词', ext: '.' + extensions.lrc, hint: '音乐播放器逐行歌词' },
  { key: 'elrc', label: '逐字 LRC 歌词', ext: '.' + extensions.elrc, hint: '音乐播放器逐字高亮（<mm:ss.xx>）' },
  { key: 'json', label: 'JSON 数据', ext: '.' + extensions.json, hint: '含逐字毫秒时间与元信息' },
]

export type AlignDepth = 'heavy' | 'auto' | 'fast'
export type AlignStatus = 'idle' | 'running' | 'stopping'
export type WorkbenchTab = 'align' | 'edit'

export interface ModelReport {
  fast: boolean
  heavy: boolean
  gpu: string
  rows: Array<{
    key: string
    title: string
    tier: 'base' | 'heavy' | 'optional'
    path: string
    bytes: number
    ok: boolean
    detail: string
  }>
}

export interface RuntimeInfo {
  modelPaths: Record<string, string>
  pythonPath: string
  repoRoot: string
  mmsStatus: string
  envFileExists: boolean
  envFilePath: string
  envOverride: string
  bundledSource: boolean
  ffmpegPath: string
  ready: boolean
  notes: string[]
  pythonOverride: string
}

export interface AvailableUpdateInfo {
  version: string
  date?: string
  body?: string
}

export interface DoctorResult {
  exitCode: number
  output: string
}

export interface LyricsPreviewResult {
  lineCount: number
  preview: string[]
}

export interface StartAlignRequest {
  mediaPath: string
  lyricsPath: string
  romajiPath: string
  zhPath: string
  enPath: string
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

export interface AlignProgressEvent {
  stage: string
  percent: number
  elapsedSec: number
}

export interface AlignLogEvent {
  level: string
  message: string
}

export interface AlignFinishedEvent {
  status: 'ok' | 'cancelled' | 'error'
  message: string
  error?: string
  project?: LyricProject
  exportedFiles: string[]
  exportError?: string
  elapsedSec: number
}

export interface StopAlignResult {
  state: 'idle' | 'graceful' | 'forced'
  message: string
}


import type { GapFillReport, Segment, WordSpan } from '../types/project'

export function cloneSegments(segments: Segment[]): Segment[] {
  return JSON.parse(JSON.stringify(segments)) as Segment[]
}

function roundMs(value: number): number {
  return Math.round(value * 1000) / 1000
}

function roundMicro(value: number): number {
  return Math.round(value * 1_000_000) / 1_000_000
}

export function formatMsTs(seconds: number): string {
  if (!Number.isFinite(seconds)) {
    throw new Error('时间必须是有效数字')
  }
  const clamped = Math.max(0, seconds)
  let ms = Math.round(clamped * 1000)
  const h = Math.floor(ms / 3_600_000)
  ms %= 3_600_000
  const m = Math.floor(ms / 60_000)
  ms %= 60_000
  const s = Math.floor(ms / 1000)
  ms %= 1000
  const pad2 = (n: number) => String(n).padStart(2, '0')
  const pad3 = (n: number) => String(n).padStart(3, '0')
  if (h > 0) {
    return `${h}:${pad2(m)}:${pad2(s)}.${pad3(ms)}`
  }
  return `${pad2(m)}:${pad2(s)}.${pad3(ms)}`
}

export function parseTs(text: string): number {
  const cleaned = text.trim().replace(',', '.')
  if (!cleaned) {
    throw new Error('时间不能为空')
  }
  const parts = cleaned.split(':')
  if (parts.length > 3) {
    throw new Error(`无法识别的时间格式：${text}`)
  }
  let total = 0
  if (parts.length === 1) {
    total = Number(parts[0])
  } else if (parts.length === 2) {
    const mins = Number(parts[0])
    const secs = Number(parts[1])
    if (!Number.isInteger(mins) || mins < 0 || secs < 0 || secs >= 60) {
      throw new Error(`时间范围无效：${text}`)
    }
    total = mins * 60 + secs
  } else {
    const hours = Number(parts[0])
    const mins = Number(parts[1])
    const secs = Number(parts[2])
    if (
      !Number.isInteger(hours) ||
      !Number.isInteger(mins) ||
      hours < 0 ||
      mins < 0 ||
      mins >= 60 ||
      secs < 0 ||
      secs >= 60
    ) {
      throw new Error(`时间范围无效：${text}`)
    }
    total = hours * 3600 + mins * 60 + secs
  }
  if (!Number.isFinite(total) || total < 0) {
    throw new Error(`时间不能为负数：${text}`)
  }
  return roundMs(total)
}

function iterSpanLists(seg: Segment): WordSpan[][] {
  const lists: WordSpan[][] = []
  if (Array.isArray(seg.pron_segments)) lists.push(seg.pron_segments)
  if (Array.isArray(seg.words)) {
    lists.push(seg.words)
  }
  if (seg.pron_segs && typeof seg.pron_segs === 'object') {
    for (const spans of Object.values(seg.pron_segs)) {
      if (Array.isArray(spans)) {
        lists.push(spans)
      }
    }
  }
  return lists
}

export function syncSegmentSpans(
  seg: Segment,
  oldStart: number,
  oldEnd: number,
  newStart: number,
  newEnd: number,
  translate?: boolean,
): void {
  const oldDur = oldEnd - oldStart
  const newDur = newEnd - newStart
  const delta = newStart - oldStart
  const isPureTranslation = translate ?? (Math.abs(newDur - oldDur) <= 0.001 + 1e-6 && Math.abs(delta) > 1e-9)

  for (const spans of iterSpanLists(seg)) {
    for (const span of spans) {
      if (!span || typeof span !== 'object') continue
      const s = span.start
      const e = span.end
      if (typeof s !== 'number' || typeof e !== 'number') continue
      if (!Number.isFinite(s) || !Number.isFinite(e)) continue
      const rawNs = isPureTranslation ? s + delta : s
      const rawNe = isPureTranslation ? e + delta : e
      const ns = Math.min(newEnd, Math.max(newStart, roundMs(rawNs)))
      const ne = Math.min(newEnd, Math.max(ns, roundMs(rawNe)))
      span.start = ns
      span.end = ne
    }
  }
}

export function updateSegmentTiming(
  segments: Segment[],
  index: number,
  start: number,
  end: number,
  options: {
    preventOverlap?: boolean
    minDuration?: number
    strict?: boolean
  } = {},
): Segment[] {
  const { preventOverlap = true, minDuration = 0.05, strict = false } = options
  if (index < 0 || index >= segments.length) {
    throw new Error(`行号超出范围: ${index}`)
  }
  if (!Number.isFinite(start) || !Number.isFinite(end)) {
    throw new Error('时间必须是有效数字')
  }

  const result = cloneSegments(segments)
  const seg = result[index]
  const oldStart = Number(seg.start)
  const oldEnd = Number(seg.end)
  let newStart: number
  let newEnd: number

  if (strict) {
    newStart = roundMs(start)
    newEnd = roundMs(end)
    if (newStart < 0) {
      throw new Error('开始时间不能早于 00:00.000')
    }
    if (newEnd <= newStart) {
      throw new Error('结束时间必须晚于开始时间')
    }
    if (preventOverlap) {
      if (index > 0 && newStart < roundMs(Number(result[index - 1].end)) - 1e-6) {
        throw new Error('开始时间不能早于上一句的结束时间')
      }
      if (
        index + 1 < result.length &&
        newEnd > roundMs(Number(result[index + 1].start)) + 1e-6
      ) {
        throw new Error('结束时间不能晚于下一句的开始时间')
      }
    }
  } else {
    newStart = Math.max(0, roundMs(start))
    newEnd = roundMs(end)
    const lo = preventOverlap && index > 0 ? roundMs(Number(result[index - 1].end)) : 0
    const hi =
      preventOverlap && index + 1 < result.length
        ? roundMs(Number(result[index + 1].start))
        : Number.POSITIVE_INFINITY
    if (preventOverlap && index > 0 && lo <= newEnd - minDuration + 1e-6) {
      newStart = Math.max(newStart, lo)
    }
    if (preventOverlap && index + 1 < result.length && hi >= newStart + minDuration - 1e-6) {
      newEnd = Math.min(newEnd, hi)
    }
    if (newEnd < newStart + minDuration) {
      if (!preventOverlap || newStart + minDuration <= hi + 1e-6) {
        newEnd = roundMs(newStart + minDuration)
      } else if (newEnd - minDuration >= lo - 1e-6) {
        newStart = roundMs(Math.max(0, newEnd - minDuration))
      } else {
        newEnd = Math.max(newStart, newEnd)
      }
    }
  }

  syncSegmentSpans(seg, oldStart, oldEnd, newStart, newEnd)
  seg.start = newStart
  seg.end = newEnd
  return result
}

export function nudgeSegment(
  segments: Segment[],
  index: number,
  options: {
    startDelta?: number
    endDelta?: number
    preventOverlap?: boolean
    minDuration?: number
  },
): Segment[] {
  const { startDelta = 0, endDelta = 0, preventOverlap = true, minDuration = 0.05 } = options
  if (index < 0 || index >= segments.length) {
    throw new Error(`行号超出范围: ${index}`)
  }
  const oldS = Number(segments[index].start)
  const oldE = Number(segments[index].end)

  if (Math.abs(startDelta - endDelta) < 1e-9 && Math.abs(startDelta) > 1e-9) {
    const result = cloneSegments(segments)
    const seg = result[index]
    const dur = Math.max(0, roundMs(oldE - oldS))
    const lo = preventOverlap && index > 0 ? roundMs(Number(result[index - 1].end)) : 0
    const hi =
      preventOverlap && index + 1 < result.length
        ? roundMs(Number(result[index + 1].start))
        : Number.POSITIVE_INFINITY
    let newS = Math.max(lo, roundMs(oldS + startDelta))
    if (Number.isFinite(hi) && hi >= lo + dur - 1e-6) {
      newS = Math.max(lo, Math.min(newS, roundMs(hi - dur)))
    }
    const newE = roundMs(newS + dur)
    syncSegmentSpans(seg, oldS, oldE, newS, newE, true)
    seg.start = newS
    seg.end = newE
    return result
  }

  return updateSegmentTiming(segments, index, oldS + startDelta, oldE + endDelta, {
    preventOverlap,
    minDuration,
  })
}

export function formatIndexRange(indices: number[]): string {
  const ordered = Array.from(new Set(indices.filter((i) => i >= 0))).sort((a, b) => a - b)
  if (!ordered.length) return ''
  const runs: Array<[number, number]> = []
  let start = ordered[0]
  let end = ordered[0]
  for (const idx of ordered.slice(1)) {
    if (idx === end + 1) {
      end = idx
    } else {
      runs.push([start, end])
      start = idx
      end = idx
    }
  }
  runs.push([start, end])
  const parts = runs.map(([a, b]) => (a === b ? `${a + 1}` : `${a + 1}–${b + 1}`))
  return `第 ${parts.join('、')} 行`
}

export function shiftSegments(
  segments: Segment[],
  delta: number,
  options: {
    startIndex?: number
    endIndex?: number | null
    indices?: number[] | null
  } = {},
): Segment[] {
  if (!Number.isFinite(delta)) {
    throw new Error('偏移量必须是有效数字')
  }
  const { startIndex = 0, endIndex = null, indices = null } = options
  const result = cloneSegments(segments)
  let targets: number[]
  if (indices != null) {
    targets = Array.from(new Set(indices.filter((i) => i >= 0 && i < result.length))).sort(
      (a, b) => a - b,
    )
  } else {
    const lo = Math.max(0, startIndex)
    const hi = Math.min(result.length, endIndex == null ? result.length : endIndex)
    targets = []
    for (let i = lo; i < hi; i++) targets.push(i)
  }

  const targetSet = new Set(targets)
  const lower = (i: number) => i > 0 && !targetSet.has(i - 1) ? result[i - 1].end : 0
  const upper = (i: number) =>
    i + 1 < result.length && !targetSet.has(i + 1) ? result[i + 1].start : Infinity
  for (const i of targets) {
    if (delta < 0) delta = Math.max(delta, Math.min(0, lower(i) - result[i].start))
    else if (delta > 0) delta = Math.min(delta, Math.max(0, upper(i) - result[i].end))
  }
  if (!delta) return result
  for (const i of targets) {
    const seg = result[i]
    const oldS = Number(seg.start)
    const oldE = Number(seg.end)
    // Round shared endpoints identically, then respect sub-millisecond outer boundaries.
    const floor = lower(i)
    const ceil = upper(i)
    let newS = Math.max(0, roundMs(oldS + delta))
    let newE = Math.max(newS, roundMs(oldE + delta))
    if (oldS >= floor) newS = Math.max(newS, floor)
    if (oldE <= ceil) newE = Math.max(newS, Math.min(newE, ceil))
    syncSegmentSpans(seg, oldS, oldE, newS, newE, true)
    seg.start = newS
    seg.end = newE
  }
  return result
}

function scanFillGaps(
  segments: Segment[],
  options: {
    maxGap: number | null
    keepGap: number
    startIndex: number
    endIndex: number | null
    indices: number[] | null
    mutate: boolean
  },
): { segments: Segment[]; report: GapFillReport } {
  const { maxGap, keepGap, startIndex, endIndex, indices, mutate } = options
  if (maxGap != null && (!Number.isFinite(maxGap) || maxGap <= 0)) {
    throw new Error('最大空隙阈值必须大于 0 秒')
  }
  if (!Number.isFinite(keepGap) || keepGap < 0) {
    throw new Error('保留间隔不能为负数')
  }

  const target = mutate ? cloneSegments(segments) : segments
  const report: GapFillReport = {
    filledCount: 0,
    skippedLongCount: 0,
    skippedOverlapCount: 0,
    totalFilledSeconds: 0,
    maxFilledGap: 0,
    affectedIndices: [],
  }

  let pairIndices: number[] = []
  if (indices != null) {
    const ordered = Array.from(new Set(indices.filter((i) => i >= 0 && i < target.length))).sort(
      (a, b) => a - b,
    )
    for (let k = 0; k + 1 < ordered.length; k++) {
      if (ordered[k + 1] === ordered[k] + 1) {
        pairIndices.push(ordered[k])
      }
    }
  } else {
    const lo = Math.max(0, startIndex)
    const hi = Math.min(target.length - 1, (endIndex == null ? target.length : endIndex) - 1)
    for (let i = lo; i < hi; i++) pairIndices.push(i)
  }

  for (const i of pairIndices) {
    const seg = target[i]
    const nxt = target[i + 1]
    const oldS = Number(seg.start)
    const oldE = Number(seg.end)
    const nextS = Number(nxt.start)
    const gap = roundMicro(nextS - oldE)
    if (gap < -1e-6) {
      report.skippedOverlapCount += 1
      continue
    }
    if (gap <= keepGap + 1e-6) {
      continue
    }
    if (maxGap != null && gap > maxGap + 1e-6) {
      report.skippedLongCount += 1
      continue
    }
    const newEnd = roundMs(nextS - keepGap)
    if (newEnd <= oldE + 1e-6) {
      continue
    }
    const added = roundMicro(newEnd - oldE)
    if (mutate) {
      syncSegmentSpans(seg, oldS, oldE, oldS, newEnd)
      seg.end = newEnd
    }
    report.filledCount += 1
    report.totalFilledSeconds = roundMicro(report.totalFilledSeconds + added)
    report.maxFilledGap = Math.max(report.maxFilledGap, gap)
    report.affectedIndices.push(i)
  }

  return { segments: target, report }
}

export function previewFillTextGaps(
  segments: Segment[],
  options: {
    maxGap?: number | null
    keepGap?: number
    startIndex?: number
    endIndex?: number | null
    indices?: number[] | null
  } = {},
): GapFillReport {
  return scanFillGaps(segments, {
    maxGap: options.maxGap === undefined ? 0.5 : options.maxGap,
    keepGap: options.keepGap ?? 0,
    startIndex: options.startIndex ?? 0,
    endIndex: options.endIndex ?? null,
    indices: options.indices ?? null,
    mutate: false,
  }).report
}

export function fillTextGaps(
  segments: Segment[],
  options: {
    maxGap?: number | null
    keepGap?: number
    startIndex?: number
    endIndex?: number | null
    indices?: number[] | null
  } = {},
): { segments: Segment[]; report: GapFillReport } {
  return scanFillGaps(segments, {
    maxGap: options.maxGap === undefined ? 0.5 : options.maxGap,
    keepGap: options.keepGap ?? 0,
    startIndex: options.startIndex ?? 0,
    endIndex: options.endIndex ?? null,
    indices: options.indices ?? null,
    mutate: true,
  })
}

export class TimingHistory {
  private readonly maxSteps: number
  private undoStack: Array<{ label: string; segments: Segment[] }> = []
  private redoStack: Array<{ label: string; segments: Segment[] }> = []

  constructor(maxSteps = 60) {
    this.maxSteps = Math.max(1, Math.trunc(maxSteps))
  }

  get canUndo(): boolean {
    return this.undoStack.length > 0
  }

  get canRedo(): boolean {
    return this.redoStack.length > 0
  }

  get undoLabel(): string {
    return this.undoStack.length > 0 ? this.undoStack[this.undoStack.length - 1].label : ''
  }

  get redoLabel(): string {
    return this.redoStack.length > 0 ? this.redoStack[this.redoStack.length - 1].label : ''
  }

  clear(): void {
    this.undoStack = []
    this.redoStack = []
  }

  push(label: string, beforeSegments: Segment[]): void {
    this.undoStack.push({ label, segments: cloneSegments(beforeSegments) })
    if (this.undoStack.length > this.maxSteps) {
      this.undoStack.splice(0, this.undoStack.length - this.maxSteps)
    }
    this.redoStack = []
  }

  undo(currentSegments: Segment[]): { label: string; segments: Segment[] } | null {
    const entry = this.undoStack.pop()
    if (!entry) return null
    this.redoStack.push({ label: entry.label, segments: cloneSegments(currentSegments) })
    return { label: entry.label, segments: cloneSegments(entry.segments) }
  }

  redo(currentSegments: Segment[]): { label: string; segments: Segment[] } | null {
    const entry = this.redoStack.pop()
    if (!entry) return null
    this.undoStack.push({ label: entry.label, segments: cloneSegments(currentSegments) })
    return { label: entry.label, segments: cloneSegments(entry.segments) }
  }
}

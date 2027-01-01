<script setup lang="ts">
import WordTimeline from './WordTimeline.vue'
import { rates } from '../utils/playback'
import { localFileToAssetUrl } from '../api/bridge'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ArrowLeftRight,
  FolderSearch,
  ListMusic,
  Play,
  Sparkles,
  Square,
  StepForward,
  Wand2,
  ZoomIn,
} from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import type { Segment, WaveformPayload } from '../types/project'
import { cloneSegments, formatMsTs, nudgeSegment, updateSegmentTiming } from '../utils/timing'

const emit = defineEmits<{
  openGapFill: []
  openShift: []
}>()

const store = useProjectStore()

const canvasRef = ref<HTMLCanvasElement | null>(null)
const mixRef = ref<HTMLAudioElement | null>(null)
const vocalRef = ref<HTMLAudioElement | null>(null)
const useVocals = ref(false)
const waveMode = ref<'mix' | 'vocals' | 'both'>('mix')
const audioRef = computed(() => useVocals.value ? vocalRef.value : mixRef.value)
const vocals = computed(() => store.waveform?.vocals)
const vocalSrc = computed(() => vocals.value ? localFileToAssetUrl(vocals.value.wavPath) : undefined)
watch(vocals, () => {
  useVocals.value = false
  waveMode.value = vocals.value ? 'both' : 'mix'
}, { immediate: true })

const pxPerSec = ref(95)
const viewStart = ref(0)
const hoverCursor = ref<'default' | 'ew-resize' | 'grab' | 'grabbing' | 'crosshair'>('default')

const RULER_H = 24
const WAVE_TOP = 26
const WAVE_BOT = 84
const TRACK_TOP = 90
const TRACK_BOT = 140
const CANVAS_H = 148
const EDGE_HIT_PX = 7
const SNAP_PX = 7

type DragMode = '' | 'playhead' | 'start' | 'end' | 'move' | 'marquee'
const dragState = ref<{
  mode: DragMode
  index: number
  anchorT: number
  origStart: number
  origEnd: number
  before: Segment[] | null
  working: Segment[] | null
  moved: boolean
  marqueeX0: number
  marqueeX1: number
}>({
  mode: '',
  index: -1,
  anchorT: 0,
  origStart: 0,
  origEnd: 0,
  before: null,
  working: null,
  moved: false,
  marqueeX0: 0,
  marqueeX1: 0,
})

let rafId: number | null = null
let resizeObserver: ResizeObserver | null = null
let activeStopAt: number | null = null
let currentCanvasWidth = 800

const displayedSegments = computed<Segment[]>(() => {
  if (dragState.value.working) return dragState.value.working
  return store.segments
})

const totalDuration = computed(() => {
  const wfDur = store.waveform?.duration ?? 0
  const segEnd = displayedSegments.value.reduce((acc, s) => Math.max(acc, s.end), 0)
  return Math.max(wfDur, segEnd + 2, 10)
})

function timeToX(t: number): number {
  return (t - viewStart.value) * pxPerSec.value
}

function xToTime(x: number): number {
  return viewStart.value + x / pxPerSec.value
}

function clampViewStart(next: number): number {
  const visibleSec = currentCanvasWidth / pxPerSec.value
  const maxStart = Math.max(0, totalDuration.value - visibleSec * 0.5)
  return Math.max(0, Math.min(maxStart, next))
}

let scrollFrame = 0
function ensureTimeVisible(t: number, smooth = false) {
  cancelAnimationFrame(scrollFrame)
  const visibleSec = currentCanvasWidth / pxPerSec.value
  const start = viewStart.value
  if (t >= start + 0.3 && t <= start + visibleSec - 0.5) return
  const target = clampViewStart(t - visibleSec * (t < start + 0.3 ? 0.25 : 0.35))
  if (!smooth || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    viewStart.value = target
    return
  }
  const began = performance.now()
  function step(now: number) {
    const progress = Math.min(1, (now - began) / 160)
    viewStart.value = start + (target - start) * (1 - (1 - progress) ** 3)
    if (progress < 1) scrollFrame = requestAnimationFrame(step)
  }
  scrollFrame = requestAnimationFrame(step)
}

function formatRulerTick(sec: number): string {
  const total = Math.max(0, Math.round(sec))
  const m = Math.floor(total / 60)
  const s = total % 60
  const h = Math.floor(m / 60)
  if (h > 0) {
    return `${h}:${String(m % 60).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  }
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function pickTickStep(pps: number): number {
  const candidates = [0.25, 0.5, 1, 2, 5, 10, 15, 30, 60]
  for (const step of candidates) {
    if (step * pps >= 72) return step
  }
  return 60
}

// Geometry depends on the viewport and immutable peaks, never on the playback clock.
const shapes = new WeakMap<WaveformPayload, { key: string; path: Path2D }>()

function waveformShape(layer: WaveformPayload, cssW: number, waveMid: number, waveHalf: number) {
  const key = [cssW, viewStart.value, pxPerSec.value, waveMid, waveHalf].join('/')
  const cached = shapes.get(layer)
  if (cached?.key === key) return cached.path
  const path = new Path2D()
  const stepPx = Math.max(2, Math.min(4, pxPerSec.value * layer.binSec))
  for (let px = 0; px < cssW; px += stepPx) {
    const t0 = xToTime(px)
    const t1 = xToTime(px + stepPx)
    if (t1 < 0 || t0 > layer.duration) continue
    const b0 = Math.max(0, Math.floor(t0 / layer.binSec))
    const b1 = Math.min(layer.peaks.length - 1, Math.floor(t1 / layer.binSec))
    let peak = 0
    for (let b = b0; b <= b1; b++) {
      if (layer.peaks[b] > peak) peak = layer.peaks[b]
    }
    const h = Math.max(1.5, peak * waveHalf)
    const barW = Math.max(1.5, stepPx - 0.8)
    path.roundRect(px, waveMid - h, barW, h * 2, Math.min(1.5, barW / 2))
  }
  shapes.set(layer, { key, path })
  return path
}

function drawCanvas() {
  if (store.wordMode) return
  const canvas = canvasRef.value
  if (!canvas) return
  const dpr = window.devicePixelRatio || 1
  const cssW = canvas.clientWidth || 800
  currentCanvasWidth = cssW
  const targetW = Math.round(cssW * dpr)
  const targetH = Math.round(CANVAS_H * dpr)
  if (canvas.width !== targetW || canvas.height !== targetH) {
    canvas.width = targetW
    canvas.height = targetH
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  ctx.save()
  ctx.scale(dpr, dpr)

  // Background
  ctx.fillStyle = '#FFFFFF'
  ctx.fillRect(0, 0, cssW, CANVAS_H)

  // Ruler strip with subtle Luka sakura gradient
  const rulerGrad = ctx.createLinearGradient(0, 0, 0, RULER_H)
  rulerGrad.addColorStop(0, '#FFF3F7')
  rulerGrad.addColorStop(1, '#FFE6EE')
  ctx.fillStyle = rulerGrad
  ctx.fillRect(0, 0, cssW, RULER_H)

  // Track strip
  ctx.fillStyle = '#FFF8FA'
  ctx.fillRect(0, TRACK_TOP - 2, cssW, TRACK_BOT - TRACK_TOP + 6)

  // Horizontal dividers
  ctx.strokeStyle = '#EED3DC'
  ctx.lineWidth = 1
  ctx.beginPath()
  ctx.moveTo(0, RULER_H + 0.5)
  ctx.lineTo(cssW, RULER_H + 0.5)
  ctx.moveTo(0, TRACK_TOP - 2.5)
  ctx.lineTo(cssW, TRACK_TOP - 2.5)
  ctx.stroke()

  const visibleStart = viewStart.value
  const visibleEnd = visibleStart + cssW / pxPerSec.value
  const step = pickTickStep(pxPerSec.value)
  const firstTick = Math.floor(visibleStart / step) * step

  // Grid lines & ruler ticks (major + minor sub-ticks)
  ctx.font = '11px "Cascadia Mono", Consolas, monospace'
  ctx.textBaseline = 'middle'
  for (let t = firstTick; t <= visibleEnd + step; t += step) {
    const x = timeToX(t)
    const halfX = timeToX(t + step * 0.5)
    if (halfX >= -1 && halfX <= cssW + 1 && step * pxPerSec.value >= 56) {
      ctx.strokeStyle = '#FBEFF3'
      ctx.beginPath()
      ctx.moveTo(Math.round(halfX) + 0.5, RULER_H)
      ctx.lineTo(Math.round(halfX) + 0.5, CANVAS_H)
      ctx.stroke()

      ctx.strokeStyle = '#E5C5D0'
      ctx.beginPath()
      ctx.moveTo(Math.round(halfX) + 0.5, RULER_H - 3)
      ctx.lineTo(Math.round(halfX) + 0.5, RULER_H)
      ctx.stroke()
    }

    if (x < -1 || x > cssW + 1) continue
    ctx.strokeStyle = '#F6E3EA'
    ctx.beginPath()
    ctx.moveTo(Math.round(x) + 0.5, RULER_H)
    ctx.lineTo(Math.round(x) + 0.5, CANVAS_H)
    ctx.stroke()

    ctx.strokeStyle = '#D1ABB8'
    ctx.beginPath()
    ctx.moveTo(Math.round(x) + 0.5, RULER_H - 6)
    ctx.lineTo(Math.round(x) + 0.5, RULER_H)
    ctx.stroke()

    ctx.fillStyle = '#684B58'
    ctx.fillText(formatRulerTick(t), x + 4, RULER_H / 2)
  }

  // Waveform lane
  const wf = waveMode.value === 'vocals' ? vocals.value : store.waveform
  const waveMid = (WAVE_TOP + WAVE_BOT) / 2
  const waveHalf = (WAVE_BOT - WAVE_TOP) / 2 - 2
  ctx.strokeStyle = '#F4DFE6'
  ctx.beginPath()
  ctx.moveTo(0, waveMid)
  ctx.lineTo(cssW, waveMid)
  ctx.stroke()

  if (wf && wf.peaks.length > 0) {
    const layers = waveMode.value === 'both' && vocals.value ? [wf, vocals.value] : [wf]
    const playedGrad = ctx.createLinearGradient(0, WAVE_TOP, 0, WAVE_BOT)
    playedGrad.addColorStop(0, '#BF3F6B')
    playedGrad.addColorStop(0.5, '#E67399')
    playedGrad.addColorStop(1, '#BF3F6B')

    const unplayedGrad = ctx.createLinearGradient(0, WAVE_TOP, 0, WAVE_BOT)
    unplayedGrad.addColorStop(0, '#F7B0C4')
    unplayedGrad.addColorStop(0.5, '#FFCBD9')
    unplayedGrad.addColorStop(1, '#F7B0C4')

    for (const layer of layers) {
      const isVocal = layer === vocals.value
      const shape = waveformShape(layer, cssW, waveMid, waveHalf)
      ctx.fillStyle = isVocal ? '#42ACA7' : unplayedGrad
      ctx.fill(shape)
      ctx.save()
      ctx.beginPath()
      ctx.rect(0, WAVE_TOP, Math.max(0, timeToX(store.playhead)), WAVE_BOT - WAVE_TOP)
      ctx.clip()
      ctx.fillStyle = isVocal ? '#146D72' : playedGrad
      ctx.fill(shape)
      ctx.restore()
    }
  } else {
    ctx.fillStyle = '#765866'
    ctx.font = '12px "Microsoft YaHei UI", sans-serif'
    const msg = store.waveformLoading
      ? '正在抽取 24kHz 试听波形…'
      : store.waveformError
        ? '暂无音频波形，可点击下方按钮重新关联音视频'
        : '当前工程未关联音视频'
    ctx.fillText(msg, 12, waveMid)
  }

  // Subtitle blocks
  const segs = displayedSegments.value
  const selectedSet = new Set(store.selectedIndices)
  const activeIdx = store.activeIndex

  for (let i = 0; i < segs.length; i++) {
    const seg = segs[i]
    const x0 = timeToX(seg.start)
    const x1 = timeToX(seg.end)
    if (x1 < -4 || x0 > cssW + 4) continue

    const left = Math.max(0, x0)
    const right = Math.min(cssW, x1)
    const w = Math.max(4, right - left)

    const isSelected = selectedSet.has(i)
    const isActive = activeIdx === i
    const severity = store.isLineReviewed(i) ? null : store.lineMaxSeverity(i)

    // Gap hairline hint to next block when gap <= 0.5s
    if (i + 1 < segs.length) {
      const nextX0 = timeToX(segs[i + 1].start)
      const gapSec = segs[i + 1].start - seg.end
      if (gapSec > 0.002 && gapSec <= 0.5 && x1 >= 0 && nextX0 <= cssW && nextX0 - x1 >= 2) {
        ctx.fillStyle = 'rgba(212, 61, 114, 0.14)'
        ctx.fillRect(x1, TRACK_TOP + 10, nextX0 - x1, TRACK_BOT - TRACK_TOP - 20)
      }
    }

    let fill = '#FFFFFF'
    let stroke = '#E2C2CD'
    let textColor = '#301A24'
    if (severity === 'error') {
      fill = '#FFF0F4'
      stroke = '#D9557A'
      textColor = '#8F1D3A'
    } else if (severity) {
      fill = '#FFF6DE'
      stroke = '#DFB654'
      textColor = '#6E4B00'
    } else if (isSelected) {
      fill = '#FFEAF0'
      stroke = '#BF3F6B'
    }

    const bx = left + 0.5
    const by = TRACK_TOP + 2.5
    const bw = Math.max(3, w - 1)
    const bh = TRACK_BOT - TRACK_TOP - 5

    ctx.save()
    if (isActive) {
      ctx.shadowColor = 'rgba(191, 63, 107, 0.22)'
      ctx.shadowBlur = 8
      ctx.shadowOffsetY = 2
    }
    ctx.fillStyle = fill
    ctx.strokeStyle = stroke
    ctx.lineWidth = isActive ? 1.8 : 1
    ctx.beginPath()
    ctx.roundRect(bx, by, bw, bh, 6)
    ctx.fill()
    ctx.restore()
    ctx.strokeStyle = stroke
    ctx.lineWidth = isActive ? 1.8 : 1
    ctx.stroke()

    // Clip word markers and the inner highlight to the rounded subtitle block.
    if (bw >= 8) {
      ctx.save()
      ctx.beginPath()
      ctx.roundRect(bx, by, bw, bh, 6)
      ctx.clip()

      if (severity && seg.words) {
        for (const finding of store.findingsForLine(i)) {
          if (finding.wordIndex === undefined) continue
          const word = seg.words[finding.wordIndex]
          const start = timeToX(word.start)
          const end = timeToX(word.end)
          if (Math.max(start, end) < 0 || Math.min(start, end) > cssW) continue
          const x = Math.max(bx + 2, Math.min(bx + bw - 6, Math.min(start, end)))
          ctx.fillStyle = finding.severity === 'error' ? '#C92A50' : '#C9840E'
          ctx.beginPath()
          ctx.roundRect(x, by + bh - 7, Math.min(bx + bw - 2 - x, Math.max(4, Math.abs(end - start))), 4, 2)
          ctx.fill()
        }
      }

      ctx.strokeStyle = 'rgba(255, 255, 255, 0.7)'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(bx + 4, by + 1)
      ctx.lineTo(bx + bw - 2, by + 1)
      ctx.stroke()
      ctx.restore()
    }

    // Active block edge grip handles
    if (isActive && w >= 38) {
      const gripY0 = by + bh * 0.34
      const gripY1 = by + bh * 0.66
      ctx.strokeStyle = 'rgba(191, 63, 107, 0.55)'
      ctx.lineWidth = 1.4
      ctx.beginPath()
      ctx.moveTo(bx + 6, gripY0)
      ctx.lineTo(bx + 6, gripY1)
      ctx.moveTo(bx + bw - 5, gripY0)
      ctx.lineTo(bx + bw - 5, gripY1)
      ctx.stroke()
    }

    if (w >= 26) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(left + 7, TRACK_TOP + 4, Math.max(0, w - 14), TRACK_BOT - TRACK_TOP - 8)
      ctx.clip()
      ctx.fillStyle = textColor
      ctx.font = isActive
        ? '600 12px "Microsoft YaHei UI", sans-serif'
        : '500 12px "Microsoft YaHei UI", sans-serif'
      ctx.textBaseline = 'middle'
      ctx.fillText(`${i + 1}. ${seg.text}`, left + 10, (TRACK_TOP + TRACK_BOT) / 2)
      ctx.restore()
    }
  }

  // Marquee selection box
  if (dragState.value.mode === 'marquee') {
    const mx0 = Math.min(dragState.value.marqueeX0, dragState.value.marqueeX1)
    const mx1 = Math.max(dragState.value.marqueeX0, dragState.value.marqueeX1)
    ctx.fillStyle = 'rgba(191, 63, 107, 0.14)'
    ctx.strokeStyle = '#BF3F6B'
    ctx.lineWidth = 1.25
    ctx.fillRect(mx0, TRACK_TOP, mx1 - mx0, TRACK_BOT - TRACK_TOP)
    ctx.strokeRect(mx0 + 0.5, TRACK_TOP + 0.5, Math.max(1, mx1 - mx0 - 1), TRACK_BOT - TRACK_TOP - 1)
  }

  // Playhead with soft rose halo
  const phX = timeToX(store.playhead)
  if (phX >= -2 && phX <= cssW + 2) {
    ctx.strokeStyle = 'rgba(217, 43, 107, 0.20)'
    ctx.lineWidth = 5
    ctx.beginPath()
    ctx.moveTo(phX, 0)
    ctx.lineTo(phX, CANVAS_H)
    ctx.stroke()

    ctx.strokeStyle = '#D92B6B'
    ctx.lineWidth = 1.8
    ctx.beginPath()
    ctx.moveTo(phX, 0)
    ctx.lineTo(phX, CANVAS_H)
    ctx.stroke()

    ctx.fillStyle = '#D92B6B'
    ctx.beginPath()
    ctx.moveTo(phX - 6, 0)
    ctx.lineTo(phX + 6, 0)
    ctx.lineTo(phX + 6, 3)
    ctx.lineTo(phX, 10)
    ctx.lineTo(phX - 6, 3)
    ctx.closePath()
    ctx.fill()
  }

  ctx.restore()
}

function hitTestTrack(x: number, y: number): { kind: 'ruler' | 'start' | 'end' | 'move' | 'empty'; index: number } {
  if (y <= RULER_H + 4 || y < TRACK_TOP - 4) {
    return { kind: 'ruler', index: -1 }
  }
  const segs = displayedSegments.value
  for (let i = 0; i < segs.length; i++) {
    const x0 = timeToX(segs[i].start)
    const x1 = timeToX(segs[i].end)
    if (x < x0 - EDGE_HIT_PX || x > x1 + EDGE_HIT_PX) continue
    if (i > 0 && x < x0 && x < timeToX(segs[i - 1].end)) continue
    if (i + 1 < segs.length && x > x1 && x > timeToX(segs[i + 1].start)) continue
    if (Math.abs(x - x0) <= EDGE_HIT_PX && x - x0 < x1 - x) {
      return { kind: 'start', index: i }
    }
    if (Math.abs(x - x1) <= EDGE_HIT_PX && x >= x0) {
      return { kind: 'end', index: i }
    }
    if (x >= x0 && x <= x1) {
      return { kind: 'move', index: i }
    }
  }
  return { kind: 'empty', index: -1 }
}

function snapCandidateTime(t: number, ignoreIndex: number, candidates: number[]): number {
  const thresholdSec = SNAP_PX / pxPerSec.value
  let best = t
  let bestDist = thresholdSec
  for (const c of candidates) {
    const d = Math.abs(t - c)
    if (d <= bestDist) {
      best = c
      bestDist = d
    }
  }
  void ignoreIndex
  return best
}

function scrubTo(t: number) {
  activeStopAt = null
  store.playhead = t
  if (store.isPlaying) {
    store.playMode = 'continuous'
    if (audioRef.value) audioRef.value.currentTime = t
  }
}

function onPointerDown(e: PointerEvent) {
  cancelAnimationFrame(scrollFrame)
  if (e.button !== 0) return
  const canvas = canvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  const x = e.clientX - rect.left
  const y = e.clientY - rect.top
  const hit = hitTestTrack(x, y)

  canvas.setPointerCapture(e.pointerId)

  if (hit.kind === 'ruler') {
    const t = Math.max(0, xToTime(x))
    scrubTo(t)
    dragState.value = {
      mode: 'playhead',
      index: -1,
      anchorT: t,
      origStart: 0,
      origEnd: 0,
      before: null,
      working: null,
      moved: false,
      marqueeX0: 0,
      marqueeX1: 0,
    }
    drawCanvas()
    return
  }

  if (hit.kind === 'empty') {
    dragState.value = {
      mode: 'marquee',
      index: -1,
      anchorT: 0,
      origStart: 0,
      origEnd: 0,
      before: null,
      working: null,
      moved: false,
      marqueeX0: x,
      marqueeX1: x,
    }
    drawCanvas()
    return
  }

  const idx = hit.index
  const seg = store.segments[idx]
  if (!seg) return

  if (e.shiftKey || e.ctrlKey || e.metaKey) {
    store.selectRow(idx, {
      range: e.shiftKey,
      toggle: e.ctrlKey || e.metaKey,
      syncPlayhead: false,
    })
  } else if (!store.selectedIndices.includes(idx)) {
    store.selectRow(idx, { syncPlayhead: false })
  } else {
    store.activeIndex = idx
  }

  dragState.value = {
    mode: hit.kind,
    index: idx,
    anchorT: xToTime(x),
    origStart: seg.start,
    origEnd: seg.end,
    before: cloneSegments(store.segments),
    working: cloneSegments(store.segments),
    moved: false,
    marqueeX0: 0,
    marqueeX1: 0,
  }
  drawCanvas()
}

function onPointerMove(e: PointerEvent) {
  const canvas = canvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  const x = e.clientX - rect.left
  const y = e.clientY - rect.top
  const st = dragState.value

  if (!st.mode) {
    const hit = hitTestTrack(x, y)
    if (hit.kind === 'start' || hit.kind === 'end') hoverCursor.value = 'ew-resize'
    else if (hit.kind === 'move') hoverCursor.value = 'grab'
    else if (hit.kind === 'empty') hoverCursor.value = 'crosshair'
    else hoverCursor.value = 'default'
    return
  }

  if (st.mode === 'playhead') {
    const t = Math.max(0, Math.min(totalDuration.value, xToTime(x)))
    scrubTo(t)
    drawCanvas()
    return
  }

  if (st.mode === 'marquee') {
    st.marqueeX1 = x
    st.moved = true
    drawCanvas()
    return
  }

  if (!st.before) return
  const tNow = xToTime(x)
  const dt = tNow - st.anchorT
  if (Math.abs(dt) > 0.002) st.moved = true

  const base = st.before
  const idx = st.index
  const prevEnd = idx > 0 ? base[idx - 1].end : 0
  const nextStart = idx + 1 < base.length ? base[idx + 1].start : Number.POSITIVE_INFINITY
  const snapPoints = [store.playhead]
  if (idx > 0) snapPoints.push(prevEnd)
  if (idx + 1 < base.length) snapPoints.push(nextStart)

  if (st.mode === 'start') {
    const raw = snapCandidateTime(st.origStart + dt, idx, snapPoints)
    st.working = updateSegmentTiming(base, idx, raw, st.origEnd, { preventOverlap: true })
  } else if (st.mode === 'end') {
    const raw = snapCandidateTime(st.origEnd + dt, idx, snapPoints)
    st.working = updateSegmentTiming(base, idx, st.origStart, raw, { preventOverlap: true })
  } else if (st.mode === 'move') {
    const dur = st.origEnd - st.origStart
    let s = st.origStart + dt
    const snappedS = snapCandidateTime(s, idx, snapPoints)
    if (snappedS !== s) {
      s = snappedS
    } else {
      const snappedE = snapCandidateTime(s + dur, idx, snapPoints)
      if (snappedE !== s + dur) s = snappedE - dur
    }
    st.working = nudgeSegment(base, idx, {
      startDelta: s - st.origStart,
      endDelta: s - st.origStart,
      preventOverlap: true,
    })
  }
  drawCanvas()
}

function onPointerUp(e: PointerEvent) {
  const st = dragState.value
  if (!st.mode) return

  if (st.mode === 'marquee') {
    const mx0 = Math.min(st.marqueeX0, st.marqueeX1)
    const mx1 = Math.max(st.marqueeX0, st.marqueeX1)
    if (mx1 - mx0 >= 6) {
      const t0 = xToTime(mx0)
      const t1 = xToTime(mx1)
      const hits: number[] = []
      store.segments.forEach((s, i) => {
        if (s.end >= t0 && s.start <= t1) hits.push(i)
      })
      if (hits.length > 0) {
        store.setSelectedRange(hits, hits[0])
      }
    }
  } else if ((st.mode === 'start' || st.mode === 'end' || st.mode === 'move') && st.moved && st.working && st.before) {
    const labelMap: Record<'start' | 'end' | 'move', string> = {
      start: `拖动调整第 ${st.index + 1} 行开始时间`,
      end: `拖动调整第 ${st.index + 1} 行结束时间`,
      move: `拖动平移第 ${st.index + 1} 行`,
    }
    store.commitTiming(labelMap[st.mode], st.working, st.before)
  }

  cancelDrag(e)
}

function cancelDrag(e?: PointerEvent) {
  const canvas = canvasRef.value
  if (e && canvas?.hasPointerCapture(e.pointerId)) canvas.releasePointerCapture(e.pointerId)
  if (!dragState.value.mode) return
  dragState.value = {
    mode: '',
    index: -1,
    anchorT: 0,
    origStart: 0,
    origEnd: 0,
    before: null,
    working: null,
    moved: false,
    marqueeX0: 0,
    marqueeX1: 0,
  }
  hoverCursor.value = 'default'
  drawCanvas()
}

function onWheel(e: WheelEvent) {
  cancelAnimationFrame(scrollFrame)
  const canvas = canvasRef.value
  if (!canvas) return
  if (e.ctrlKey) {
    const rect = canvas.getBoundingClientRect()
    const x = e.clientX - rect.left
    const anchorT = xToTime(x)
    const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18
    pxPerSec.value = Math.max(25, Math.min(400, Math.round(pxPerSec.value * factor)))
    viewStart.value = clampViewStart(anchorT - x / pxPerSec.value)
    drawCanvas()
    return
  }
  const deltaPx = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY
  viewStart.value = clampViewStart(viewStart.value + (deltaPx * 0.8) / pxPerSec.value)
  drawCanvas()
}

// Audio playback synchronization
function stopRaf() {
  if (rafId !== null) {
    cancelAnimationFrame(rafId)
    rafId = null
  }
}

let startAt = 0
let generation = 0

function applyRate() {
  if (audioRef.value) audioRef.value.playbackRate = store.playbackRate
}
watch(() => store.playbackRate, applyRate)

async function playAt(time: number, mode: 'line' | 'continuous') {
  const audio = audioRef.value
  if (!audio) return
  const id = ++generation
  stopRaf()
  try {
    applyRate()
    audio.currentTime = Math.max(0, time)
    store.playhead = time
    ensureTimeVisible(time)
    await audio.play()
    if (generation !== id) return
    store.isPlaying = true
    store.playMode = mode
    startPlaybackLoop()
  } catch (err) {
    if (generation !== id) return
    store.stopAudio()
    store.setStatus(`音频试听启动失败：${String(err)}`, 'warning')
  }
}

function switchSource() {
  const time = store.isPlaying ? audioRef.value?.currentTime ?? store.playhead : store.playhead
  generation++
  audioRef.value?.pause()
  useVocals.value = !useVocals.value
  if (store.isPlaying) void playAt(time, activeStopAt === null ? 'continuous' : 'line')
}

function finishLine() {
  if (store.loopActiveLine && activeStopAt !== null && startAt < activeStopAt &&
      startAt < (audioRef.value?.duration ?? 0)) {
    void playAt(startAt, 'line')
  } else {
    if (activeStopAt !== null) store.playhead = activeStopAt
    store.stopAudio()
  }
}

function startPlaybackLoop() {
  stopRaf()
  const tick = () => {
    const audio = audioRef.value
    if (audio?.ended) return // The ended event handles the last line, even without a frame tick.
    if (!audio || audio.paused) {
      store.isPlaying = false
      store.playMode = 'idle'
      rafId = null
      drawCanvas()
      return
    }
    const now = audio.currentTime
    store.playhead = now
    ensureTimeVisible(now)
    if (activeStopAt !== null && now >= activeStopAt) {
      finishLine()
      return
    }
    drawCanvas()
    rafId = requestAnimationFrame(tick)
  }
  rafId = requestAnimationFrame(tick)
}

watch(
  () => store.playRequest,
  async (req) => {
    if (!req || !audioRef.value || !store.audioSrc) return
    startAt = req.startTime
    activeStopAt = req.stopTime
    await playAt(startAt, req.stopTime === null ? 'continuous' : 'line')
  },
)

watch(
  () => store.stopRequestId,
  () => {
    generation++
    activeStopAt = null
    stopRaf()
    mixRef.value?.pause()
    vocalRef.value?.pause()
    drawCanvas()
  },
)

watch(
  [() => store.activeIndex, () => store.focusedWordIndex, () => store.wordMode, () => store.selectedIndices],
  ([idx, focus, wordMode]) => {
    cancelAnimationFrame(scrollFrame)
    if (wordMode) return
    const line = idx === null ? undefined : store.segments[idx]
    if (line && !store.isPlaying && !dragState.value.mode) {
      const word = focus === null ? undefined : line.words?.[focus]
      ensureTimeVisible(word?.start ?? line.start, true)
    }
    drawCanvas()
  },
  { flush: 'post' },
)

watch(
  () => [
    store.diagnosticsReport, ...store.reviewedLineIndices,
    store.isPlaying ? null : store.playhead, store.segments, store.waveform,
    waveMode.value, pxPerSec.value, viewStart.value,
  ],
  () => drawCanvas(),
  { deep: false },
)

onMounted(() => {
  if (canvasRef.value?.clientWidth) currentCanvasWidth = canvasRef.value.clientWidth
  ensureTimeVisible(store.playhead)
  drawCanvas()
  if (canvasRef.value && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => drawCanvas())
    resizeObserver.observe(canvasRef.value)
  }
})

onBeforeUnmount(() => {
  cancelAnimationFrame(scrollFrame)
  generation++
  mixRef.value?.pause()
  vocalRef.value?.pause()
  store.stopAudio()
  stopRaf()
  resizeObserver?.disconnect()
})
</script>

<template>
  <section
    class="wave-panel studio-card studio-card-dense p-[var(--pad-card-dense)] flex flex-col gap-[var(--space-3)]"
    aria-label="波形与字幕时间轴"
  >
    <audio
      ref="mixRef"
      :src="store.audioSrc || undefined"
      preload="auto"
      @loadedmetadata="applyRate"
      @ended="!useVocals && finishLine()"
    />
    <audio ref="vocalRef" :src="vocalSrc" preload="auto" @loadedmetadata="applyRate"
      @ended="useVocals && finishLine()"
    />

    <!-- 播放、试听模式与缩放 -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          :disabled="!store.audioSrc"
          class="btn-tactile ctrl-sm gap-1.5 rounded-full bg-[var(--accent-soft)] border border-white/85 px-2.5 font-semibold text-[var(--accent-active)] hover:bg-[var(--accent-soft-hover)] disabled:opacity-45 disabled:pointer-events-none cursor-pointer shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_2px_8px_-2px_rgba(191,63,107,0.24)]"
          title="播放当前选中句 (Space)"
          @click="store.playActiveLine()"
        >
          <Play class="h-3.5 w-3.5 fill-current" />
          播放本句
        </button>

        <button
          type="button"
          :disabled="!store.audioSrc"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-2.5 font-medium disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
          title="从播放指针位置连续试听"
          @click="store.playContinuousFromPlayhead()"
        >
          <StepForward class="h-3.5 w-3.5 text-[var(--accent)]" />
          从指针连播
        </button>

        <button
          type="button"
          :disabled="!store.isPlaying"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-2.5 font-medium text-[var(--danger)] hover:bg-[var(--danger-soft)] hover:border-[var(--danger-border)] disabled:opacity-40 disabled:pointer-events-none cursor-pointer"
          @click="store.stopAudio()"
        >
          <Square class="h-3 w-3 fill-current" />
          停止
        </button>

        <span class="toolbar-divider" aria-hidden="true" />
        <button type="button" class="btn-tactile btn-toggle-studio ctrl-sm" :aria-pressed="store.wordMode"
          @click="store.stopAudio(); store.wordMode = !store.wordMode">逐字校轴</button>
        <select v-model.number="store.playbackRate" class="studio-select-sm" aria-label="试听倍速" title="逗号减速，句号加速">
          <option v-for="rate in rates" :key="rate" :value="rate">{{ rate }}×</option>
        </select>
        <button type="button" class="btn-tactile btn-toggle-studio ctrl-sm" :aria-pressed="store.loopActiveLine"
          title="仅循环单句试听（L）" @click="store.loopActiveLine = !store.loopActiveLine">单句循环</button>
        <template v-if="vocals">
          <select v-model="waveMode" class="studio-select-sm" aria-label="波形显示">
            <option value="both">叠加波形</option>
            <option value="mix">原曲波形</option>
            <option value="vocals">人声波形</option>
          </select>
          <button type="button" class="btn-tactile btn-toggle-studio ctrl-sm" :aria-pressed="useVocals"
            title="切换原曲与纯人声试听" @click="switchSource">{{ useVocals ? '听人声' : '听原曲' }}</button>
        </template>
      </div>

      <div class="flex items-center gap-2">
        <span
          class="lg-well ctrl-sm gap-1.5 rounded-full px-2.5 font-semibold text-[var(--pink)] tabular-nums"
          title="当前播放指针位置"
        >
          <span
            class="h-1.5 w-1.5 rounded-full transition-opacity duration-150"
            :class="store.isPlaying ? 'bg-[var(--pink)] shadow-[0_0_6px_rgba(217,95,141,0.85)] opacity-100' : 'bg-[var(--pink)] opacity-45'"
            aria-hidden="true"
          />
          {{ formatMsTs(store.playhead) }}
        </span>
        <label v-if="!store.wordMode" class="ctrl-sm gap-1.5 text-[var(--fg-secondary)]">
          <ZoomIn class="h-3.5 w-3.5" />
          <input
            v-model.number="pxPerSec"
            type="range"
            min="25"
            max="400"
            step="5"
            aria-label="时间轴缩放比例"
            class="studio-range w-20 cursor-pointer"
          />
        </label>
      </div>
    </div>

    <!-- 微调与批量操作 -->
    <div v-if="!store.wordMode" class="flex flex-wrap items-center justify-between gap-2 -mt-[var(--space-2)]">
      <div class="flex flex-wrap items-center gap-1.5 text-[length:var(--text-xs)]">
        <div class="lg-well ctrl-sm rounded-full px-1 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">开始</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(-0.05, 0)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0.05, 0)"
          >
            +50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile inline-flex items-center gap-1 rounded-full h-[22px] px-1.5 font-medium text-[var(--accent)] hover:bg-white/80 disabled:opacity-40 cursor-pointer"
            title="将开始时间对齐到当前指针 ([)"
            @click="store.snapActiveBoundary('start')"
          >
            对齐指针
            <kbd class="studio-kbd">[</kbd>
          </button>
        </div>

        <div class="lg-well ctrl-sm rounded-full px-1 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">结束</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0, -0.05)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0, 0.05)"
          >
            +50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile inline-flex items-center gap-1 rounded-full h-[22px] px-1.5 font-medium text-[var(--accent)] hover:bg-white/80 disabled:opacity-40 cursor-pointer"
            title="将结束时间对齐到当前指针 (])"
            @click="store.snapActiveBoundary('end')"
          >
            对齐指针
            <kbd class="studio-kbd">]</kbd>
          </button>
        </div>

        <div class="lg-well ctrl-sm rounded-full px-1 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">整句</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(-0.05, -0.05)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="btn-tactile rounded-full h-[22px] px-1.5 hover:bg-white/80 disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0.05, 0.05)"
          >
            +50ms
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          :disabled="store.selectedIndices.length < 2"
          class="btn-tactile ctrl-sm gap-1 rounded-full border border-[var(--mint-border)] bg-[var(--mint-soft)] backdrop-blur-sm px-2.5 font-semibold text-[var(--success)] hover:bg-[#dbf2e8] disabled:opacity-45 disabled:pointer-events-none cursor-pointer shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
          title="将多选或框选范围内的相邻句间空隙一键接上"
          @click="store.fillSelectedGaps()"
        >
          <Sparkles class="h-3.5 w-3.5" />
          填充选中空隙
          <span v-if="store.selectedAdjacentGapCount > 0" class="tabular-nums">
            ({{ store.selectedAdjacentGapCount }})
          </span>
        </button>

        <button
          type="button"
          :disabled="!store.segments.length"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-2.5 font-medium disabled:opacity-45 cursor-pointer"
          @click="emit('openGapFill')"
        >
          <Wand2 class="h-3.5 w-3.5 text-[var(--accent)]" />
          批量填补空隙…
        </button>

        <button
          type="button"
          :disabled="!store.segments.length"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-2.5 font-medium disabled:opacity-45 cursor-pointer"
          @click="emit('openShift')"
        >
          <ArrowLeftRight class="h-3.5 w-3.5 text-[var(--accent)]" />
          整体偏移…
        </button>
      </div>
    </div>

    <!-- 缺音频温和提示条 -->
    <div
      v-if="store.waveformError || !store.mediaExists"
      class="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-[var(--warning-border)] bg-[var(--warning-soft)] backdrop-blur-sm px-3.5 py-1.5 text-[length:var(--text-xs)] text-[var(--warning)]"
    >
      <div class="flex items-center gap-2 min-w-0">
        <ListMusic class="h-4 w-4 shrink-0" />
        <span class="truncate">
          {{ store.waveformError || '当前工程尚未关联音视频文件，仍可直接改时间与导出字幕。' }}
        </span>
      </div>
      <button
        type="button"
        class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-2.5 font-medium cursor-pointer shrink-0"
        @click="store.relinkMedia()"
      >
        <FolderSearch class="h-3.5 w-3.5 text-[var(--accent)]" />
        重新定位音视频…
      </button>
    </div>

    <WordTimeline v-if="store.wordMode" :wave-mode="waveMode" />
    <div v-show="!store.wordMode" class="rounded-2xl ring-1 ring-white/80 overflow-hidden bg-white/88 shadow-[inset_0_1px_2px_rgba(43,33,50,0.05)]">
      <canvas
        ref="canvasRef"
        class="block w-full select-none touch-none"
        :style="{ height: `${CANVAS_H}px`, cursor: hoverCursor }"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="cancelDrag"
        @lostpointercapture="cancelDrag"
        @wheel.prevent="onWheel"
      />
    </div>

    <div class="flex items-center justify-between gap-2 -mt-[var(--space-2-5)] -mb-[var(--space-3)] whitespace-nowrap text-[length:var(--text-2xs)] leading-tight text-[var(--fg-muted)]">
      <span v-if="store.wordMode">选择字词，拖动波形两侧手柄 · 方向键或按钮微调 10 ms · 连续字词共用边界 · Ctrl+Z 撤销</span>
      <span v-else>
        提示：拖动标尺跳转指针 · 拖动字幕边缘调整起止 · 拖动字幕块整体平移 · 空白处框选可多选句 · Ctrl+滚轮缩放
      </span>
      <span v-if="store.selectedIndices.length > 1" class="font-medium text-[var(--accent)] tabular-nums">
        已选中 {{ store.selectedIndices.length }} 句
      </span>
    </div>
  </section>
</template>

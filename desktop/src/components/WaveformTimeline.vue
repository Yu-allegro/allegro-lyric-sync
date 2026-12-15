<script setup lang="ts">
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
import type { Segment } from '../types/project'
import { cloneSegments, formatMsTs, nudgeSegment, updateSegmentTiming } from '../utils/timing'

const emit = defineEmits<{
  openGapFill: []
  openShift: []
}>()

const store = useProjectStore()

const canvasRef = ref<HTMLCanvasElement | null>(null)
const audioRef = ref<HTMLAudioElement | null>(null)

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

function ensureTimeVisible(t: number) {
  const visibleSec = currentCanvasWidth / pxPerSec.value
  if (t < viewStart.value + 0.3) {
    viewStart.value = clampViewStart(t - visibleSec * 0.25)
  } else if (t > viewStart.value + visibleSec - 0.5) {
    viewStart.value = clampViewStart(t - visibleSec * 0.35)
  }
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

function drawCanvas() {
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

  // Ruler strip
  ctx.fillStyle = '#F5EFFA'
  ctx.fillRect(0, 0, cssW, RULER_H)

  // Track strip
  ctx.fillStyle = '#FBF8FC'
  ctx.fillRect(0, TRACK_TOP - 2, cssW, TRACK_BOT - TRACK_TOP + 6)

  // Horizontal dividers
  ctx.strokeStyle = '#E5DCE9'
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

  // Grid lines & ruler ticks
  ctx.font = '11px "Cascadia Mono", Consolas, monospace'
  ctx.textBaseline = 'middle'
  for (let t = firstTick; t <= visibleEnd + step; t += step) {
    const x = timeToX(t)
    if (x < -1 || x > cssW + 1) continue
    ctx.strokeStyle = '#EFE8F3'
    ctx.beginPath()
    ctx.moveTo(Math.round(x) + 0.5, RULER_H)
    ctx.lineTo(Math.round(x) + 0.5, CANVAS_H)
    ctx.stroke()

    ctx.strokeStyle = '#BEB2C5'
    ctx.beginPath()
    ctx.moveTo(Math.round(x) + 0.5, RULER_H - 6)
    ctx.lineTo(Math.round(x) + 0.5, RULER_H)
    ctx.stroke()

    ctx.fillStyle = '#655B6F'
    ctx.fillText(formatRulerTick(t), x + 4, RULER_H / 2)
  }

  // Waveform lane
  const wf = store.waveform
  const waveMid = (WAVE_TOP + WAVE_BOT) / 2
  const waveHalf = (WAVE_BOT - WAVE_TOP) / 2 - 2
  ctx.strokeStyle = '#EDE6F2'
  ctx.beginPath()
  ctx.moveTo(0, waveMid)
  ctx.lineTo(cssW, waveMid)
  ctx.stroke()

  if (wf && wf.peaks.length > 0) {
    const ph = store.playhead
    const stepPx = Math.max(2, Math.min(4, pxPerSec.value * wf.binSec))
    for (let px = 0; px < cssW; px += stepPx) {
      const t0 = xToTime(px)
      const t1 = xToTime(px + stepPx)
      if (t1 < 0 || t0 > wf.duration) continue
      const b0 = Math.max(0, Math.floor(t0 / wf.binSec))
      const b1 = Math.min(wf.peaks.length - 1, Math.floor(t1 / wf.binSec))
      let peak = 0
      for (let b = b0; b <= b1; b++) {
        if (wf.peaks[b] > peak) peak = wf.peaks[b]
      }
      const h = Math.max(1.5, peak * waveHalf)
      ctx.fillStyle = t0 <= ph ? '#7653C6' : '#CBBBE8'
      ctx.fillRect(px, waveMid - h, Math.max(1.5, stepPx - 0.8), h * 2)
    }
  } else {
    ctx.fillStyle = '#716877'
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
    const isLow = store.isLowConfidence(i)

    // Gap hairline hint to next block when gap <= 0.5s
    if (i + 1 < segs.length) {
      const nextX0 = timeToX(segs[i + 1].start)
      const gapSec = segs[i + 1].start - seg.end
      if (gapSec > 0.002 && gapSec <= 0.5 && x1 >= 0 && nextX0 <= cssW && nextX0 - x1 >= 2) {
        ctx.fillStyle = 'rgba(217, 95, 141, 0.14)'
        ctx.fillRect(x1, TRACK_TOP + 10, nextX0 - x1, TRACK_BOT - TRACK_TOP - 20)
      }
    }

    let fill = '#FFFFFF'
    let stroke = '#CFC2D9'
    let textColor = '#2B2132'
    if (isLow) {
      fill = '#FFF6DE'
      stroke = '#DFB654'
      textColor = '#6E4B00'
    }
    if (isSelected) {
      fill = isLow ? '#FCECC2' : '#EEE8FA'
      stroke = '#7653C6'
      textColor = '#2B2132'
    }

    ctx.fillStyle = fill
    ctx.strokeStyle = stroke
    ctx.lineWidth = isActive ? 2 : 1
    ctx.beginPath()
    ctx.roundRect(left + 0.5, TRACK_TOP + 2.5, Math.max(3, w - 1), TRACK_BOT - TRACK_TOP - 5, 6)
    ctx.fill()
    ctx.stroke()

    if (w >= 26) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(left + 5, TRACK_TOP + 4, Math.max(0, w - 10), TRACK_BOT - TRACK_TOP - 8)
      ctx.clip()
      ctx.fillStyle = textColor
      ctx.font = isActive
        ? '600 12px "Microsoft YaHei UI", sans-serif'
        : '500 12px "Microsoft YaHei UI", sans-serif'
      ctx.textBaseline = 'middle'
      ctx.fillText(`${i + 1}. ${seg.text}`, left + 7, (TRACK_TOP + TRACK_BOT) / 2)
      ctx.restore()
    }
  }

  // Marquee selection box
  if (dragState.value.mode === 'marquee') {
    const mx0 = Math.min(dragState.value.marqueeX0, dragState.value.marqueeX1)
    const mx1 = Math.max(dragState.value.marqueeX0, dragState.value.marqueeX1)
    ctx.fillStyle = 'rgba(118, 83, 198, 0.14)'
    ctx.strokeStyle = '#7653C6'
    ctx.lineWidth = 1.25
    ctx.fillRect(mx0, TRACK_TOP, mx1 - mx0, TRACK_BOT - TRACK_TOP)
    ctx.strokeRect(mx0 + 0.5, TRACK_TOP + 0.5, Math.max(1, mx1 - mx0 - 1), TRACK_BOT - TRACK_TOP - 1)
  }

  // Playhead
  const phX = timeToX(store.playhead)
  if (phX >= -2 && phX <= cssW + 2) {
    ctx.strokeStyle = '#D95F8D'
    ctx.lineWidth = 1.8
    ctx.beginPath()
    ctx.moveTo(phX, 0)
    ctx.lineTo(phX, CANVAS_H)
    ctx.stroke()

    ctx.fillStyle = '#D95F8D'
    ctx.beginPath()
    ctx.moveTo(phX - 6, 0)
    ctx.lineTo(phX + 6, 0)
    ctx.lineTo(phX, 9)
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
    if (Math.abs(x - x0) <= EDGE_HIT_PX && x <= x1) {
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

function onPointerDown(e: PointerEvent) {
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
    store.playhead = t
    if (audioRef.value && store.isPlaying) {
      audioRef.value.currentTime = t
    }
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
    store.playhead = t
    if (audioRef.value && store.isPlaying) {
      audioRef.value.currentTime = t
    }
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
  const canvas = canvasRef.value
  if (canvas && canvas.hasPointerCapture(e.pointerId)) {
    canvas.releasePointerCapture(e.pointerId)
  }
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

function startPlaybackLoop() {
  stopRaf()
  const tick = () => {
    const audio = audioRef.value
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
      audio.pause()
      store.playhead = activeStopAt
      store.isPlaying = false
      store.playMode = 'idle'
      activeStopAt = null
      rafId = null
      drawCanvas()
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
    const audio = audioRef.value
    activeStopAt = req.stopTime
    audio.currentTime = Math.max(0, req.startTime)
    store.playhead = audio.currentTime
    ensureTimeVisible(store.playhead)
    try {
      await audio.play()
      store.isPlaying = true
      store.playMode = req.mode
      startPlaybackLoop()
    } catch (err) {
      store.setStatus(
        `音频试听启动失败：${err instanceof Error ? err.message : String(err)}`,
        'warning',
      )
    }
  },
)

watch(
  () => store.stopRequestId,
  () => {
    activeStopAt = null
    stopRaf()
    if (audioRef.value && !audioRef.value.paused) {
      audioRef.value.pause()
    }
    drawCanvas()
  },
)

watch(
  () => store.activeIndex,
  (idx) => {
    if (idx !== null && store.segments[idx] && !store.isPlaying) {
      ensureTimeVisible(store.segments[idx].start)
    }
    drawCanvas()
  },
)

watch(
  () => [store.segments, store.selectedIndices, store.waveform, store.playhead, pxPerSec.value, viewStart.value],
  () => drawCanvas(),
  { deep: false },
)

onMounted(() => {
  drawCanvas()
  if (canvasRef.value && typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => drawCanvas())
    resizeObserver.observe(canvasRef.value)
  }
})

onBeforeUnmount(() => {
  stopRaf()
  resizeObserver?.disconnect()
})
</script>

<template>
  <section
    class="rounded-xl border border-[var(--border)] bg-[var(--surface)] p-3 flex flex-col gap-2.5 shadow-2xs"
    aria-label="波形与字幕时间轴"
  >
    <audio
      ref="audioRef"
      :src="store.audioSrc || undefined"
      preload="auto"
      @ended="store.stopAudio()"
    />

    <!-- 顶部控制条 -->
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          :disabled="!store.audioSrc"
          class="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent-soft)] border border-[#d7c9f5] px-2.5 py-1 text-[12.5px] font-semibold text-[var(--accent-active)] hover:bg-[var(--accent-soft-hover)] disabled:opacity-45 disabled:pointer-events-none transition-colors cursor-pointer"
          title="播放当前选中句 (Space)"
          @click="store.playActiveLine()"
        >
          <Play class="h-3.5 w-3.5" />
          播放本句
        </button>

        <button
          type="button"
          :disabled="!store.audioSrc"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12.5px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-45 disabled:pointer-events-none transition-colors cursor-pointer"
          title="从播放指针位置连续试听"
          @click="store.playContinuousFromPlayhead()"
        >
          <StepForward class="h-3.5 w-3.5 text-[var(--accent)]" />
          从指针连播
        </button>

        <button
          type="button"
          :disabled="!store.isPlaying"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12.5px] font-medium text-[var(--danger)] hover:bg-[var(--danger-soft)] disabled:opacity-40 disabled:pointer-events-none transition-colors cursor-pointer"
          @click="store.stopAudio()"
        >
          <Square class="h-3 w-3 fill-current" />
          停止
        </button>

        <span
          class="ml-1 rounded-md bg-[var(--surface-alt)] border border-[var(--border)] px-2 py-0.5 text-[12.5px] font-semibold text-[var(--pink)] tabular-nums"
          title="当前播放指针位置"
        >
          {{ formatMsTs(store.playhead) }}
        </span>
      </div>

      <!-- 微调与对齐组 -->
      <div class="flex flex-wrap items-center gap-1.5 text-[12px]">
        <div class="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--surface-alt)] p-0.5 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">开始</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(-0.05, 0)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0.05, 0)"
          >
            +50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 font-medium text-[var(--accent)] hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer"
            title="将开始时间对齐到当前指针 ([)"
            @click="store.snapActiveBoundary('start')"
          >
            对齐指针 [
          </button>
        </div>

        <div class="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--surface-alt)] p-0.5 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">结束</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0, -0.05)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0, 0.05)"
          >
            +50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 font-medium text-[var(--accent)] hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer"
            title="将结束时间对齐到当前指针 (])"
            @click="store.snapActiveBoundary('end')"
          >
            对齐指针 ]
          </button>
        </div>

        <div class="inline-flex items-center rounded-lg border border-[var(--border)] bg-[var(--surface-alt)] p-0.5 gap-0.5">
          <span class="px-1.5 text-[var(--fg-secondary)] font-medium">整句</span>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(-0.05, -0.05)"
          >
            -50ms
          </button>
          <button
            type="button"
            :disabled="store.activeIndex === null"
            class="rounded px-1.5 py-0.5 hover:bg-[var(--surface)] disabled:opacity-40 cursor-pointer tabular-nums"
            @click="store.nudgeActiveLine(0.05, 0.05)"
          >
            +50ms
          </button>
        </div>
      </div>

      <!-- 空隙填充 / 偏移 / 缩放 -->
      <div class="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          :disabled="store.selectedIndices.length < 2"
          class="inline-flex items-center gap-1 rounded-lg border border-[#bfe6d7] bg-[var(--mint-soft)] px-2.5 py-1 text-[12px] font-semibold text-[var(--success)] hover:bg-[#dbf2e8] disabled:opacity-45 disabled:pointer-events-none transition-colors cursor-pointer"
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
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-45 cursor-pointer"
          @click="emit('openGapFill')"
        >
          <Wand2 class="h-3.5 w-3.5 text-[var(--accent)]" />
          批量填补空隙…
        </button>

        <button
          type="button"
          :disabled="!store.segments.length"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-45 cursor-pointer"
          @click="emit('openShift')"
        >
          <ArrowLeftRight class="h-3.5 w-3.5 text-[var(--accent)]" />
          整体偏移…
        </button>

        <label class="inline-flex items-center gap-1.5 text-[12px] text-[var(--fg-secondary)] ml-1">
          <ZoomIn class="h-3.5 w-3.5" />
          <input
            v-model.number="pxPerSec"
            type="range"
            min="25"
            max="400"
            step="5"
            aria-label="时间轴缩放比例"
            class="w-20 accent-[var(--accent)] cursor-pointer"
          />
        </label>
      </div>
    </div>

    <!-- 缺音频温和提示条 -->
    <div
      v-if="store.waveformError || !store.mediaExists"
      class="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#ebd7a4] bg-[var(--warning-soft)] px-3 py-1.5 text-[12.5px] text-[var(--warning)]"
    >
      <div class="flex items-center gap-2 min-w-0">
        <ListMusic class="h-4 w-4 shrink-0" />
        <span class="truncate">
          {{ store.waveformError || '当前工程尚未关联音视频文件，仍可直接改时间与导出字幕。' }}
        </span>
      </div>
      <button
        type="button"
        class="inline-flex items-center gap-1 rounded-md border border-[#d6bc7c] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] cursor-pointer shrink-0"
        @click="store.relinkMedia()"
      >
        <FolderSearch class="h-3.5 w-3.5 text-[var(--accent)]" />
        重新定位音视频…
      </button>
    </div>

    <!-- 波形 + 字幕画布 -->
    <div class="rounded-lg border border-[var(--border)] overflow-hidden bg-[var(--surface)]">
      <canvas
        ref="canvasRef"
        class="block w-full select-none touch-none"
        :style="{ height: `${CANVAS_H}px`, cursor: hoverCursor }"
        @pointerdown="onPointerDown"
        @pointermove="onPointerMove"
        @pointerup="onPointerUp"
        @pointercancel="onPointerUp"
        @wheel.prevent="onWheel"
      />
    </div>

    <div class="flex flex-wrap items-center justify-between gap-2 text-[11.5px] text-[var(--fg-muted)]">
      <span>
        提示：拖动标尺跳转指针 · 拖动字幕边缘调整起止 · 拖动字幕块整体平移 · 空白处框选可多选句 · Ctrl+滚轮缩放
      </span>
      <span v-if="store.selectedIndices.length > 1" class="font-medium text-[var(--accent)] tabular-nums">
        已选中 {{ store.selectedIndices.length }} 句
      </span>
    </div>
  </section>
</template>

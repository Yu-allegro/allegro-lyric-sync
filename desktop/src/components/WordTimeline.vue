<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronLeft, ChevronRight, Play } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { editableWords, moveWordEdge, type Edge } from '../utils/wordTiming'
import type { Segment, WaveformPayload } from '../types/project'

const props = defineProps<{ waveMode: 'mix' | 'vocals' | 'both' }>()
const store = useProjectStore()
const rail = ref<HTMLElement>()
const line = computed(() => store.segments[store.activeIndex ?? 0])
const ids = computed(() => line.value ? editableWords(line.value) : [])
const slot = ref(0)
const edge = ref<Edge>('end')
const index = computed(() => ids.value[slot.value])
const preview = ref<Segment | null>(null)
const display = computed(() => preview.value ?? line.value)
const current = computed(() => display.value?.words?.[index.value])
const drag = ref<{ id: number; x: number; time: number; scale: number } | null>(null)
const duration = computed(() => line.value.end - line.value.start)
const percent = (time: number) => ((time - line.value.start) / duration.value * 100) + '%'
const label = (i: number) => line.value.words?.[i]?.word || line.value.words?.[i]?.text || '·'
const edges: Edge[] = ['start', 'end']

function cancel() {
  drag.value = null
  preview.value = null
}
watch(line, cancel, { flush: 'sync' })
watch(ids, words => {
  if (slot.value >= words.length) slot.value = 0
})
watch(() => store.activeIndex, () => {
  slot.value = 0
  if (store.playMode === 'line') store.stopAudio()
})

watch([() => store.activeIndex, () => store.focusedWordIndex], ([, focus]) => {
  if (focus === null) return
  const pos = ids.value.indexOf(focus)
  if (pos >= 0) {
    cancel()
    slot.value = pos
  }
}, { immediate: true })

function wordFinding(id: number) {
  const findings = store.findingsForWord(store.activeIndex ?? 0, id)
  return findings.find(f => f.severity === 'error') ?? findings[0]
}
function wordSeverity(id: number) {
  const finding = wordFinding(id)
  return finding && (finding.severity === 'error' ? 'token-error' : 'token-warning')
}
function wordTitle(id: number) {
  const finding = wordFinding(id)
  return finding ? `${label(id)} · ${finding.title}，${finding.detail}` : label(id)
}
const issue = computed(() => wordFinding(index.value))

function choose(position: number) {
  cancel()
  slot.value = position
  store.focusedWordIndex = index.value
  if (store.playMode === 'line') store.stopAudio()
}

function commit(next: Segment) {
  if (next === line.value) return
  const rows = store.segments.slice()
  const row = store.activeIndex ?? 0
  rows[row] = next
  store.stopAudio()
  store.commitTiming('第' + (row + 1) + '句「' + label(index.value) + '」调时', rows)
}

function nudge(side: Edge, ms: number) {
  if (!current.value || drag.value) return
  edge.value = side
  commit(moveWordEdge(line.value, index.value, side, current.value[side] + ms / 1000))
}

function begin(event: PointerEvent, side: Edge) {
  if (event.button !== 0 || !rail.value || !current.value || drag.value) return
  const handle = event.currentTarget as HTMLElement
  handle.setPointerCapture(event.pointerId)
  store.stopAudio()
  edge.value = side
  drag.value = { id: event.pointerId, x: event.clientX, time: current.value[side],
    scale: duration.value / rail.value.clientWidth }
}
function move(event: PointerEvent) {
  const d = drag.value
  if (!d || d.id !== event.pointerId) return
  preview.value = event.clientX === d.x ? null :
    moveWordEdge(line.value, index.value, edge.value, d.time + (event.clientX - d.x) * d.scale)
}
function finish(event: PointerEvent) {
  if (event.pointerId !== drag.value?.id) return
  move(event)
  const next = preview.value
  cancel()
  if (next) commit(next)
}

function peaks(wave?: WaveformPayload | null) {
  if (!wave || !ids.value.length) return ''
  const count = Math.min(750, Math.ceil(duration.value / wave.binSec))
  const step = duration.value / count
  const bars = []
  for (let i = 0; i < count; i++) {
    const t = line.value.start + step * i
    const end = Math.min(wave.peaks.length, Math.ceil((t + step) / wave.binSec))
    let value = 0
    for (let j = Math.floor(t / wave.binSec); j < end; j++) value = Math.max(value, wave.peaks[j])
    const height = Math.max(0.5, value * 31)
    bars.push('M' + ((i + 0.5) * 1000 / count) + ' ' + (32 - height) + 'v' + height * 2)
  }
  return bars.join('')
}
const mix = computed(() => peaks(store.waveform))
const vocals = computed(() => peaks(store.waveform?.vocals))
</script>

<template>
  <section class="words" aria-label="逐字校轴">
    <template v-if="current">
      <div class="tools">
        <button class="btn-tactile btn-secondary-studio ctrl-sm" :disabled="!slot" aria-label="上一个字词" @click="choose(slot - 1)"><ChevronLeft /></button>
        <strong>{{ slot + 1 }}/{{ ids.length }}　{{ label(index) }}</strong>
        <button class="btn-tactile btn-secondary-studio ctrl-sm" :disabled="slot + 1 >= ids.length" aria-label="下一个字词" @click="choose(slot + 1)"><ChevronRight /></button>
        <button class="btn-tactile btn-secondary-studio ctrl-sm" :disabled="!store.audioSrc" @click="store.playActiveLine(current)"><Play /> 听选字</button>
        <span v-for="side in edges" :key="side" class="lg-well nudge">
          {{ side === 'start' ? '起' : '止' }} {{ current[side].toFixed(3) }} s
          <button class="btn-tactile btn-secondary-studio ctrl-sm" :aria-label="side === 'start' ? '起点提前 10 毫秒' : '终点提前 10 毫秒'" @click="nudge(side,-10)">−10</button>
          <button class="btn-tactile btn-secondary-studio ctrl-sm" :aria-label="side === 'start' ? '起点推后 10 毫秒' : '终点推后 10 毫秒'" @click="nudge(side,10)">+10</button>
        </span>
        <span v-if="issue" class="ctrl-sm min-w-0 rounded-full border px-2" :title="wordTitle(index)"
          :class="issue.severity === 'error' ? 'token-error' : 'token-warning'">
          <span class="truncate">{{ issue.title }}</span>
        </span>
      </div>
      <div class="rail-frame">
        <div ref="rail" class="rail">
          <svg viewBox="0 0 1000 64" preserveAspectRatio="none" aria-hidden="true">
            <path v-if="props.waveMode !== 'vocals'" :d="mix" stroke="#eaa2b8" />
            <path v-if="props.waveMode !== 'mix'" :d="vocals" stroke="#369b9a" />
          </svg>
          <div class="selection" :style="{ left: percent(current.start), right: 'calc(100% - ' + percent(current.end) + ')' }" />
          <button v-for="(id, pos) in ids" :key="id" class="token" :aria-pressed="slot === pos"
            :class="wordSeverity(id)" :title="wordTitle(id)" :aria-label="(pos+1) + ' ' + wordTitle(id)"
            :style="{ left: percent(display.words![id].start), width: percent(line.start + display.words![id].end - display.words![id].start) }"
            @click="choose(pos)">{{ label(id) }}</button>
          <div v-if="store.isPlaying && store.playhead >= line.start && store.playhead <= line.end"
            class="needle" :style="{ left: percent(store.playhead) }" />
        </div>
        <button v-for="side in edges" :key="side" class="handle" :class="side"
          :style="{ left: percent(current[side]) }" :aria-label="side === 'start' ? '拖动起点' : '拖动终点'"
          @pointerdown="begin($event,side)" @pointermove="move" @pointerup="finish"
          @lostpointercapture="cancel" @pointercancel="cancel" @keydown.esc.stop="cancel"
          @keydown.left.prevent="nudge(side,-10)" @keydown.right.prevent="nudge(side,10)" />
      </div>
    </template>
    <p v-else class="text-center py-12">本句没有可编辑的逐字时间，请使用句级校轴。</p>
  </section>
</template>

<style scoped>
.words {
  border-radius: var(--radius-lg);
  padding: var(--space-3) var(--pad-card-dense);
  border: 1px solid var(--border-subtle);
  background: rgba(255, 255, 255, 0.88);
  font-size: var(--text-xs);
}
.tools {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  font-variant-numeric: tabular-nums;
}
.tools > button, .nudge { flex: none; }
.tools strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tools button {
  gap: var(--space-2);
  padding-inline: var(--space-3);
  border-radius: var(--radius-pill);
  color: var(--accent-active);
}
.tools > button[aria-label] {
  min-width: var(--control-h-sm);
  padding: 0;
}
.nudge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding-inline: var(--space-3) var(--space-1);
  border-radius: var(--radius-pill);
  white-space: nowrap;
}
.tools svg { width:14px; height:14px; }
button { cursor:pointer; }
button:disabled { opacity:.45; cursor:default; }
/* Keep boundary handles outside the clipped waveform. */
.rail-frame {
  position: relative;
  margin-inline: var(--space-2);
}
.rail {
  position: relative;
  height: 98px;
  margin-top: var(--space-3);
  margin-inline: -1px;
  border-radius: var(--radius-md);
  border: 1px solid var(--border-subtle);
  overflow: hidden;
  background: #fff7fa;
  user-select: none;
}
.rail svg { width:100%; height:64px; stroke-width:1.2; }
.token { position:absolute; top:64px; height:32px; border-inline:1px solid white; background:#fae5ed; white-space:nowrap; overflow:hidden; }
.token-error, .token-warning {
  border: 1px solid currentColor;
  color: var(--warning);
  background: var(--warning-soft);
}
.token-error { color: var(--danger); background: var(--danger-soft); }
.token.token-error::after, .token.token-warning::after {
  content: '';
  position: absolute;
  top: var(--space-1);
  right: var(--space-1);
  width: var(--space-2);
  height: var(--space-2);
  border-radius: 50%;
  background: currentColor;
}
.token[aria-pressed=true] { background:var(--accent-active); color:white; font-weight:700; }
.token-error[aria-pressed=true] { background: var(--danger); }
.token-warning[aria-pressed=true] { background: var(--warning); }
.selection { position:absolute; top:0; height:64px; background:#e6538924; }
.handle { position:absolute; width:16px; height:64px; top:0; cursor:ew-resize; touch-action:none; color:var(--accent-active); }
.start { transform:translateX(-100%); border-right:2px solid; }
.end { border-left:2px solid; }
.handle::before { content:''; display:block; height:26px; width:10px; background:currentColor; border-radius:4px; }
.start::before { margin-left:auto; }
.needle { pointer-events:none; position:absolute; top:0; width:2px; height:100%; background:#107b78; }
</style>

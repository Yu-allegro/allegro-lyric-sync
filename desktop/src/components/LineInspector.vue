<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertCircle, AlertTriangle, Check, CheckCircle2, Clock3, Loader2, Sparkles, X } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { formatMsTs, parseTs } from '../utils/timing'

const store = useProjectStore()

const activeIdx = computed(() => store.activeIndex)
const activeSeg = computed(() =>
  activeIdx.value !== null ? store.segments[activeIdx.value] ?? null : null,
)

const findings = computed(() => activeIdx.value === null ? [] : store.findingsForLine(activeIdx.value))
const reviewed = computed(() => activeIdx.value !== null && store.isLineReviewed(activeIdx.value))
const severe = computed(() => activeIdx.value !== null && store.lineMaxSeverity(activeIdx.value) === 'error')
const open = ref(false)
const anchor = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const previewAnchor = ref<HTMLElement>()
const previewTrigger = ref<HTMLButtonElement>()
const previewOpen = ref(false)
const pending = computed(() => store.lineRealignPending?.lineIndex === activeIdx.value)
const activeCandidate = computed(() =>
  store.lineRealignCandidate?.lineIndex === activeIdx.value ? store.lineRealignCandidate : null,
)
const canRealign = computed(() => store.mediaExists && store.alignStatus === 'idle')

watch([activeCandidate, () => store.lineRealignError], ([candidate, error]) => {
  previewOpen.value = !!(candidate || error)
  if (previewOpen.value) open.value = false
}, { immediate: true })

function requestRealign() {
  open.value = false
  store.requestLineRealign()
}

function toggleRealign() {
  open.value = false
  if (pending.value) store.cancelLineRealign()
  else if (activeCandidate.value) previewOpen.value = !previewOpen.value
  else requestRealign()
}

function deltaMs(next: number, old: number) {
  const ms = Math.round((next - old) * 1000)
  return `${ms > 0 ? '+' : ''}${ms}ms`
}

watch([activeIdx, () => findings.value.length > 0], () => { open.value = false })
watch([open, previewOpen], ([diagnosis, preview], _, onCleanup) => {
  if (!diagnosis && !preview) return
  function outside(event: PointerEvent) {
    if (!anchor.value?.contains(event.target as Node)) open.value = false
    if (!previewAnchor.value?.contains(event.target as Node)) previewOpen.value = false
  }
  function escape(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      open.value = false
      previewOpen.value = false
      if (preview) previewTrigger.value?.focus()
      else trigger.value?.focus()
    }
  }
  document.addEventListener('pointerdown', outside, true)
  document.addEventListener('keydown', escape)
  onCleanup(() => {
    document.removeEventListener('pointerdown', outside, true)
    document.removeEventListener('keydown', escape)
  })
}, { immediate: true })

function locateWord(index: number) {
  const word = activeSeg.value?.words?.[index]
  if (!word) return
  store.stopAudio()
  store.wordMode = true
  store.focusedWordIndex = index
  store.playhead = word.start
  open.value = false
  if (store.audioSrc && word.end > word.start) store.playActiveLine(word)
}

const startDraft = ref('')
const endDraft = ref('')
const timeError = ref('')

watch(
  () => [activeIdx.value, activeSeg.value?.start, activeSeg.value?.end],
  () => {
    timeError.value = ''
    if (!activeSeg.value) {
      startDraft.value = ''
      endDraft.value = ''
      return
    }
    startDraft.value = formatMsTs(activeSeg.value.start)
    endDraft.value = formatMsTs(activeSeg.value.end)
  },
  { immediate: true },
)

function applyTimingInputs() {
  if (activeIdx.value === null || !activeSeg.value) return
  try {
    const nextStart = parseTs(startDraft.value)
    const nextEnd = parseTs(endDraft.value)
    store.updateLineTimingStrict(activeIdx.value, nextStart, nextEnd)
    timeError.value = ''
  } catch (err) {
    timeError.value = err instanceof Error ? err.message : String(err)
  }
}

const romajiValue = computed(() => {
  if (activeIdx.value === null || !store.project) return ''
  return store.project.texts.romaji?.[activeIdx.value] ?? ''
})

const autoRomajiHint = computed(() => {
  if (activeIdx.value === null) return ''
  const auto = activeSeg.value?.pron?.romaji
  return typeof auto === 'string' && auto ? `自动读音：${auto}` : '留空则沿用自动推导的罗马音'
})

const zhValue = computed(() =>
  activeIdx.value !== null ? store.effectiveZh(activeIdx.value) : '',
)
const enValue = computed(() =>
  activeIdx.value !== null ? store.effectiveEn(activeIdx.value) : '',
)

const durationLabel = computed(() => {
  if (!activeSeg.value) return '0.000 秒'
  return `${Math.max(0, activeSeg.value.end - activeSeg.value.start).toFixed(3)} 秒`
})
</script>

<template>
  <aside
    v-if="activeIdx !== null && activeSeg"
    class="studio-card studio-card-dense px-[var(--pad-card-dense)] py-[var(--space-3-5)] flex flex-col gap-[var(--space-3)]"
    aria-label="当前行详情编辑"
  >
    <div class="flex items-center justify-between gap-2">
      <div class="flex items-center gap-2 min-w-0">
        <span
          class="ctrl-sm shrink-0 rounded-full bg-[var(--accent-soft)] border border-white/85 px-2.5 font-semibold text-[var(--accent-active)] tabular-nums shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
        >
          第 {{ activeIdx + 1 }} 行
        </span>
        <span class="h-[var(--control-h-sm)] leading-[var(--control-h-sm)] font-semibold text-[length:var(--text-md)] text-[var(--fg)] truncate">
          {{ activeSeg.text }}
        </span>
        <div v-if="findings.length" ref="anchor" class="relative shrink-0">
          <button ref="trigger" type="button" class="ctrl-sm cursor-pointer gap-1 rounded-full border px-2.5 font-medium"
            :class="reviewed ? 'bg-[var(--mint-soft)] border-[var(--mint-border)] text-[var(--fg)]'
              : severe ? 'bg-[var(--danger-soft)] border-current text-[var(--danger)]'
              : 'bg-[var(--warning-soft)] border-[var(--warning-border)] text-[var(--warning)]'"
            :aria-expanded="open" title="查看本行诊断与复核选项" @click="previewOpen = false; open = !open">
            <component :is="reviewed ? CheckCircle2 : severe ? AlertCircle : AlertTriangle" class="size-3.5" />
            {{ reviewed ? '已复核' : severe ? `发现 ${findings.length} 处异常` : `${findings.length} 处建议复核` }}
          </button>
          <div v-if="open" role="region" aria-label="本行诊断"
            class="absolute left-0 bottom-[calc(100%+8px)] z-30 w-80 max-w-[min(22rem,calc(100vw-2rem))] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[#fffafb] p-3 shadow-[var(--shadow-card)] text-[length:var(--text-xs)] text-[var(--fg)]">
            <div class="flex items-center justify-between">
              <strong>第 {{ activeIdx + 1 }} 行 · {{ findings.length }} 处异常</strong>
              <button type="button" class="btn-secondary-studio ctrl-sm w-7 rounded-full" aria-label="关闭诊断"
                @click="open = false; trigger?.focus()"><X class="size-4" /></button>
            </div>
            <p class="my-1 text-[length:var(--text-2xs)] text-[var(--fg-muted)]">{{ store.diagnosticsReport?.acousticNote }}</p>
            <ul class="max-h-44 overflow-auto divide-y divide-[var(--border)]">
              <li v-for="finding in findings" :key="finding.id" class="py-1.5">
                <div class="flex items-center gap-1.5">
                  <span :class="finding.severity === 'error' ? 'text-[var(--danger)]' : 'text-[var(--warning)]'">
                    {{ finding.severity === 'error' ? '严重' : '建议复核' }}
                  </span>
                  <strong>{{ finding.title }}</strong>
                  <button v-if="finding.wordIndex !== undefined" type="button"
                    class="btn-secondary-studio ctrl-sm ml-auto rounded-full px-2"
                    :title="store.audioSrc ? '定位到字并试听' : '定位到字'"
                    @click="locateWord(finding.wordIndex)">定位到字</button>
                </div>
                <p class="text-[var(--fg-secondary)]">{{ finding.detail }}</p>
              </li>
            </ul>
            <div class="mt-2 flex flex-wrap items-center justify-between gap-1">
              <button type="button" class="btn-toggle-studio ctrl-sm" :aria-pressed="reviewed"
                @click="store.toggleLineReviewed(activeIdx)">{{ reviewed ? '取消已复核标记' : '本次会话标记已复核' }}</button>
              <button v-if="store.audioSrc" type="button" class="btn-secondary-studio ctrl-sm rounded-full px-2"
                @click="store.playActiveLine()">试听此句</button>
              <button type="button" class="btn-secondary-studio ctrl-sm rounded-full px-2"
                :disabled="!canRealign || !!store.lineRealignPending" @click="requestRealign">重算本行</button>
            </div>
          </div>
        </div>
      </div>

      <div class="flex shrink-0 items-center gap-2">
        <div ref="previewAnchor" class="relative flex shrink-0">
          <button ref="previewTrigger" type="button"
            class="btn-tactile ctrl-sm shrink-0 gap-1 rounded-full px-2.5 font-medium"
            :class="activeCandidate ? 'btn-primary-studio' : 'btn-secondary-studio'"
            :disabled="!pending && !activeCandidate && !canRealign"
            :title="pending ? '点击取消本次单句重算' : activeCandidate ? '查看候选' : '使用本地模型重算本行时间轴（先预览试听，不直接覆盖）'"
            :aria-expanded="previewOpen" @click="toggleRealign">
            <Loader2 v-if="pending" class="size-3.5 animate-spin motion-reduce:animate-none" />
            <Sparkles v-else class="size-3.5" />
            {{ pending ? '重算中…' : activeCandidate ? '查看候选' : '重算本行' }}
          </button>
          <div v-if="previewOpen && (activeCandidate || store.lineRealignError)" role="region" aria-label="单句重算"
            class="absolute right-0 bottom-[calc(100%+8px)] z-30 w-80 max-w-[min(22rem,calc(100vw-2rem))] rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[#fffafb] p-3 shadow-[var(--shadow-card)] text-[length:var(--text-xs)] text-[var(--fg)]">
            <div class="flex items-center gap-2">
              <strong class="mr-auto">第 {{ activeIdx + 1 }} 行 · {{ activeCandidate ? '重算候选预览' : '单句重算失败' }}</strong>
              <span v-if="activeCandidate?.audioSource" class="rounded-full bg-[var(--accent-soft)] px-2 py-1 text-[var(--accent-active)]">
                {{ activeCandidate.audioSource === 'vocals' ? '分离人声' : '原曲混音' }}
              </span>
              <button type="button" class="btn-secondary-studio ctrl-sm w-7 rounded-full" aria-label="关闭单句重算"
                @click="store.cancelLineRealign()"><X class="size-4" /></button>
            </div>
            <template v-if="activeCandidate">
              <div class="my-2 grid grid-cols-[auto_1fr_auto] items-center gap-1 font-mono tabular-nums">
                <span>原起止</span>
                <span>{{ formatMsTs(activeCandidate.oldStart) }} → {{ formatMsTs(activeCandidate.oldEnd) }}</span>
                <span>{{ (activeCandidate.oldEnd - activeCandidate.oldStart).toFixed(3) }} 秒</span>
                <span>新候选</span>
                <span>{{ formatMsTs(activeCandidate.newStart) }} → {{ formatMsTs(activeCandidate.newEnd) }}</span>
                <span>{{ (activeCandidate.newEnd - activeCandidate.newStart).toFixed(3) }} 秒</span>
                <span class="col-span-3 text-[var(--accent-active)]">
                  起止变化 {{ deltaMs(activeCandidate.newStart, activeCandidate.oldStart) }} / {{ deltaMs(activeCandidate.newEnd, activeCandidate.oldEnd) }}
                </span>
              </div>
              <p class="text-[var(--fg-secondary)]">
                共 {{ activeCandidate.wordCount }} 个字词{{ activeCandidate.pronPreserved ? ' · 已保留原有读音时间轨' : '' }}
              </p>
              <div class="mt-3 flex items-center justify-end gap-2">
                <button v-if="store.audioSrc" type="button" class="btn-secondary-studio ctrl-sm mr-auto rounded-full px-2"
                  @click="store.auditionLineRealignCandidate()">试听候选</button>
                <button type="button" class="btn-secondary-studio ctrl-sm rounded-full px-2"
                  @click="store.cancelLineRealign()">放弃</button>
                <button type="button" class="btn-primary-studio ctrl-sm rounded-full px-3"
                  @click="store.applyLineRealignCandidate()">应用候选</button>
              </div>
            </template>
            <p v-else role="alert" class="mt-2 max-h-44 overflow-auto break-words">{{ store.lineRealignError }}</p>
          </div>
        </div>
        <div class="flex items-center gap-1.5 text-[length:var(--text-xs)] text-[var(--fg-secondary)]">
          <Clock3 class="h-3.5 w-3.5 text-[var(--fg-muted)]" />
          <span>起止</span>
        </div>
        <input
          v-model="startDraft"
          type="text"
          aria-label="当前行开始时间"
          class="studio-input ctrl-sm w-[98px] rounded-[var(--radius-md)] px-2.5 tabular-nums"
          @keydown.enter.prevent="applyTimingInputs"
        />
        <span class="text-[var(--fg-muted)]">→</span>
        <input
          v-model="endDraft"
          type="text"
          aria-label="当前行结束时间"
          class="studio-input ctrl-sm w-[98px] rounded-[var(--radius-md)] px-2.5 tabular-nums"
          @keydown.enter.prevent="applyTimingInputs"
        />
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-sm shrink-0 gap-1 rounded-full px-3 font-medium cursor-pointer"
          @click="applyTimingInputs"
        >
          <Check class="h-3.5 w-3.5 text-[var(--accent)]" />
          应用时间
        </button>
        <span class="lg-well ctrl-sm rounded-full px-2.5 text-[var(--fg-secondary)] tabular-nums">
          时长 {{ durationLabel }}
        </span>
      </div>
    </div>

    <p v-if="timeError" class="text-[length:var(--text-xs)] text-[var(--danger)] font-medium">
      {{ timeError }}
    </p>

    <div class="grid grid-cols-1 md:grid-cols-3 gap-[var(--space-4)]">
      <label class="block">
        <span class="block text-[length:var(--text-xs)] font-medium text-[var(--fg-secondary)] mb-[var(--space-2)]">
          罗马音（手工填写将覆盖自动读音）
        </span>
        <input
          type="text"
          :value="romajiValue"
          :placeholder="autoRomajiHint"
          class="studio-input block w-full h-[var(--control-h-md)] rounded-[var(--radius-md)] px-3 text-[length:var(--text-sm)]"
          @input="store.updateRowText(activeIdx, 'romaji', ($event.target as HTMLInputElement).value)"
        />
      </label>

      <label class="block">
        <span class="block text-[length:var(--text-xs)] font-medium text-[var(--fg-secondary)] mb-[var(--space-2)]">
          中文字幕
        </span>
        <input
          type="text"
          :value="zhValue"
          placeholder="输入或导入中文译文…"
          class="studio-input block w-full h-[var(--control-h-md)] rounded-[var(--radius-md)] px-3 text-[length:var(--text-sm)]"
          @input="store.updateRowText(activeIdx, 'zh', ($event.target as HTMLInputElement).value)"
        />
      </label>

      <label class="block">
        <span class="block text-[length:var(--text-xs)] font-medium text-[var(--fg-secondary)] mb-[var(--space-2)]">
          英文字幕
        </span>
        <input
          type="text"
          :value="enValue"
          placeholder="输入或导入英文译文…"
          class="studio-input block w-full h-[var(--control-h-md)] rounded-[var(--radius-md)] px-3 text-[length:var(--text-sm)]"
          @input="store.updateRowText(activeIdx, 'en', ($event.target as HTMLInputElement).value)"
        />
      </label>
    </div>
  </aside>
</template>

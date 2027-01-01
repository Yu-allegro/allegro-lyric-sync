<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { AlertCircle, AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, FileText, Search, X } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { formatMsTs } from '../utils/timing'

const store = useProjectStore()

const tableContainerRef = ref<HTMLDivElement | null>(null)

const activeTracks = computed(() => {
  const spec = store.project?.tracks || '日罗中英'
  return {
    romaji: spec.includes('罗') || spec.toLowerCase().includes('ro'),
    zh: spec.includes('中') || spec.toLowerCase().includes('zh') || spec.toLowerCase().includes('cn'),
    en: spec.includes('英') || spec.toLowerCase().includes('en'),
  }
})

const selectedSet = computed(() => new Set(store.selectedIndices))

const issueHint = computed(() => {
  const report = store.diagnosticsReport
  if (!report) return undefined
  return `共 ${report.summary.totalFindings} 处异常，其中严重 ${report.summary.errorCount} 处。${report.acousticNote}`
})

watch(() => store.flaggedLineIndices.length, count => {
  if (!count && store.diagnosticsFilter === 'issues') store.diagnosticsFilter = 'all'
})

function jump(direction: 'prev' | 'next') {
  store.stopAudio()
  store.jumpToIssue(direction)
  const idx = store.activeIndex
  if (idx === null) return
  if (!store.filteredIndices.includes(idx)) store.searchQuery = ''
  const word = store.findingsForLine(idx).find(f => f.wordIndex !== undefined)?.wordIndex
  const wordStart = word !== undefined ? store.segments[idx]?.words?.[word]?.start : undefined
  if (word !== undefined && store.focusedWordIndex === null) {
    store.focusedWordIndex = word
    if (typeof wordStart === 'number' && Number.isFinite(wordStart)) store.playhead = wordStart
  }
}

function rowTint(idx: number) {
  if (store.activeIndex === idx) return 'bg-[var(--accent-soft)]'
  if (selectedSet.value.has(idx)) return 'bg-[var(--accent-soft)]/70'
  if (!store.isLineReviewed(idx)) {
    const severity = store.lineMaxSeverity(idx)
    if (severity === 'error') return 'bg-[var(--danger-soft)]/70 hover:bg-[var(--danger-soft)]'
    if (severity) return 'bg-[var(--warning-soft)] hover:bg-[#fceec7]'
  }
  return 'bg-white/45 hover:bg-white/75'
}

function onRowClick(idx: number, e: MouseEvent) {
  store.selectRow(idx, {
    range: e.shiftKey,
    toggle: e.ctrlKey || e.metaKey,
    syncPlayhead: !e.shiftKey && !e.ctrlKey && !e.metaKey,
  })
}

watch(
  [() => store.activeIndex, () => store.selectedIndices],
  async ([idx]) => {
    if (idx === null) return
    await nextTick()
    const rowEl = tableContainerRef.value?.querySelector<HTMLElement>(
      `tr[data-row-index="${idx}"]`,
    )
    rowEl?.scrollIntoView({ block: 'nearest' })
  },
)
</script>

<template>
  <section
    class="studio-card studio-card-dense flex-1 min-h-0 flex flex-col overflow-hidden"
    aria-label="歌词四轨校对表"
  >
    <!-- 筛选与轨道导入栏 -->
    <div
      class="flex flex-wrap items-center justify-between gap-2 border-b border-white/70 bg-white/45 backdrop-blur-md px-3 py-1.5"
    >
      <div class="flex flex-wrap items-center gap-2">
        <span class="ctrl-sm rounded-full bg-white/72 border border-white/85 px-2.5 font-semibold text-[var(--fg)] tabular-nums shadow-[inset_0_1px_0_rgba(255,255,255,0.9)]">
          共 {{ store.segments.length }} 句
        </span>

        <div v-if="store.flaggedLineIndices.length" class="flex items-center gap-1">
          <button type="button" class="btn-tactile btn-toggle-studio ctrl-sm gap-1 rounded-full px-2.5"
            :aria-pressed="store.diagnosticsFilter === 'issues'" :title="issueHint"
            @click="store.diagnosticsFilter = store.diagnosticsFilter === 'issues' ? 'all' : 'issues'">
            <AlertCircle v-if="store.diagnosticsReport?.summary.errorCount" class="size-3.5 text-[var(--danger)]" />
            <AlertTriangle v-else class="size-3.5" />
            仅看异常行 ({{ store.flaggedLineIndices.length }})
          </button>
          <button type="button" class="btn-tactile btn-secondary-studio ctrl-sm w-7 rounded-full"
            aria-label="跳到上一处异常" title="跳到上一处未复核异常并移动指针"
            :disabled="!store.unresolvedFlaggedLineIndices.length" @click="jump('prev')">
            <ChevronUp class="size-4" />
          </button>
          <button type="button" class="btn-tactile btn-secondary-studio ctrl-sm w-7 rounded-full"
            aria-label="跳到下一处异常" title="跳到下一处未复核异常并移动指针"
            :disabled="!store.unresolvedFlaggedLineIndices.length" @click="jump('next')">
            <ChevronDown class="size-4" />
          </button>
        </div>

        <div class="relative">
          <Search
            class="h-3.5 w-3.5 text-[var(--fg-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none"
          />
          <input
            v-model="store.searchQuery"
            type="text"
            placeholder="筛选歌词或译文…"
            aria-label="筛选歌词行"
            class="studio-input ctrl-sm w-44 xl:w-52 rounded-full pl-8 pr-7"
          />
          <button
            v-if="store.searchQuery"
            type="button"
            aria-label="清除筛选文字"
            class="ctrl-sm absolute right-2.5 top-1/2 -translate-y-1/2 text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
            @click="store.searchQuery = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <span class="hidden xl:inline text-[length:var(--text-xs)] text-[var(--fg-secondary)] mr-0.5">导入独立轨道：</span>
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-3 font-medium cursor-pointer"
          @click="store.importTrack('romaji')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          罗马音文件
        </button>
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-3 font-medium cursor-pointer"
          @click="store.importTrack('zh')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          中文文件
        </button>
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-3 font-medium cursor-pointer"
          @click="store.importTrack('en')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          英文文件
        </button>
      </div>
    </div>

    <!-- 滚动表格 -->
    <div ref="tableContainerRef" class="flex-1 min-h-0 overflow-auto">
      <table class="w-full border-collapse text-left [overflow-wrap:anywhere]">
        <thead class="sticky top-0 z-10 bg-white/78 backdrop-blur-md border-b border-[var(--border)] text-[length:var(--text-xs)] font-semibold text-[var(--fg-secondary)]">
          <tr>
            <th class="w-12 px-2.5 py-1.5 text-center">#</th>
            <th class="w-40 px-2.5 py-1.5">起止时间</th>
            <th class="min-w-[160px] px-2.5 py-1.5">日文歌词（只读）</th>
            <th v-if="activeTracks.romaji" class="min-w-[150px] px-2.5 py-1.5">罗马音</th>
            <th v-if="activeTracks.zh" class="min-w-[150px] px-2.5 py-1.5">中文</th>
            <th v-if="activeTracks.en" class="min-w-[140px] px-2.5 py-1.5">英文</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[var(--border)] text-[length:var(--text-sm)]">
          <tr
            v-for="idx in store.filteredIndices"
            :key="idx"
            :data-row-index="idx"
            class="scroll-mt-8 transition-colors duration-100 cursor-pointer"
            :class="rowTint(idx)"
            @click="onRowClick(idx, $event)"
          >
            <td
              class="px-2.5 py-1.5 text-center whitespace-nowrap font-semibold tabular-nums"
              :class="store.activeIndex === idx ? 'text-[var(--accent-active)]' : 'text-[var(--fg-secondary)]'"
            >
              <span class="inline-flex items-center justify-center gap-1">
                <span
                  v-if="store.activeIndex === idx"
                  class="h-1.5 w-1.5 rounded-full bg-[var(--accent)]"
                  aria-hidden="true"
                />
                {{ idx + 1 }}
                <span v-if="store.findingsForLine(idx).length"
                  :title="store.isLineReviewed(idx) ? '本次会话已标记复核' : store.findingsForLine(idx).map(f => f.title).join('、')">
                  <CheckCircle2 v-if="store.isLineReviewed(idx)" class="size-3 text-[var(--mint)]" />
                  <AlertCircle v-else-if="store.lineMaxSeverity(idx) === 'error'" class="size-3 text-[var(--danger)]" />
                  <AlertTriangle v-else class="size-3 text-[var(--warning)]" />
                </span>
              </span>
            </td>
            <td class="px-2.5 py-1.5 text-[var(--fg-secondary)] tabular-nums whitespace-nowrap">
              {{ formatMsTs(store.segments[idx].start) }}
              <span class="mx-0.5 text-[var(--fg-muted)]">→</span>
              {{ formatMsTs(store.segments[idx].end) }}
            </td>
            <td class="px-2.5 py-1.5 font-medium text-[var(--fg)]">
              {{ store.segments[idx].text }}
            </td>
            <td v-if="activeTracks.romaji" class="px-2.5 py-1.5 text-[var(--fg-secondary)]">
              {{ store.effectiveRomaji(idx) || '—' }}
            </td>
            <td v-if="activeTracks.zh" class="px-2.5 py-1.5 text-[var(--fg)]">
              {{ store.effectiveZh(idx) || '—' }}
            </td>
            <td v-if="activeTracks.en" class="px-2.5 py-1.5 text-[var(--fg-secondary)]">
              {{ store.effectiveEn(idx) || '—' }}
            </td>
          </tr>

          <tr v-if="store.filteredIndices.length === 0">
            <td colspan="6" class="px-4 py-10 text-center text-[length:var(--text-sm)] text-[var(--fg-muted)]">
              没有符合当前筛选条件的歌词行。
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

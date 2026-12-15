<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { AlertTriangle, FileText, Search, X } from 'lucide-vue-next'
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

const filteredIndices = computed(() => {
  const q = store.searchQuery.trim().toLowerCase()
  const out: number[] = []
  for (let i = 0; i < store.segments.length; i++) {
    if (store.lowConfidenceOnly && !store.isLowConfidence(i)) continue
    if (q) {
      const ja = (store.segments[i].text || '').toLowerCase()
      const ro = store.effectiveRomaji(i).toLowerCase()
      const zh = store.effectiveZh(i).toLowerCase()
      const en = store.effectiveEn(i).toLowerCase()
      if (!ja.includes(q) && !ro.includes(q) && !zh.includes(q) && !en.includes(q)) {
        continue
      }
    }
    out.push(i)
  }
  return out
})

const selectedSet = computed(() => new Set(store.selectedIndices))

function onRowClick(idx: number, e: MouseEvent) {
  store.selectRow(idx, {
    range: e.shiftKey,
    toggle: e.ctrlKey || e.metaKey,
    syncPlayhead: !e.shiftKey && !e.ctrlKey && !e.metaKey,
  })
}

watch(
  () => store.activeIndex,
  async (idx) => {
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
    class="flex-1 min-h-0 rounded-xl border border-[var(--border)] bg-[var(--surface)] flex flex-col overflow-hidden"
    aria-label="歌词四轨校对表"
  >
    <!-- 筛选与轨道导入栏 -->
    <div
      class="flex flex-wrap items-center justify-between gap-2.5 border-b border-[var(--border)] bg-[var(--bg-tint)] px-3.5 py-2"
    >
      <div class="flex flex-wrap items-center gap-2">
        <span class="text-[13px] font-semibold text-[var(--fg)] tabular-nums">
          共 {{ store.segments.length }} 句
        </span>

        <button
          v-if="store.lowConfidenceCount > 0"
          type="button"
          class="inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[12px] font-medium transition-colors cursor-pointer"
          :class="
            store.lowConfidenceOnly
              ? 'border-[#d6a944] bg-[var(--warning-soft)] text-[var(--warning)]'
              : 'border-[var(--border-strong)] bg-[var(--surface)] text-[var(--fg-secondary)] hover:bg-[var(--warning-soft)]'
          "
          @click="store.lowConfidenceOnly = !store.lowConfidenceOnly"
        >
          <AlertTriangle class="h-3.5 w-3.5 text-[var(--warning)]" />
          仅显示低置信行 ({{ store.lowConfidenceCount }})
        </button>

        <div class="relative">
          <Search
            class="h-3.5 w-3.5 text-[var(--fg-muted)] absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
          />
          <input
            v-model="store.searchQuery"
            type="text"
            placeholder="筛选日文 / 罗马音 / 译文…"
            aria-label="筛选歌词行"
            class="w-52 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] pl-8 pr-7 py-1 text-[12.5px] focus:border-[var(--accent)]"
          />
          <button
            v-if="store.searchQuery"
            type="button"
            aria-label="清除筛选文字"
            class="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
            @click="store.searchQuery = ''"
          >
            <X class="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      <div class="flex flex-wrap items-center gap-1.5">
        <span class="text-[12px] text-[var(--fg-secondary)] mr-0.5">导入独立轨道：</span>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] cursor-pointer"
          @click="store.importTrack('romaji')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          罗马音文件
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] cursor-pointer"
          @click="store.importTrack('zh')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          中文文件
        </button>
        <button
          type="button"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] cursor-pointer"
          @click="store.importTrack('en')"
        >
          <FileText class="h-3.5 w-3.5 text-[var(--accent)]" />
          英文文件
        </button>
      </div>
    </div>

    <!-- 滚动表格 -->
    <div ref="tableContainerRef" class="flex-1 min-h-0 overflow-auto">
      <table class="w-full border-collapse text-left">
        <thead class="sticky top-0 z-10 bg-[var(--surface-alt)] border-b border-[var(--border)] text-[12px] font-semibold text-[var(--fg-secondary)]">
          <tr>
            <th class="w-12 px-3 py-2 text-center">#</th>
            <th class="w-44 px-3 py-2">起止时间</th>
            <th class="min-w-[210px] px-3 py-2">日文歌词（只读）</th>
            <th v-if="activeTracks.romaji" class="min-w-[190px] px-3 py-2">罗马音</th>
            <th v-if="activeTracks.zh" class="min-w-[190px] px-3 py-2">中文</th>
            <th v-if="activeTracks.en" class="min-w-[170px] px-3 py-2">英文</th>
          </tr>
        </thead>
        <tbody class="divide-y divide-[var(--border)] text-[13px]">
          <tr
            v-for="idx in filteredIndices"
            :key="idx"
            :data-row-index="idx"
            class="transition-colors cursor-pointer"
            :class="[
              selectedSet.has(idx)
                ? 'bg-[var(--accent-soft)]'
                : store.isLowConfidence(idx)
                  ? 'bg-[var(--warning-soft)] hover:bg-[#fceec7]'
                  : 'bg-[var(--surface)] hover:bg-[var(--surface-alt)]',
            ]"
            @click="onRowClick(idx, $event)"
          >
            <td class="px-3 py-2 text-center text-[12px] font-semibold text-[var(--fg-secondary)] tabular-nums">
              <span class="inline-flex items-center gap-1">
                {{ idx + 1 }}
                <AlertTriangle
                  v-if="store.isLowConfidence(idx)"
                  class="h-3 w-3 text-[var(--warning)]"
                  title="模型置信度较低"
                />
              </span>
            </td>
            <td class="px-3 py-2 text-[12px] text-[var(--fg-secondary)] tabular-nums whitespace-nowrap">
              {{ formatMsTs(store.segments[idx].start) }} → {{ formatMsTs(store.segments[idx].end) }}
            </td>
            <td class="px-3 py-2 font-medium text-[var(--fg)]">
              {{ store.segments[idx].text }}
            </td>
            <td v-if="activeTracks.romaji" class="px-3 py-2 text-[var(--fg-secondary)]">
              {{ store.effectiveRomaji(idx) || '—' }}
            </td>
            <td v-if="activeTracks.zh" class="px-3 py-2 text-[var(--fg)]">
              {{ store.effectiveZh(idx) || '—' }}
            </td>
            <td v-if="activeTracks.en" class="px-3 py-2 text-[var(--fg-secondary)]">
              {{ store.effectiveEn(idx) || '—' }}
            </td>
          </tr>

          <tr v-if="filteredIndices.length === 0">
            <td colspan="6" class="px-4 py-10 text-center text-[13px] text-[var(--fg-muted)]">
              没有符合当前筛选条件的歌词行。
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

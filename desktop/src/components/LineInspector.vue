<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { AlertTriangle, Check, Clock3 } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { formatMsTs, parseTs } from '../utils/timing'

const store = useProjectStore()

const activeIdx = computed(() => store.activeIndex)
const activeSeg = computed(() =>
  activeIdx.value !== null ? store.segments[activeIdx.value] ?? null : null,
)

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
        <span
          v-if="store.isLowConfidence(activeIdx)"
          class="ctrl-sm shrink-0 gap-1 rounded-full bg-[var(--warning-soft)] border border-[var(--warning-border)] px-2.5 font-medium text-[var(--warning)]"
          title="模型对齐置信度较低，建议结合音频波形复核"
        >
          <AlertTriangle class="h-3 w-3" />
          建议复核
        </span>
      </div>

      <div class="flex shrink-0 items-center gap-2">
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

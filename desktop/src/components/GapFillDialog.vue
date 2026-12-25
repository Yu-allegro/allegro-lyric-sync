<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { attachDialogLightDismiss } from '../utils/dialogFallback'
import { previewFillTextGaps } from '../utils/timing'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  close: []
}>()

const store = useProjectStore()
const dialogRef = ref<HTMLDialogElement | null>(null)
let cleanupLightDismiss: (() => void) | null = null

const scope = ref<'all' | 'selected' | 'fromActive'>('all')
const mode = ref<'threshold' | 'allGaps'>('threshold')
const maxGapSec = ref(0.5)
const keepGapMs = ref(0)

watch(
  () => props.open,
  (isOpen) => {
    const dlg = dialogRef.value
    if (!dlg) return
    if (isOpen && !dlg.open) {
      scope.value = store.selectedIndices.length >= 2 ? 'selected' : 'all'
      dlg.showModal()
    } else if (!isOpen && dlg.open) {
      dlg.close('')
    }
  },
)

onMounted(() => {
  if (dialogRef.value) {
    cleanupLightDismiss = attachDialogLightDismiss(dialogRef.value)
  }
})

onBeforeUnmount(() => {
  cleanupLightDismiss?.()
})

function onDialogClose() {
  if (dialogRef.value) {
    dialogRef.value.returnValue = ''
  }
  emit('close')
}

function closeDialog() {
  dialogRef.value?.close('')
}

const preview = computed(() => {
  if (!store.segments.length) return null
  try {
    const maxGap = mode.value === 'threshold' ? Math.max(0.01, Number(maxGapSec.value) || 0.5) : null
    const keepGap = Math.max(0, (Number(keepGapMs.value) || 0) / 1000)
    const startIndex = scope.value === 'fromActive' && store.activeIndex !== null ? store.activeIndex : 0
    const indices = scope.value === 'selected' ? store.selectedIndices : null
    return previewFillTextGaps(store.segments, { maxGap, keepGap, startIndex, indices })
  } catch {
    return null
  }
})

function confirmApply() {
  const maxGap = mode.value === 'threshold' ? Math.max(0.01, Number(maxGapSec.value) || 0.5) : null
  const keepGap = Math.max(0, (Number(keepGapMs.value) || 0) / 1000)
  store.applyBatchGapFill({ scope: scope.value, maxGap, keepGap })
  closeDialog()
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    closedby="any"
    aria-labelledby="gap-fill-title"
    @close="onDialogClose"
  >
    <div class="p-[var(--pad-dialog)] flex flex-col gap-[var(--space-5)]">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="gap-fill-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">
            批量填补歌词空隙
          </h1>
          <p class="mt-0.5 text-[length:var(--text-xs)] text-[var(--fg-secondary)]">
            顺延上一句结束时间以消除字幕闪烁，支持按阈值自动跳过长间奏。
          </p>
        </div>
        <button
          type="button"
          aria-label="关闭弹窗"
          class="btn-tactile btn-secondary-studio ctrl-icon-md text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
          @click="closeDialog"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <fieldset class="space-y-1.5">
        <legend class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">处理范围</legend>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-[var(--space-3)] text-[length:var(--text-xs)]">
          <label class="btn-tactile flex items-center gap-1.5 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]">
            <input v-model="scope" type="radio" value="all" class="accent-[var(--accent)]" />
            <span>整首全部</span>
          </label>
          <label
            class="btn-tactile flex items-center gap-1.5 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]"
            :class="{ 'opacity-45 pointer-events-none': store.selectedIndices.length < 2 }"
          >
            <input
              v-model="scope"
              type="radio"
              value="selected"
              :disabled="store.selectedIndices.length < 2"
              class="accent-[var(--accent)]"
            />
            <span>已选中句 ({{ store.selectedIndices.length }})</span>
          </label>
          <label
            class="btn-tactile flex items-center gap-1.5 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]"
            :class="{ 'opacity-45 pointer-events-none': store.activeIndex === null }"
          >
            <input
              v-model="scope"
              type="radio"
              value="fromActive"
              :disabled="store.activeIndex === null"
              class="accent-[var(--accent)]"
            />
            <span>当前行起</span>
          </label>
        </div>
      </fieldset>

      <fieldset class="space-y-2">
        <legend class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">填补方式</legend>
        <label class="btn-tactile flex items-center justify-between gap-3 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3.5 py-2.5 text-[length:var(--text-sm)] cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]">
          <span class="flex items-center gap-2">
            <input v-model="mode" type="radio" value="threshold" class="accent-[var(--accent)]" />
            仅填补短于阈值的空隙（保留长间奏）
          </span>
          <span class="inline-flex items-center gap-1 text-[length:var(--text-xs)]">
            <input
              v-model.number="maxGapSec"
              type="number"
              min="0.05"
              max="10"
              step="0.05"
              :disabled="mode !== 'threshold'"
              class="studio-input h-[var(--control-h-sm)] w-20 rounded-[var(--radius-md)] px-2 text-right text-[length:var(--text-xs)] tabular-nums disabled:opacity-55"
            />
            秒
          </span>
        </label>

        <label class="btn-tactile flex items-center gap-2 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3.5 py-2.5 text-[length:var(--text-sm)] cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]">
          <input v-model="mode" type="radio" value="allGaps" class="accent-[var(--accent)]" />
          <span>填满选定范围内的全部空隙</span>
        </label>
      </fieldset>

      <label class="flex items-center justify-between gap-3 text-[length:var(--text-sm)]">
        <span class="font-medium text-[var(--fg)]">句间保留呼吸间隔（可选）</span>
        <span class="inline-flex items-center gap-1">
          <input
            v-model.number="keepGapMs"
            type="number"
            min="0"
            max="300"
            step="10"
            class="studio-input h-[var(--control-h-sm)] w-20 rounded-[var(--radius-md)] px-2 text-right text-[length:var(--text-xs)] tabular-nums"
          />
          毫秒
        </span>
      </label>

      <div
        v-if="preview"
        class="lg-well rounded-[var(--radius-lg)] px-[var(--pad-card-dense)] py-[var(--space-3-5)] text-[length:var(--text-xs)] text-[var(--fg-secondary)]"
      >
        <template v-if="preview.filledCount > 0">
          预计将延长 <strong class="text-[var(--accent-active)] tabular-nums">{{ preview.filledCount }}</strong> 句结束时间，合计填补
          <strong class="text-[var(--fg)] tabular-nums">{{ preview.totalFilledSeconds.toFixed(2) }}</strong> 秒
          <span v-if="preview.skippedLongCount > 0">（自动跳过长间奏 {{ preview.skippedLongCount }} 处）</span>。
        </template>
        <template v-else>
          当前参数下没有需要填补的空隙。
        </template>
      </div>

      <div class="flex items-center justify-end gap-2 pt-1">
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 font-medium cursor-pointer"
          @click="closeDialog"
        >
          取消
        </button>
        <button
          type="button"
          :disabled="!preview || preview.filledCount === 0"
          class="btn-tactile btn-primary-glass ctrl-md rounded-full px-5 font-semibold disabled:opacity-45 cursor-pointer"
          @click="confirmApply"
        >
          确认填补
        </button>
      </div>
    </div>
  </dialog>
</template>

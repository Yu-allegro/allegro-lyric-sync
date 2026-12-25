<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { attachDialogLightDismiss } from '../utils/dialogFallback'
import { formatMsTs, shiftSegments } from '../utils/timing'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  close: []
}>()

const store = useProjectStore()
const dialogRef = ref<HTMLDialogElement | null>(null)
let cleanupLightDismiss: (() => void) | null = null

const scope = ref<'all' | 'fromActive' | 'selected'>('all')
const deltaMs = ref(0)

function adjustDelta(preset: number) {
  deltaMs.value = (Number(deltaMs.value) || 0) + preset
}

watch(
  () => props.open,
  (isOpen) => {
    const dlg = dialogRef.value
    if (!dlg) return
    if (isOpen && !dlg.open) {
      scope.value = store.selectedIndices.length > 1 ? 'selected' : 'all'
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

const targetRangeSummary = computed(() => {
  const segs = store.segments
  if (!segs.length) return ''
  let first = 0
  let last = segs.length - 1
  if (scope.value === 'fromActive' && store.activeIndex !== null) {
    first = store.activeIndex
  } else if (scope.value === 'selected' && store.selectedIndices.length > 0) {
    const sorted = [...store.selectedIndices].sort((a, b) => a - b)
    first = sorted[0]
    last = sorted[sorted.length - 1]
  }
  const deltaSec = (Number(deltaMs.value) || 0) / 1000
  const shifted = shiftSegments(segs, deltaSec, {
    startIndex: first, indices: scope.value === 'selected' ? store.selectedIndices : null,
  })
  const nextStart = shifted[first].start
  const nextEnd = shifted[last].end
  return `第 ${first + 1} 句开始 ${formatMsTs(segs[first].start)} → ${formatMsTs(nextStart)}；末句结束 ${formatMsTs(segs[last].end)} → ${formatMsTs(nextEnd)}`
})

function confirmApply() {
  const sec = (Number(deltaMs.value) || 0) / 1000
  if (Math.abs(sec) < 1e-6) {
    closeDialog()
    return
  }
  store.applyShift({ deltaSeconds: sec, scope: scope.value })
  closeDialog()
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    closedby="any"
    aria-labelledby="shift-title"
    @close="onDialogClose"
  >
    <div class="p-[var(--pad-dialog)] flex flex-col gap-[var(--space-5)]">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="shift-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">
            整体时间偏移
          </h1>
          <p class="mt-0.5 text-[length:var(--text-xs)] text-[var(--fg-secondary)]">
            负数表示提前出现，正数表示延后出现；不会早于 00:00.000。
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
        <legend class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">作用范围</legend>
        <div class="grid grid-cols-1 sm:grid-cols-3 gap-[var(--space-3)] text-[length:var(--text-xs)]">
          <label class="btn-tactile flex items-center gap-1.5 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]">
            <input v-model="scope" type="radio" value="all" class="accent-[var(--accent)]" />
            <span>全部行</span>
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
          <label
            class="btn-tactile flex items-center gap-1.5 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)]"
            :class="{ 'opacity-45 pointer-events-none': store.selectedIndices.length === 0 }"
          >
            <input
              v-model="scope"
              type="radio"
              value="selected"
              :disabled="store.selectedIndices.length === 0"
              class="accent-[var(--accent)]"
            />
            <span>已选中 ({{ store.selectedIndices.length }})</span>
          </label>
        </div>
      </fieldset>

      <div class="space-y-2">
        <label class="flex items-center justify-between gap-3 text-[length:var(--text-sm)]">
          <span class="font-medium text-[var(--fg)]">偏移毫秒数</span>
          <span class="inline-flex items-center gap-1.5">
            <input
              v-model.number="deltaMs"
              type="number"
              step="50"
              autofocus
              class="studio-input h-[var(--control-h-md)] w-28 rounded-[var(--radius-md)] px-2.5 text-right text-[length:var(--text-sm)] tabular-nums"
            />
            毫秒
          </span>
        </label>

        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="preset in [-500, -200, -100, -50, 50, 100, 200, 500]"
            :key="preset"
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 tabular-nums cursor-pointer"
            @click="adjustDelta(preset)"
          >
            {{ preset > 0 ? `+${preset}` : preset }}ms
          </button>
        </div>
      </div>

      <div
        v-if="targetRangeSummary"
        class="lg-well rounded-[var(--radius-lg)] px-[var(--pad-card-dense)] py-[var(--space-3-5)] text-[length:var(--text-xs)] text-[var(--fg-secondary)] tabular-nums"
      >
        {{ targetRangeSummary }}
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
          :disabled="!Number(deltaMs)"
          class="btn-tactile btn-primary-glass ctrl-md rounded-full px-5 font-semibold disabled:opacity-45 cursor-pointer"
          @click="confirmApply"
        >
          应用偏移
        </button>
      </div>
    </div>
  </dialog>
</template>

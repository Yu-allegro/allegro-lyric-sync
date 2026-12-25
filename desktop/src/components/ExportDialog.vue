<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowDown, ArrowUp, FolderOpen, FolderOutput, X } from 'lucide-vue-next'
import { pickExportDirectory } from '../api/bridge'
import { useProjectStore } from '../stores/project'
import {
  FORMAT_OPTIONS,
  TRACK_OPTIONS,
  type ExportFormatKey,
  type TrackKey,
} from '../types/project'
import { attachDialogLightDismiss } from '../utils/dialogFallback'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  close: []
}>()

const store = useProjectStore()
const dialogRef = ref<HTMLDialogElement | null>(null)
let cleanupLightDismiss: (() => void) | null = null

const trackOrder = ref<TrackKey[]>(['ja', 'romaji', 'zh', 'en'])
const enabledTracks = ref<Set<TrackKey>>(new Set(['ja', 'romaji', 'zh', 'en']))
const selectedFormats = ref<ExportFormatKey[]>(['srt', 'ass'])
const outdir = ref('')

const conflicts = ref<string[]>([])
const exporting = ref(false)
const errorMsg = ref('')
const exportedFiles = ref<string[]>([])

function parseProjectTrackSpec(spec: string): { order: TrackKey[]; enabled: Set<TrackKey> } {
  const map: Record<string, TrackKey> = { 日: 'ja', 罗: 'romaji', 中: 'zh', 英: 'en' }
  const found: TrackKey[] = []
  for (const ch of spec) {
    const k = map[ch]
    if (k && !found.includes(k)) found.push(k)
  }
  const all: TrackKey[] = ['ja', 'romaji', 'zh', 'en']
  const order = [...found, ...all.filter((k) => !found.includes(k))]
  return { order, enabled: new Set(found.length ? found : all) }
}

function buildTrackSpec(): string {
  const charMap: Record<TrackKey, string> = { ja: '日', romaji: '罗', zh: '中', en: '英' }
  return trackOrder.value
    .filter((k) => enabledTracks.value.has(k))
    .map((k) => charMap[k])
    .join('')
}

watch(
  () => props.open,
  (isOpen) => {
    const dlg = dialogRef.value
    if (!dlg) return
    if (isOpen && !dlg.open) {
      const parsed = parseProjectTrackSpec(store.project?.tracks || '日罗中英')
      trackOrder.value = parsed.order
      enabledTracks.value = parsed.enabled
      selectedFormats.value = [...(store.project?.formats ?? ['srt', 'ass'])]
      outdir.value = store.project?.outdir ?? ''
      conflicts.value = []
      errorMsg.value = ''
      exportedFiles.value = []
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

function toggleTrack(k: TrackKey) {
  const next = new Set(enabledTracks.value)
  if (next.has(k)) {
    if (next.size <= 1) return
    next.delete(k)
  } else {
    next.add(k)
  }
  enabledTracks.value = next
}

function moveTrack(index: number, delta: -1 | 1) {
  const target = index + delta
  if (target < 0 || target >= trackOrder.value.length) return
  const arr = [...trackOrder.value]
  const [item] = arr.splice(index, 1)
  arr.splice(target, 0, item)
  trackOrder.value = arr
}

function toggleFormat(fmt: ExportFormatKey) {
  const idx = selectedFormats.value.indexOf(fmt)
  if (idx >= 0) {
    if (selectedFormats.value.length <= 1) return
    selectedFormats.value.splice(idx, 1)
  } else {
    selectedFormats.value.push(fmt)
  }
}

async function chooseDirectory() {
  const chosen = await pickExportDirectory(outdir.value || undefined)
  if (chosen) {
    outdir.value = chosen
    conflicts.value = []
  }
}

const defaultDirHint = computed(() => {
  if (outdir.value.trim()) return outdir.value.trim()
  const media = store.project?.paths.media?.trim()
  if (media) {
    return media.replace(/[\\/][^\\/]+$/, '')
  }
  return '尚未指定目录，请先选择导出目录'
})

async function handleExport(forceOverwrite = false) {
  errorMsg.value = ''
  exportedFiles.value = []
  const trackSpec = buildTrackSpec()
  if (!trackSpec) {
    errorMsg.value = '请至少保留一条输出轨道'
    return
  }
  if (!selectedFormats.value.length) {
    errorMsg.value = '请至少选择一种输出格式'
    return
  }

  const settings = {
    tracks: trackSpec,
    formats: [...selectedFormats.value],
    outdir: outdir.value.trim(),
  }

  exporting.value = true
  try {
    if (!forceOverwrite) {
      const existing = await store.checkExportConflicts(settings)
      if (existing.length > 0) {
        conflicts.value = existing
        return
      }
    }
    conflicts.value = []
    store.updateExportSettings(settings)
    exportedFiles.value = await store.runExport()
  } catch (err) {
    errorMsg.value = err instanceof Error ? err.message : String(err)
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    closedby="any"
    aria-labelledby="export-title"
    @close="onDialogClose"
  >
    <div class="p-[var(--pad-dialog)] flex flex-col gap-[var(--space-5)]">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="export-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">
            字幕轨道与导出
          </h1>
          <p class="mt-0.5 text-[length:var(--text-xs)] text-[var(--fg-secondary)]">
            直接基于当前校对结果导出成品字幕，不触发任何模型推理。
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

      <!-- 轨道勾选与排序 -->
      <div class="space-y-1.5">
        <div class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">输出轨道与上下顺序</div>
        <div class="grid grid-cols-2 gap-2">
          <div
            v-for="(key, idx) in trackOrder"
            :key="key"
            class="flex items-center justify-between rounded-[var(--radius-lg)] border px-3 py-2 backdrop-blur-sm transition-colors duration-150"
            :class="enabledTracks.has(key) ? 'bg-[var(--accent-soft)] border-white/85 shadow-[inset_0_1px_0_rgba(255,255,255,0.85)]' : 'bg-white/45 border-white/70 opacity-75'"
          >
            <label class="flex items-center gap-2 text-[length:var(--text-sm)] cursor-pointer">
              <input
                type="checkbox"
                :checked="enabledTracks.has(key)"
                class="accent-[var(--accent)]"
                @change="toggleTrack(key)"
              />
              <span class="font-medium">
                {{ TRACK_OPTIONS.find((t) => t.key === key)?.label }}
              </span>
            </label>
            <div class="flex items-center gap-0.5">
              <button
                type="button"
                :disabled="idx === 0"
                aria-label="上移轨道"
                class="btn-tactile ctrl-sm w-[var(--control-h-sm)] rounded-full hover:bg-white/80 disabled:opacity-30 cursor-pointer"
                @click="moveTrack(idx, -1)"
              >
                <ArrowUp class="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                :disabled="idx === trackOrder.length - 1"
                aria-label="下移轨道"
                class="btn-tactile ctrl-sm w-[var(--control-h-sm)] rounded-full hover:bg-white/80 disabled:opacity-30 cursor-pointer"
                @click="moveTrack(idx, 1)"
              >
                <ArrowDown class="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 格式多选 -->
      <div class="space-y-1.5">
        <div class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">字幕格式</div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
          <label
            v-for="fmt in FORMAT_OPTIONS"
            :key="fmt.key"
            class="btn-tactile flex items-start gap-2 rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-sm px-3 py-2 cursor-pointer hover:bg-white/75"
            :class="{ 'border-[var(--accent-border)] bg-[var(--accent-soft)] shadow-[inset_0_1px_0_rgba(255,255,255,0.88)]': selectedFormats.includes(fmt.key) }"
          >
            <input
              type="checkbox"
              :checked="selectedFormats.includes(fmt.key)"
              class="mt-0.5 accent-[var(--accent)]"
              @change="toggleFormat(fmt.key)"
            />
            <span class="min-w-0">
              <span class="block text-[length:var(--text-sm)] font-medium text-[var(--fg)]">
                {{ fmt.label }}
                <span class="text-[length:var(--text-2xs)] text-[var(--fg-muted)] tabular-nums">{{ fmt.ext }}</span>
              </span>
              <span class="block text-[length:var(--text-2xs)] text-[var(--fg-secondary)]">{{ fmt.hint }}</span>
            </span>
          </label>
        </div>
      </div>

      <!-- 导出目录 -->
      <div class="space-y-1.5">
        <div class="text-[length:var(--text-xs)] font-semibold text-[var(--fg)]">导出目录</div>
        <div class="flex items-center gap-2">
          <input
            v-model="outdir"
            type="text"
            :placeholder="defaultDirHint"
            aria-label="字幕导出目录"
            class="studio-input flex-1 min-w-0 h-[var(--control-h-md)] rounded-[var(--radius-md)] px-3 text-[length:var(--text-sm)]"
          />
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-md gap-1 rounded-full px-3.5 font-medium cursor-pointer shrink-0"
            @click="chooseDirectory"
          >
            <FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" />
            浏览…
          </button>
        </div>
      </div>

      <!-- 冲突确认 -->
      <div
        v-if="conflicts.length > 0"
        class="rounded-[var(--radius-lg)] border border-[var(--warning-border)] bg-[var(--warning-soft)] p-[var(--pad-card-dense)] text-[length:var(--text-xs)] text-[var(--warning)] space-y-2"
      >
        <div class="font-semibold">目标目录已有同名文件，是否覆盖？</div>
        <ul class="list-disc pl-5 space-y-0.5 text-[length:var(--text-xs)]">
          <li v-for="c in conflicts" :key="c" class="break-all">{{ c }}</li>
        </ul>
        <div class="flex justify-end gap-2 pt-1">
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3.5 cursor-pointer"
            @click="conflicts = []"
          >
            先不覆盖
          </button>
          <button
            type="button"
            class="btn-tactile ctrl-sm rounded-full bg-[var(--warning)] px-3.5 font-semibold text-white cursor-pointer"
            @click="handleExport(true)"
          >
            确认覆盖并导出
          </button>
        </div>
      </div>

      <!-- 错误提示 -->
      <p v-if="errorMsg" class="rounded-[var(--radius-lg)] border border-[var(--danger-border)] bg-[var(--danger-soft)] px-[var(--pad-card-dense)] py-[var(--space-3)] text-[length:var(--text-xs)] text-[var(--danger)] font-medium">
        {{ errorMsg }}
      </p>

      <!-- 导出结果 -->
      <div
        v-if="exportedFiles.length > 0"
        class="rounded-[var(--radius-lg)] border border-[var(--mint-border)] bg-[var(--mint-soft)] p-[var(--pad-card-dense)] text-[length:var(--text-xs)] text-[var(--success)] space-y-2"
      >
        <div class="font-semibold">已成功导出 {{ exportedFiles.length }} 个文件：</div>
        <ul class="list-disc pl-5 space-y-0.5 text-[length:var(--text-xs)]">
          <li v-for="f in exportedFiles" :key="f" class="break-all">{{ f }}</li>
        </ul>
        <div class="flex justify-end">
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-sm gap-1 rounded-full px-3.5 font-medium cursor-pointer"
            @click="store.openOutputFolder(exportedFiles[0])"
          >
            <FolderOutput class="h-3.5 w-3.5 text-[var(--accent)]" />
            打开导出目录
          </button>
        </div>
      </div>

      <div class="flex items-center justify-end gap-2 pt-1">
        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 font-medium cursor-pointer"
          @click="closeDialog"
        >
          关闭
        </button>
        <button
          type="button"
          :disabled="exporting"
          class="btn-tactile btn-primary-glass ctrl-md rounded-full px-5 font-semibold disabled:opacity-45 cursor-pointer"
          @click="handleExport(false)"
        >
          {{ exporting ? '正在导出…' : '立即导出' }}
        </button>
      </div>
    </div>
  </dialog>
</template>

<script setup lang="ts">
import { version } from '../../package.json'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { DownloadCloud, RefreshCw, Sparkles, X } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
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

const CURRENT_VERSION = version

watch(
  () => props.open,
  (isOpen) => {
    const dlg = dialogRef.value
    if (!dlg) return
    if (isOpen && !dlg.open) {
      dlg.showModal()
      if (!store.availableUpdate && !store.checkingUpdate) {
        void store.checkForUpdates(false)
      }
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
  if (store.downloadingUpdate) {
    dialogRef.value?.showModal()
    return
  }
  emit('close')
}

function closeDialog() {
  if (store.downloadingUpdate) return
  dialogRef.value?.close('')
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    :closedby="store.downloadingUpdate ? 'none' : 'any'"
    @cancel="store.downloadingUpdate && $event.preventDefault()"
    aria-labelledby="update-title"
    @close="onDialogClose"
  >
    <div class="p-6 flex flex-col gap-4">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="update-title" class="text-[16px] font-bold tracking-[-0.015em] text-[var(--fg)]">
            检查与安装更新
          </h1>
          <p class="mt-0.5 text-[12.5px] text-[var(--fg-secondary)]">
            当前版本 <span class="font-semibold tabular-nums text-[var(--fg)]">v{{ CURRENT_VERSION }}</span> · 升级会同步更新界面、导出引擎与内置 Python 对齐源码，外部模型与环境保持不变。
          </p>
        </div>
        <button
          type="button"
          aria-label="关闭弹窗"
          :disabled="store.downloadingUpdate"
          class="btn-tactile btn-secondary-studio rounded-full p-1.5 text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer"
          @click="closeDialog"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <!-- 更新状态卡片 -->
      <div
        v-if="store.availableUpdate"
        class="rounded-2xl border border-white/85 bg-[var(--accent-soft)] backdrop-blur-sm p-3.5 space-y-2 shadow-[inset_0_1px_0_rgba(255,255,255,0.85)]"
      >
        <div class="flex items-center justify-between gap-2">
          <span class="inline-flex items-center gap-1.5 text-[14px] font-bold text-[var(--accent-active)]">
            <Sparkles class="h-4 w-4" />
            发现新版本 v{{ store.availableUpdate.version }}
          </span>
          <span v-if="store.availableUpdate.date" class="text-[11.5px] text-[var(--fg-secondary)] tabular-nums">
            {{ store.availableUpdate.date.slice(0, 10) }}
          </span>
        </div>
        <pre
          v-if="store.availableUpdate.body"
          class="max-h-36 overflow-auto rounded-xl border border-white/80 bg-white/75 p-2.5 text-[12px] text-[var(--fg-secondary)] whitespace-pre-wrap leading-relaxed"
        >{{ store.availableUpdate.body }}</pre>
      </div>

      <div
        v-if="store.updateStatusText"
        class="lg-well rounded-2xl px-3.5 py-2.5 text-[12.5px] text-[var(--fg-secondary)]"
      >
        {{ store.updateStatusText }}
      </div>

      <!-- 下载进度 -->
      <div v-if="store.downloadingUpdate" class="space-y-1.5">
        <div class="flex justify-between text-[12px] text-[var(--fg-secondary)] tabular-nums">
          <span>正在下载并验证签名…</span>
          <span>{{ store.downloadPercent }}%</span>
        </div>
        <div class="h-2.5 w-full rounded-full bg-white/55 overflow-hidden border border-white/80 shadow-[inset_0_1px_2px_rgba(43,33,50,0.08)]">
          <div
            class="progress-shimmer h-full rounded-full bg-[linear-gradient(90deg,var(--accent)_0%,#ff9eb9_100%)] transition-[width] duration-200 ease-out"
            :style="{ width: `${Math.max(4, store.downloadPercent)}%` }"
          />
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <button
          type="button"
          :disabled="store.checkingUpdate || store.downloadingUpdate"
          class="btn-tactile btn-secondary-studio inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-[13px] font-medium disabled:opacity-45 cursor-pointer"
          @click="store.checkForUpdates(false)"
        >
          <RefreshCw class="h-3.5 w-3.5 text-[var(--accent)]" :class="{ 'animate-spin': store.checkingUpdate }" />
          {{ store.checkingUpdate ? '正在检查…' : '重新检查更新' }}
        </button>

        <div class="flex items-center gap-2">
          <button
            type="button"
            :disabled="store.downloadingUpdate"
            class="btn-tactile btn-secondary-studio rounded-full px-4.5 py-1.5 text-[13px] font-medium disabled:opacity-45 cursor-pointer"
            @click="closeDialog"
          >
            关闭
          </button>

          <button
            v-if="store.availableUpdate"
            type="button"
            :disabled="store.downloadingUpdate"
            class="btn-tactile btn-primary-glass inline-flex items-center gap-1.5 rounded-full px-5 py-1.5 text-[13px] font-semibold disabled:opacity-45 cursor-pointer"
            @click="store.installAvailableUpdate()"
          >
            <DownloadCloud class="h-4 w-4" />
            {{ store.downloadingUpdate ? '正在安装…' : '立即更新并重启' }}
          </button>
        </div>
      </div>
    </div>
  </dialog>
</template>

<script setup lang="ts">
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

const CURRENT_VERSION = '0.3.0'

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
  emit('close')
}

function closeDialog() {
  dialogRef.value?.close('')
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    closedby="any"
    aria-labelledby="update-title"
    @close="onDialogClose"
  >
    <div class="p-5 flex flex-col gap-4">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="update-title" class="text-[16px] font-bold text-[var(--fg)]">
            应用内更新（OTA）
          </h1>
          <p class="mt-0.5 text-[12.5px] text-[var(--fg-secondary)]">
            当前版本 <span class="font-semibold tabular-nums text-[var(--fg)]">v{{ CURRENT_VERSION }}</span> · 升级会同步更新界面、导出引擎与内置 Python 对齐源码，外部模型与环境保持不变。
          </p>
        </div>
        <button
          type="button"
          aria-label="关闭弹窗"
          class="rounded-lg p-1 text-[var(--fg-muted)] hover:bg-[var(--surface-alt)] hover:text-[var(--fg)] cursor-pointer"
          @click="closeDialog"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <!-- 更新状态卡片 -->
      <div
        v-if="store.availableUpdate"
        class="rounded-xl border border-[#d7c9f5] bg-[var(--accent-soft)] p-3.5 space-y-2"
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
          class="max-h-36 overflow-auto rounded-lg border border-[#dccff6] bg-[var(--surface)] p-2.5 text-[12px] text-[var(--fg-secondary)] whitespace-pre-wrap leading-relaxed"
        >{{ store.availableUpdate.body }}</pre>
      </div>

      <div
        v-if="store.updateStatusText"
        class="rounded-lg border border-[var(--border)] bg-[var(--surface-alt)] px-3 py-2 text-[12.5px] text-[var(--fg-secondary)]"
      >
        {{ store.updateStatusText }}
      </div>

      <!-- 下载进度 -->
      <div v-if="store.downloadingUpdate" class="space-y-1.5">
        <div class="flex justify-between text-[12px] text-[var(--fg-secondary)] tabular-nums">
          <span>正在下载并验证签名…</span>
          <span>{{ store.downloadPercent }}%</span>
        </div>
        <div class="h-2 w-full rounded-full bg-[var(--surface-alt)] overflow-hidden border border-[var(--border)]">
          <div
            class="h-full rounded-full bg-[var(--accent)] transition-all duration-200"
            :style="{ width: `${Math.max(4, store.downloadPercent)}%` }"
          />
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 pt-1">
        <button
          type="button"
          :disabled="store.checkingUpdate || store.downloadingUpdate"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-3.5 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-45 cursor-pointer"
          @click="store.checkForUpdates(false)"
        >
          <RefreshCw class="h-3.5 w-3.5 text-[var(--accent)]" :class="{ 'animate-spin': store.checkingUpdate }" />
          {{ store.checkingUpdate ? '正在检查…' : '重新检查更新' }}
        </button>

        <div class="flex items-center gap-2">
          <button
            type="button"
            :disabled="store.downloadingUpdate"
            class="rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-4 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--surface-alt)] disabled:opacity-45 cursor-pointer"
            @click="closeDialog"
          >
            关闭
          </button>

          <button
            v-if="store.availableUpdate"
            type="button"
            :disabled="store.downloadingUpdate"
            class="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-4 py-1.5 text-[13px] font-semibold text-[var(--fg-on-accent)] hover:bg-[var(--accent-hover)] disabled:opacity-45 cursor-pointer"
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

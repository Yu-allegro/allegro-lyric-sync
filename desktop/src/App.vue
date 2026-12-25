<script setup lang="ts">
import { getCurrentWindow } from '@tauri-apps/api/window'
import { ask } from '@tauri-apps/plugin-dialog'
import ModelCenter from './components/ModelCenter.vue'
import AboutDialog from './components/AboutDialog.vue'
import { changeRate } from './utils/playback'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { subscribeAlignEvents, subscribeDragDrop } from './api/bridge'
import AlignWorkspace from './components/AlignWorkspace.vue'
import DoctorDialog from './components/DoctorDialog.vue'
import EmptyWorkbench from './components/EmptyWorkbench.vue'
import ExportDialog from './components/ExportDialog.vue'
import GapFillDialog from './components/GapFillDialog.vue'
import LineInspector from './components/LineInspector.vue'
import LiquidGlassDefs from './components/LiquidGlassDefs.vue'
import ShiftDialog from './components/ShiftDialog.vue'
import SubtitleTable from './components/SubtitleTable.vue'
import TopToolbar from './components/TopToolbar.vue'
import UpdateDialog from './components/UpdateDialog.vue'
import WaveformTimeline from './components/WaveformTimeline.vue'
import { useProjectStore } from './stores/project'
import { attachDialogLightDismiss } from './utils/dialogFallback'
import {
  findDropTargetAt,
  inferTrackKindFromPath,
  isMediaFile,
  isProjectFile,
  isTextFile,
  type TrackDropKind,
} from './utils/dropRouting'

const store = useProjectStore()

const showGapFill = ref(false)
const showShift = ref(false)
const showExport = ref(false)
const showDoctor = ref(false)
const models = ref<InstanceType<typeof ModelCenter> | null>(null)
const about = ref<InstanceType<typeof AboutDialog> | null>(null)
const showUpdate = ref(false)
const isDragOver = ref(false)

const unsavedDialogRef = ref<HTMLDialogElement | null>(null)
const trackDropDialogRef = ref<HTMLDialogElement | null>(null)
let disposed = false
let unlistenClose: (() => void) | undefined
let closeAfterStop = false
let closing = false
const pendingTextQueue = ref<string[]>([])
let cleanupUnsavedDismiss: (() => void) | null = null
let cleanupTrackDropDismiss: (() => void) | null = null
let unlistenDragDrop: (() => void) | null = null
let unlistenAlign: (() => void) | null = null
let updateTimerId: number | null = null

const TRACK_LABELS_ZH: Record<TrackDropKind, string> = {
  ja: '日文歌词（主对齐轨道）',
  romaji: '手工罗马音',
  zh: '中文字幕',
  en: '英文字幕',
}

async function requestOpenProject(path?: string) {
  if (store.alignStatus !== 'idle') {
    store.setStatus('打轴任务正在运行，请等待完成或停止后再打开其他工程', 'warning')
    return
  }
  if (!await store.guardProject('打开其他工程')) return
  if (path) {
    try {
      await store.openProjectFromPath(path)
    } catch (err) {
      store.setStatus(err instanceof Error ? err.message : String(err), 'error')
    }
  } else {
    await store.openProjectDialog()
  }
}

watch(() => store.pendingAction, action => {
  const dialog = unsavedDialogRef.value
  if (!dialog) return
  if (action && !dialog.open) dialog.showModal()
  if (!action && dialog.open) dialog.close()
})

function currentTask() {
  return store.alignStatus
}

async function requestClose() {
  if (store.installing) {
    await ask('正在安装资源，请先在安装页停止任务或等待完成。', { title: '安装进行中', okLabel: '知道了' })
    return
  }
  if (closing || store.guarding || store.downloadingUpdate) return
  closing = true
  try {
    if (store.alignStatus !== 'idle') {
      if (store.alignStatus === 'stopping') {
        closeAfterStop = true
        return
      }
      if (!await ask('打轴仍在进行，是否安全停止后关闭？', {
        title: '关闭工作台', okLabel: '停止并关闭', cancelLabel: '继续打轴',
      })) return
      if (currentTask() === 'running') {
        closeAfterStop = true
        await store.requestStopAlignment()
        if (currentTask() === 'running') closeAfterStop = false
        if (currentTask() !== 'idle') return
      }
    }
    closeAfterStop = false
    if (!await store.guardProject('关闭工作台')) return
    await store.discardForExit()
    await getCurrentWindow().destroy()
  } catch (err) {
    store.setStatus(String(err), 'error')
  } finally {
    closing = false
  }
}

function isEditableTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false
  const tag = el.tagName.toLowerCase()
  return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable
}

function formatSkipped(value: unknown): string {
  const labels: Record<string, string> = {
    qwen: '低置信行复核', qwen3: '低置信行复核', mms: '日文演唱校准',
    melody: '音高分析', pitch: '音高分析', spectral_snap: '声谱吸附',
  }
  return (Array.isArray(value) ? value : [value]).map(item => {
    const name = String(item).trim()
    return labels[name.toLowerCase()] ?? name.replaceAll('_', ' ')
  }).join('、')
}

function onKeyDown(e: KeyboardEvent) {
  if (e.defaultPrevented || e.isComposing || store.guarding || store.downloadingUpdate ||
      document.querySelector('dialog[open]')) return
  const mod = e.ctrlKey || e.metaKey
  const key = e.key.toLowerCase()

  if (mod && key === 'o') {
    e.preventDefault()
    void requestOpenProject()
    return
  }
  if (mod && key === 's' && store.activeTab === 'edit' && store.project) {
    e.preventDefault()
    void store.saveProject()
    return
  }

  if (e.key === 'Escape' && !e.repeat && !isEditableTarget(e.target) && store.alignStatus !== 'idle') {
    e.preventDefault()
    void store.requestStopAlignment()
    return
  }

  if (store.activeTab !== 'edit' || !store.project) return

  if (mod && key === 'z' && !e.shiftKey) {
    if (isEditableTarget(e.target)) return
    e.preventDefault()
    store.undo()
    return
  }
  if (mod && (key === 'y' || (key === 'z' && e.shiftKey))) {
    if (isEditableTarget(e.target)) return
    e.preventDefault()
    store.redo()
    return
  }
  if (mod && key === 'a') {
    if (isEditableTarget(e.target)) return
    e.preventDefault()
    store.selectAllRows()
    return
  }

  if (isEditableTarget(e.target)) return

  if (!mod && !e.altKey && !e.shiftKey && ['l', ',', '.'].includes(key)) {
    e.preventDefault()
    if (key === 'l') {
      if (!e.repeat) store.loopActiveLine = !store.loopActiveLine
    } else store.playbackRate = changeRate(store.playbackRate, key === ',' ? -1 : 1)
    return
  }
  if (e.code === 'Space') {
    if (e.target instanceof HTMLElement && e.target.closest('button, a, summary, [role="button"]')) return
    e.preventDefault()
    if (store.isPlaying) store.stopAudio()
    else store.playActiveLine()
  } else if (!store.wordMode && e.key === '[') {
    e.preventDefault()
    store.snapActiveBoundary('start')
  } else if (!store.wordMode && e.key === ']') {
    e.preventDefault()
    store.snapActiveBoundary('end')
  } else if (e.key === 'Escape' && store.isPlaying) {
    store.stopAudio()
  }
}

async function assignTextFile(kind: TrackDropKind, path: string, hintSuffix = '') {
  if (store.activeTab === 'edit' && store.project && kind !== 'ja') {
    await store.importTrack(kind, path)
    return
  }
  await store.setAlignTrackFile(kind, path)
  store.activeTab = 'align'
  const fileName = path.replace(/\\/g, '/').split('/').pop() ?? path
  store.setStatus(`已将「${fileName}」载入为${TRACK_LABELS_ZH[kind]}${hintSuffix}`, 'success')
}

function openNextAmbiguousTextDialog() {
  if (pendingTextQueue.value.length > 0 && trackDropDialogRef.value && !trackDropDialogRef.value.open) {
    trackDropDialogRef.value.showModal()
  }
}

function onTrackDropDialogClose() {
  const dlg = trackDropDialogRef.value
  if (!dlg) return
  const wasHandled = dlg.returnValue === 'handled'
  dlg.returnValue = ''
  if (!wasHandled) {
    pendingTextQueue.value = []
  }
}

async function resolveTrackDrop(kind: TrackDropKind | 'skip') {
  const current = pendingTextQueue.value.shift()
  trackDropDialogRef.value?.close('handled')
  if (current && kind !== 'skip') {
    await assignTextFile(kind, current)
  }
  if (pendingTextQueue.value.length > 0) {
    openNextAmbiguousTextDialog()
  }
}

async function handleDroppedPaths(paths: string[], position?: { x: number; y: number }) {
  if (!paths.length || store.guarding || store.downloadingUpdate || document.querySelector('dialog[open]')) return
  for (const dropped of paths) {
    if (isProjectFile(dropped)) {
      await requestOpenProject(dropped)
      return
    }
  }

  if (store.alignStatus !== 'idle') {
    store.setStatus('打轴任务正在运行，请稍后再拖放新素材', 'warning')
    return
  }

  const target = store.activeTab === 'align' ? findDropTargetAt(position) : null
  if (paths.length === 1 && target) {
    const dropped = paths[0]
    if (target === 'media') {
      if (!isMediaFile(dropped)) {
        store.setStatus('该位置仅接收音视频文件（.mp4 / .mkv / .wav / .m4a 等）', 'warning')
        return
      }
      store.setAlignMedia(dropped)
      store.setStatus('已载入拖放的音视频文件', 'success')
      return
    }
    if (!isTextFile(dropped)) {
      store.setStatus('该轨道仅接收纯文本歌词文件（.txt / .lrc）', 'warning')
      return
    }
    await assignTextFile(target, dropped)
    return
  }

  const ambiguousTexts: string[] = []
  let handledAny = false
  for (const dropped of paths) {
    if (isMediaFile(dropped)) {
      store.setAlignMedia(dropped)
      store.activeTab = 'align'
      handledAny = true
    } else if (isTextFile(dropped)) {
      const inferred = inferTrackKindFromPath(dropped)
      if (inferred) {
        await assignTextFile(inferred, dropped)
        handledAny = true
      } else {
        ambiguousTexts.push(dropped)
      }
    }
  }

  if (ambiguousTexts.length === 1 && store.activeTab === 'align' && !store.alignForm.lyricsPath) {
    await assignTextFile('ja', ambiguousTexts[0], '（若为译文，下次可直接拖到对应轨道行）')
    return
  }

  if (ambiguousTexts.length > 0) {
    pendingTextQueue.value.push(...ambiguousTexts)
    openNextAmbiguousTextDialog()
    return
  }

  if (handledAny) {
    return
  }
  store.setStatus('请拖入工程文件（.lyric.json / .pjsk.json）、音视频或 .txt 歌词文件', 'warning')
}

watch(() => store.lightMode, light => document.body.classList.toggle('perf-mode', light), { immediate: true })

onMounted(async () => {
  try {
    unlistenClose = await getCurrentWindow().onCloseRequested(event => {
      event.preventDefault()
      void requestClose()
    })
  } catch {
    store.setStatus('当前环境不支持窗口关闭保护，请手动保存工程', 'warning')
  }
  if (disposed) return unlistenClose?.()
  void store.recoverUnnamed()
  window.addEventListener('pagehide', store.flushDraft)
  window.addEventListener('keydown', onKeyDown)
  if (unsavedDialogRef.value) {
    cleanupUnsavedDismiss = attachDialogLightDismiss(unsavedDialogRef.value)
  }
  if (trackDropDialogRef.value) {
    cleanupTrackDropDismiss = attachDialogLightDismiss(trackDropDialogRef.value)
  }

  void store.loadRuntime()
  updateTimerId = window.setTimeout(() => {
    if (store.alignStatus === 'idle') {
      void store.checkForUpdates(true)
    }
  }, 4000)

  try {
    unlistenAlign = await subscribeAlignEvents({
      onGpu: store.recordGpu,
      onProgress: (p) => {
        store.alignStage = p.stage
        store.alignPercent = p.percent
        store.alignElapsedSec = p.elapsedSec
      },
      onLog: (l) => {
        store.appendAlignLog(l.level, l.message)
      },
      onFinished: (res) => {
        store.handleAlignFinished(res)
        if (closeAfterStop) void requestClose()
      },
    })
  } catch {
    // Browser preview fallback
  }

  if (disposed) return unlistenAlign?.()
  try {
    unlistenDragDrop = await subscribeDragDrop((payload) => {
      if (payload.type === 'enter' || payload.type === 'over') {
        isDragOver.value = true
        store.dragHoverTarget = store.activeTab === 'align' ? findDropTargetAt(payload.position) : null
      } else if (payload.type === 'leave') {
        isDragOver.value = false
        store.dragHoverTarget = null
      } else if (payload.type === 'drop') {
        isDragOver.value = false
        store.dragHoverTarget = null
        void handleDroppedPaths(payload.paths ?? [], payload.position)
      }
    })
  } catch {
    // Browser preview fallback
  }
  if (disposed) unlistenDragDrop?.()
})

onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('pagehide', store.flushDraft)
  window.removeEventListener('keydown', onKeyDown)
  if (updateTimerId !== null) window.clearTimeout(updateTimerId)
  unlistenClose?.()
  cleanupUnsavedDismiss?.()
  cleanupTrackDropDismiss?.()
  unlistenDragDrop?.()
  unlistenAlign?.()
})
</script>

<template>
  <div class="h-screen w-screen flex flex-col bg-transparent text-[var(--fg)] overflow-hidden relative">
    <LiquidGlassDefs v-if="!store.lightMode" />

    <ModelCenter ref="models" @doctor="showDoctor = true" />
    <AboutDialog ref="about" />
    <TopToolbar
      @open-about="about?.show()"
      @open-project="requestOpenProject()"
      @open-export="showExport = true"
      @open-doctor="showDoctor = true"
      @open-update="showUpdate = true"
    />

    <AlignWorkspace
      v-if="store.activeTab === 'align'"
      @models="models?.show()"
      @open-doctor="showDoctor = true"
      @open-project="requestOpenProject()"
      @open-recent-project="(p) => requestOpenProject(p)"
    />

    <EmptyWorkbench
      v-else-if="!store.project"
      @open-project="requestOpenProject()"
      @open-recent-project="(p) => requestOpenProject(p)"
      @go-align="store.activeTab = 'align'"
    />

    <main v-else class="flex-1 min-h-0 flex flex-col gap-[var(--gap-panel)] px-[var(--space-4)] py-[var(--space-3-5)] overflow-hidden">
      <div v-if="store.project.outcome?.routing?.cuda_fallback || store.project.outcome?.routing?.cuda_skipped"
        role="status" class="rounded-[var(--radius-md)] border border-[var(--warning-border)] bg-[var(--warning-soft)] px-[var(--space-4)] py-[var(--space-3)] text-[length:var(--text-xs)] text-[var(--warning)]">
        显存不足，{{ store.project.outcome.routing.cuda_fallback ? '已改用 CPU 快速对齐，跳过完整校准和音高分析' :
          '保留原时间轴，跳过 ' + formatSkipped(store.project.outcome.routing.cuda_skipped) }}。请重点检查起唱位置。
      </div>
      <div v-if="store.reuseError && store.project.outcome" role="alert"
        class="rounded-[var(--radius-md)] border border-[var(--warning-border)] bg-[var(--warning-soft)] px-[var(--space-4)] py-[var(--space-3)] text-[length:var(--text-xs)] text-[var(--warning)]">
        {{ store.reuseError }}。当前时间轴已失效，重新打轴前无法导出。
      </div>
      <WaveformTimeline
        @open-gap-fill="showGapFill = true"
        @open-shift="showShift = true"
      />
      <SubtitleTable />
      <LineInspector />
    </main>

    <!-- 底部状态栏 -->
    <footer
      class="glass-bar border-t border-[var(--border)] px-3.5 py-1 text-[length:var(--text-xs)] min-h-[28px] flex items-center justify-between gap-3 shrink-0"
    >
      <span class="inline-flex items-center gap-2 min-w-0">
        <span
          class="h-2 w-2 rounded-full shrink-0"
          :class="{
            'bg-[var(--accent)]/60': store.statusTone === 'info',
            'bg-[var(--mint)]': store.statusTone === 'success',
            'bg-[#d4971a]': store.statusTone === 'warning',
            'bg-[var(--danger)]': store.statusTone === 'error',
          }"
          aria-hidden="true"
        />
        <span
          class="truncate font-medium"
          :class="{
            'text-[var(--fg-secondary)]': store.statusTone === 'info',
            'text-[var(--success)]': store.statusTone === 'success',
            'text-[var(--warning)]': store.statusTone === 'warning',
            'text-[var(--danger)]': store.statusTone === 'error',
          }"
        >
          {{ store.statusMessage }}
        </span>
      </span>
      <span class="text-[var(--fg-muted)] shrink-0 hidden sm:inline-flex items-center gap-2">
        <span class="inline-flex items-center gap-1">
          <kbd class="studio-kbd">Ctrl+O</kbd>
          <span>打开工程</span>
        </span>
        <span class="text-[var(--border-strong)]" aria-hidden="true">·</span>
        <span class="inline-flex items-center gap-1">
          <kbd class="studio-kbd">Ctrl+S</kbd>
          <span>保存</span>
        </span>
        <span class="text-[var(--border-strong)]" aria-hidden="true">·</span>
        <span class="inline-flex items-center gap-1">
          <kbd class="studio-kbd">Space</kbd>
          <span>试听</span>
        </span>
        <span class="text-[var(--border-strong)]" aria-hidden="true">·</span>
        <span class="inline-flex items-center gap-1">
          <kbd class="studio-kbd">Esc</kbd>
          <span>停止打轴</span>
        </span>
      </span>
    </footer>

    <!-- 非遮挡拖放提示条（不遮住下方各轨道框，方便精准投放到对应轨道） -->
    <div
      v-if="isDragOver"
      class="pointer-events-none fixed top-20 left-1/2 -translate-x-1/2 z-50"
    >
      <div class="glass-capsule rounded-full px-4 py-1.5 text-[length:var(--text-xs)] font-semibold text-white">
        {{
          store.dragHoverTarget
            ? `松开鼠标即可填入「${store.dragHoverTarget === 'media' ? '音视频文件' : TRACK_LABELS_ZH[store.dragHoverTarget]}」`
            : '拖到指定轨道行可直接填入；松开将按文件名识别或询问轨道'
        }}
      </div>
    </div>

    <!-- 无法自动判断轨道时的选择弹窗 -->
    <dialog
      ref="trackDropDialogRef"
      class="app-dialog"
      closedby="any"
      aria-labelledby="track-drop-title"
      @close="onTrackDropDialogClose"
    >
      <div class="p-[var(--pad-dialog)] space-y-[var(--space-5)]">
        <div>
          <h1 id="track-drop-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">
            选择该文本文件的所属轨道
          </h1>
          <p class="mt-1 text-[length:var(--text-sm)] text-[var(--fg-secondary)] break-all">
            未能从文件名判断「{{ pendingTextQueue[0]?.replace(/\\/g, '/').split('/').pop() }}」属于哪一轨，请选择要填入的目标：
          </p>
        </div>

        <div class="grid grid-cols-2 gap-2">
          <button
            v-if="store.activeTab === 'align' || !store.project"
            type="button"
            class="btn-tactile btn-secondary-studio min-h-[var(--control-h-lg)] rounded-[var(--radius-lg)] px-3.5 text-[length:var(--text-sm)] font-medium cursor-pointer text-left"
            @click="resolveTrackDrop('ja')"
          >
            日文歌词（主轨道）
          </button>
          <button
            type="button"
            class="btn-tactile btn-secondary-studio min-h-[var(--control-h-lg)] rounded-[var(--radius-lg)] px-3.5 text-[length:var(--text-sm)] font-medium cursor-pointer text-left"
            @click="resolveTrackDrop('romaji')"
          >
            手工罗马音
          </button>
          <button
            type="button"
            class="btn-tactile btn-secondary-studio min-h-[var(--control-h-lg)] rounded-[var(--radius-lg)] px-3.5 text-[length:var(--text-sm)] font-medium cursor-pointer text-left"
            @click="resolveTrackDrop('zh')"
          >
            中文字幕
          </button>
          <button
            type="button"
            class="btn-tactile btn-secondary-studio min-h-[var(--control-h-lg)] rounded-[var(--radius-lg)] px-3.5 text-[length:var(--text-sm)] font-medium cursor-pointer text-left"
            @click="resolveTrackDrop('en')"
          >
            英文字幕
          </button>
        </div>

        <div class="flex justify-end pt-1">
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 text-[var(--fg-secondary)] cursor-pointer"
            @click="resolveTrackDrop('skip')"
          >
            取消此次拖入
          </button>
        </div>
      </div>
    </dialog>

    <DoctorDialog :open="showDoctor" @close="showDoctor = false" @open-update="showUpdate = true" />
    <UpdateDialog :open="showUpdate" @close="showUpdate = false" />
    <GapFillDialog :open="showGapFill" @close="showGapFill = false" />
    <ShiftDialog :open="showShift" @close="showShift = false" />
    <ExportDialog :open="showExport" @close="showExport = false" />

    <!-- 未保存提醒模态框 -->
    <dialog
      ref="unsavedDialogRef"
      class="app-dialog"
      closedby="any"
      aria-labelledby="unsaved-title"
      @close="store.resolveUnsaved('cancel')"
    >
      <div class="p-[var(--pad-dialog)] space-y-[var(--space-5)]">
        <div>
          <h1 id="unsaved-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">
            当前工程有未保存的修改
          </h1>
          <p class="mt-1 text-[length:var(--text-sm)] text-[var(--fg-secondary)]">
            {{ store.pendingAction }}前，要保存当前对「{{ store.projectName }}」的时间轴与译文修改吗？
          </p>
        </div>
        <div class="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 text-[var(--fg-secondary)] cursor-pointer"
            @click="store.resolveUnsaved('discard')"
          >
            不保存，继续
          </button>
          <button
            type="button"
            autofocus
            class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 font-medium cursor-pointer"
            @click="store.resolveUnsaved('cancel')"
          >
            取消
          </button>
          <button
            type="button"
            class="btn-tactile btn-primary-glass ctrl-md rounded-full px-5 font-semibold cursor-pointer"
            @click="store.resolveUnsaved('save')"
          >
            保存并继续
          </button>
        </div>
      </div>
    </dialog>
  </div>
</template>

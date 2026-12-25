<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  AudioLines,
  Info,
  Download,
  DownloadCloud,
  FolderOpen,
  Redo2,
  Save,
  SaveAll,
  Sparkles,
  Stethoscope,
  Undo2,
} from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { onGlassPointerLeave, onGlassPointerMove } from '../utils/glassGlare'

const emit = defineEmits<{
  openProject: []
  openExport: []
  openDoctor: []
  openUpdate: []
  openAbout: []
}>()

const store = useProjectStore()

const navRef = ref<HTMLElement | null>(null)
const alignBtnRef = ref<HTMLButtonElement | null>(null)
const editBtnRef = ref<HTMLButtonElement | null>(null)
const lens = ref({ left: 0, width: 0, ready: false })

let navResizeObserver: ResizeObserver | null = null

async function updateLens() {
  await nextTick()
  const activeEl = store.activeTab === 'align' ? alignBtnRef.value : editBtnRef.value
  if (!activeEl || activeEl.offsetWidth <= 0) return
  lens.value = {
    left: activeEl.offsetLeft,
    width: activeEl.offsetWidth,
    ready: true,
  }
}

watch(
  () => [store.activeTab, store.segments.length, store.alignStatus, Boolean(store.project)],
  () => {
    void updateLens()
  },
)

onMounted(() => {
  void updateLens()
  if (typeof ResizeObserver !== 'undefined') {
    navResizeObserver = new ResizeObserver(() => {
      void updateLens()
    })
    if (navRef.value) navResizeObserver.observe(navRef.value)
    if (alignBtnRef.value) navResizeObserver.observe(alignBtnRef.value)
    if (editBtnRef.value) navResizeObserver.observe(editBtnRef.value)
  }
})

onBeforeUnmount(() => {
  navResizeObserver?.disconnect()
})
</script>

<template>
  <header
    class="glass-dock z-20 mx-3 mt-2.5 min-h-[48px] flex flex-wrap xl:flex-nowrap items-center justify-between gap-2 px-3 py-1.5 select-none shrink-0"
  >
    <div class="flex items-center gap-2 min-w-0">
      <div class="flex items-center gap-2 shrink-0">
        <div
          class="relative h-7 w-7 rounded-full border border-white/85 bg-white/75 p-0.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.95),0_4px_12px_-3px_rgba(191,63,107,0.28),0_0_0_0.5px_rgba(208,158,176,0.45)] shrink-0"
        >
          <img
            src="/brand-avatar.png"
            alt="Allegro Lyric Sync 标志"
            class="h-full w-full rounded-full object-cover"
          />
        </div>
        <span class="hidden xl:inline text-[length:var(--text-md)] font-bold tracking-[-0.015em] text-[var(--fg)]">
          Allegro Lyric Sync
        </span>
      </div>

      <!-- 主工作模式切换（带液态玻璃折射滑块） -->
      <nav
        ref="navRef"
        aria-label="工作模式"
        class="relative inline-flex items-center shrink-0 h-[var(--control-h-md)] rounded-full ring-1 ring-inset ring-white/75 bg-white/45 p-[2px] backdrop-blur-md shadow-[inset_0_1px_3px_rgba(43,33,50,0.08),0_1px_0_rgba(255,255,255,0.85)]"
      >
        <span
          v-if="lens.ready"
          aria-hidden="true"
          class="glass-lens pointer-events-none absolute top-[2px] bottom-[2px] left-0 rounded-full z-0"
          :style="{
            transform: `translateX(${lens.left}px) scaleX(${lens.width / 108})`,
          }"
        />

        <button
          ref="alignBtnRef"
          type="button"
          class="relative z-10 ctrl-sm gap-1.5 rounded-full px-2.5 font-semibold btn-tactile cursor-pointer"
          :class="
            store.activeTab === 'align'
              ? lens.ready
                ? 'text-[var(--fg-on-accent)]'
                : 'bg-[var(--accent)] text-[var(--fg-on-accent)]'
              : 'text-[var(--fg-secondary)] hover:text-[var(--fg)]'
          "
          @click="store.activeTab = 'align'"
        >
          <Sparkles class="h-3.5 w-3.5" />
          新建打轴
          <span
            v-if="store.alignStatus !== 'idle'"
            class="ml-0.5 h-2 w-2 rounded-full bg-[#ffe4ec] shadow-[0_0_6px_rgba(255,228,236,0.95)]"
            aria-label="正在运行打轴任务"
          />
        </button>

        <button
          ref="editBtnRef"
          :disabled="store.alignStatus !== 'idle'"
          type="button"
          class="relative z-10 ctrl-sm gap-1.5 rounded-full px-2.5 font-semibold btn-tactile cursor-pointer"
          :class="
            store.activeTab === 'edit'
              ? lens.ready
                ? 'text-[var(--fg-on-accent)]'
                : 'bg-[var(--accent)] text-[var(--fg-on-accent)]'
              : 'text-[var(--fg-secondary)] hover:text-[var(--fg)]'
          "
          @click="store.activeTab = 'edit'"
        >
          <AudioLines class="h-3.5 w-3.5" />
          波形与校对
          <span
            v-if="store.project"
            class="rounded-full px-1.5 py-0 text-[length:var(--text-2xs)] tabular-nums transition-colors duration-150"
            :class="
              store.activeTab === 'edit'
                ? 'bg-white/25 text-white'
                : 'bg-[var(--accent-soft)] text-[var(--accent-active)]'
            "
          >
            {{ store.segments.length }}
          </span>
        </button>
      </nav>

      <div v-if="store.project && store.activeTab === 'edit'" class="flex items-center gap-2 min-w-0">
        <span
          class="truncate max-w-[140px] 2xl:max-w-[220px] text-[length:var(--text-xs)] font-semibold text-[var(--fg-secondary)]"
          :title="store.filePath || store.projectName"
        >
          {{ store.projectName }}
        </span>
        <span
          v-if="store.dirty"
          class="inline-flex items-center gap-1.5 rounded-full bg-[var(--warning-soft)] px-2.5 py-0.5 shrink-0 text-[length:var(--text-2xs)] font-medium text-[var(--warning)] border border-[var(--warning-border)] backdrop-blur-sm"
        >
          <span class="h-1.5 w-1.5 rounded-full bg-[#d4971a]" aria-hidden="true" />
          未保存
        </span>
        <span
          v-else
          class="inline-flex items-center gap-1.5 rounded-full bg-[var(--mint-soft)] px-2.5 py-0.5 shrink-0 text-[length:var(--text-2xs)] font-medium text-[var(--success)] border border-[var(--mint-border)] backdrop-blur-sm"
        >
          <span class="h-1.5 w-1.5 rounded-full bg-[var(--mint)]" aria-hidden="true" />
          已同步
        </span>
      </div>
    </div>

    <div class="flex flex-wrap shrink-0 items-center gap-1.5">
      <button type="button" class="btn-tactile btn-secondary-studio ctrl-icon-md gap-1 2xl:w-auto 2xl:px-3 cursor-pointer"
        title="关于与许可" aria-label="关于与许可" @click="emit('openAbout')">
        <Info class="size-4" /><span class="hidden 2xl:inline">关于与许可</span>
      </button>
      <button type="button" class="btn-tactile btn-toggle-studio ctrl-md px-2.5" :aria-pressed="store.lightMode"
        title="关闭毛玻璃与折射效果" @click="store.lightMode = !store.lightMode">
        轻量渲染
      </button>
      <button
        v-if="store.availableUpdate"
        type="button"
        class="btn-tactile ctrl-md gap-1.5 rounded-full border border-[var(--mint-border)] bg-[var(--mint-soft)] backdrop-blur-md px-2.5 font-semibold text-[var(--success)] hover:bg-[#dbf2e8] shadow-[inset_0_1px_0_rgba(255,255,255,0.85)] cursor-pointer"
        @click="emit('openUpdate')"
      >
        <DownloadCloud class="h-3.5 w-3.5" />
        发现新版 v{{ store.availableUpdate.version }}
      </button>

      <button
        type="button"
        class="btn-tactile btn-secondary-studio ctrl-md gap-1.5 rounded-full px-2.5 font-medium cursor-pointer"
        @click="emit('openDoctor')"
      >
        <span
          class="h-2 w-2 rounded-full"
          :class="
            store.runtime?.ready
              ? 'bg-[var(--mint)] shadow-[0_0_0_2px_rgba(73,168,141,0.22)]'
              : 'bg-[#d4971a] shadow-[0_0_0_2px_rgba(212,151,26,0.22)]'
          "
        />
        <Stethoscope class="h-3.5 w-3.5 text-[var(--accent)]" />
        环境体检
      </button>

      <button
        type="button"
        :disabled="store.alignStatus !== 'idle'"
        class="btn-tactile btn-secondary-studio ctrl-md gap-1.5 rounded-full px-2.5 font-medium disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
        @click="emit('openProject')"
      >
        <FolderOpen class="h-4 w-4 text-[var(--accent)]" />
        打开工程
      </button>

      <template v-if="store.project && store.activeTab === 'edit'">
        <button
          type="button"
          :disabled="!store.dirty && Boolean(store.filePath)"
          class="btn-tactile btn-secondary-studio ctrl-md gap-1.5 rounded-full px-2.5 font-medium disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
          title="保存当前工程 (Ctrl+S)"
          @click="store.saveProject()"
        >
          <Save class="h-4 w-4 text-[var(--accent)]" />
          保存
        </button>

        <button
          type="button"
          class="btn-tactile btn-secondary-studio ctrl-md gap-1.5 rounded-full px-2.5 font-medium text-[var(--fg-secondary)] hover:text-[var(--fg)] cursor-pointer"
          title="另存为新工程副本"
          @click="store.saveProjectAs()"
        >
          <SaveAll class="h-4 w-4" />
          另存为
        </button>

        <div class="toolbar-divider" aria-hidden="true" />

        <button
          type="button"
          :disabled="!store.canUndo"
          class="btn-tactile btn-secondary-studio ctrl-icon-md gap-1 2xl:w-auto 2xl:px-3 font-medium disabled:opacity-40 disabled:pointer-events-none cursor-pointer"
          aria-label="撤销"
          :title="store.undoLabel ? `撤销：${store.undoLabel} (Ctrl+Z)` : '暂无可撤销操作'"
          @click="store.undo()"
        >
          <Undo2 class="h-3.5 w-3.5" />
          <span class="hidden 2xl:inline">撤销</span>
        </button>

        <button
          type="button"
          :disabled="!store.canRedo"
          class="btn-tactile btn-secondary-studio ctrl-icon-md gap-1 2xl:w-auto 2xl:px-3 font-medium disabled:opacity-40 disabled:pointer-events-none cursor-pointer"
          aria-label="重做"
          :title="store.redoLabel ? `重做：${store.redoLabel} (Ctrl+Y)` : '暂无可重做操作'"
          @click="store.redo()"
        >
          <Redo2 class="h-3.5 w-3.5" />
          <span class="hidden 2xl:inline">重做</span>
        </button>

        <button
          type="button"
          class="btn-tactile btn-primary-glass lg-glare ctrl-md gap-1.5 rounded-full px-2.5 font-semibold cursor-pointer"
          @pointermove="onGlassPointerMove"
          @pointerleave="onGlassPointerLeave"
          @click="emit('openExport')"
        >
          <Download class="h-4 w-4" />
          导出字幕
        </button>
      </template>
    </div>
  </header>
</template>

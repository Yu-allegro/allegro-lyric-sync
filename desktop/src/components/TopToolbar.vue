<script setup lang="ts">
import {
  AudioLines,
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

const emit = defineEmits<{
  openProject: []
  openExport: []
  openDoctor: []
  openUpdate: []
}>()

const store = useProjectStore()
</script>

<template>
  <header
    class="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border)] bg-[var(--bg-tint)] px-4 py-2.5 select-none"
  >
    <div class="flex flex-wrap items-center gap-3 min-w-0">
      <div class="flex items-center gap-2.5 min-w-0">
        <img
          src="/brand-avatar.png"
          alt="Allegro Lyric Sync 标志"
          class="h-8 w-8 rounded-lg border border-[var(--border)] bg-[var(--surface)] object-cover shrink-0"
        />
        <span class="text-[14.5px] font-bold tracking-tight text-[var(--fg)]">
          Allegro Lyric Sync
        </span>
      </div>

      <!-- 主工作模式切换 -->
      <nav
        aria-label="工作模式"
        class="inline-flex items-center rounded-xl border border-[var(--border-strong)] bg-[var(--surface)] p-0.5"
      >
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-[12.5px] font-semibold transition-colors cursor-pointer"
          :class="
            store.activeTab === 'align'
              ? 'bg-[var(--accent)] text-[var(--fg-on-accent)]'
              : 'text-[var(--fg-secondary)] hover:text-[var(--fg)]'
          "
          @click="store.activeTab = 'align'"
        >
          <Sparkles class="h-3.5 w-3.5" />
          新建打轴
          <span
            v-if="store.alignStatus !== 'idle'"
            class="ml-0.5 h-2 w-2 rounded-full bg-[#ff9db4]"
            aria-label="正在运行打轴任务"
          />
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-[12.5px] font-semibold transition-colors cursor-pointer"
          :class="
            store.activeTab === 'edit'
              ? 'bg-[var(--accent)] text-[var(--fg-on-accent)]'
              : 'text-[var(--fg-secondary)] hover:text-[var(--fg)]'
          "
          @click="store.activeTab = 'edit'"
        >
          <AudioLines class="h-3.5 w-3.5" />
          波形与校对
          <span
            v-if="store.project"
            class="rounded-full px-1.5 py-0 text-[11px] tabular-nums"
            :class="
              store.activeTab === 'edit'
                ? 'bg-white/20 text-white'
                : 'bg-[var(--accent-soft)] text-[var(--accent-active)]'
            "
          >
            {{ store.segments.length }}
          </span>
        </button>
      </nav>

      <div v-if="store.project && store.activeTab === 'edit'" class="flex items-center gap-2 min-w-0">
        <span
          class="truncate max-w-[220px] text-[12.5px] font-medium text-[var(--fg-secondary)]"
          :title="store.filePath || store.projectName"
        >
          {{ store.projectName }}
        </span>
        <span
          v-if="store.dirty"
          class="inline-flex items-center rounded-full bg-[var(--warning-soft)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--warning)] border border-[#ebd7a4]"
        >
          未保存
        </span>
        <span
          v-else
          class="inline-flex items-center rounded-full bg-[var(--mint-soft)] px-2 py-0.5 text-[11.5px] font-medium text-[var(--success)] border border-[#bfe6d7]"
        >
          已同步
        </span>
      </div>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <button
        v-if="store.availableUpdate"
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-[#bfe6d7] bg-[var(--mint-soft)] px-2.5 py-1.5 text-[12.5px] font-semibold text-[var(--success)] hover:bg-[#dbf2e8] transition-colors cursor-pointer"
        @click="emit('openUpdate')"
      >
        <DownloadCloud class="h-3.5 w-3.5" />
        发现新版 v{{ store.availableUpdate.version }}
      </button>

      <button
        type="button"
        class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] transition-colors cursor-pointer"
        @click="emit('openDoctor')"
      >
        <span
          class="h-2 w-2 rounded-full"
          :class="store.runtime?.ready ? 'bg-[var(--mint)]' : 'bg-[var(--warning)]'"
        />
        <Stethoscope class="h-3.5 w-3.5 text-[var(--accent)]" />
        环境体检
      </button>

      <button
        type="button"
        :disabled="store.alignStatus !== 'idle'"
        class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] hover:border-[var(--accent)] disabled:opacity-45 disabled:pointer-events-none transition-colors cursor-pointer"
        @click="emit('openProject')"
      >
        <FolderOpen class="h-4 w-4 text-[var(--accent)]" />
        打开工程
      </button>

      <template v-if="store.project && store.activeTab === 'edit'">
        <button
          type="button"
          :disabled="!store.dirty && Boolean(store.filePath)"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-3 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] hover:border-[var(--accent)] disabled:opacity-45 disabled:pointer-events-none transition-colors cursor-pointer"
          title="保存当前工程 (Ctrl+S)"
          @click="store.saveProject()"
        >
          <Save class="h-4 w-4 text-[var(--accent)]" />
          保存
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[13px] font-medium text-[var(--fg-secondary)] hover:bg-[var(--accent-soft)] hover:text-[var(--fg)] transition-colors cursor-pointer"
          title="另存为新工程副本"
          @click="store.saveProjectAs()"
        >
          <SaveAll class="h-4 w-4" />
          另存为
        </button>

        <div class="mx-0.5 h-5 w-px bg-[var(--border-strong)]" aria-hidden="true" />

        <button
          type="button"
          :disabled="!store.canUndo"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-40 disabled:pointer-events-none transition-colors cursor-pointer"
          :title="store.undoLabel ? `撤销：${store.undoLabel} (Ctrl+Z)` : '暂无可撤销操作'"
          @click="store.undo()"
        >
          <Undo2 class="h-3.5 w-3.5" />
          撤销
        </button>

        <button
          type="button"
          :disabled="!store.canRedo"
          class="inline-flex items-center gap-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] disabled:opacity-40 disabled:pointer-events-none transition-colors cursor-pointer"
          :title="store.redoLabel ? `重做：${store.redoLabel} (Ctrl+Y)` : '暂无可重做操作'"
          @click="store.redo()"
        >
          <Redo2 class="h-3.5 w-3.5" />
          重做
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg bg-[var(--accent)] px-3.5 py-1.5 text-[13px] font-semibold text-[var(--fg-on-accent)] hover:bg-[var(--accent-hover)] active:bg-[var(--accent-active)] transition-colors cursor-pointer shadow-xs"
          @click="emit('openExport')"
        >
          <Download class="h-4 w-4" />
          导出字幕
        </button>
      </template>
    </div>
  </header>
</template>

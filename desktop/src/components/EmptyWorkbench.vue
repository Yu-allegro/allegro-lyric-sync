<script setup lang="ts">
import { AudioLines, FileJson2, FolderOpen, Keyboard, Sparkles } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'
import { onGlassPointerLeave, onGlassPointerMove } from '../utils/glassGlare'

const emit = defineEmits<{
  openProject: []
  openRecentProject: [path: string]
  goAlign: []
}>()

const store = useProjectStore()
</script>

<template>
  <main class="flex-1 flex items-center justify-center p-6 sm:p-8 overflow-auto">
    <div class="relative w-full max-w-[708px]">
      <!-- 柔和光晕底座，让液态玻璃折射更显通透 -->
      <div
        aria-hidden="true"
        class="pointer-events-none absolute -inset-6 rounded-[34px] bg-[radial-gradient(circle_at_16%_18%,rgba(255,187,204,0.42),transparent_56%),radial-gradient(circle_at_86%_82%,rgba(219,106,146,0.22),transparent_56%)] blur-2xl"
      />

      <section
        class="relative studio-card studio-card-refract lg-glare rounded-[var(--radius-dialog)] p-[var(--space-6)] sm:p-[var(--space-7)]"
        @pointermove="onGlassPointerMove"
        @pointerleave="onGlassPointerLeave"
      >
        <div class="relative z-10 flex flex-col sm:flex-row sm:items-center gap-5">
          <div
            class="h-14 w-14 rounded-[var(--radius-xl)] border border-white/85 bg-[linear-gradient(145deg,rgba(255,255,255,0.88)_0%,rgba(255,214,226,0.72)_100%)] backdrop-blur-md shadow-[inset_0_2px_1px_rgba(255,255,255,0.98),inset_0_-2px_4px_rgba(191,63,107,0.16),0_10px_24px_-6px_rgba(191,63,107,0.32)] flex items-center justify-center shrink-0"
          >
            <FileJson2 class="h-7 w-7 text-[var(--accent)]" />
          </div>
          <div class="space-y-1.5">
            <h1 class="text-[length:var(--text-xl)] font-bold tracking-[-0.02em] text-[var(--fg)]">
              打开已有工程，或先新建一次 AI 打轴
            </h1>
            <p class="text-[length:var(--text-sm)] text-[var(--fg-secondary)] leading-relaxed">
              支持 <span class="font-semibold text-[var(--fg)] tabular-nums">.lyric.json</span> 与旧版
              <span class="font-semibold text-[var(--fg)] tabular-nums">.pjsk.json</span> 工程文件；打轴完成后也会自动把时间轴载入此处供微调与重导出。
            </p>
          </div>
        </div>

        <div class="relative z-10 mt-6 flex flex-wrap items-center gap-3">
          <button
            type="button"
            class="btn-tactile btn-primary-glass lg-glare h-[var(--control-h-lg)] inline-flex items-center gap-2 rounded-full px-5 text-[length:var(--text-md)] font-semibold cursor-pointer"
            @pointermove="onGlassPointerMove"
            @pointerleave="onGlassPointerLeave"
            @click="emit('openProject')"
          >
            <FolderOpen class="h-4 w-4" />
            打开工程文件…
          </button>

          <button
            type="button"
            class="btn-tactile btn-secondary-studio h-[var(--control-h-lg)] inline-flex items-center gap-2 rounded-full px-5 text-[length:var(--text-md)] font-medium cursor-pointer"
            @click="emit('goAlign')"
          >
            <Sparkles class="h-4 w-4 text-[var(--accent)]" />
            去新建 AI 打轴
          </button>
        </div>

        <div v-if="store.recentProjects.length > 0" class="relative z-10 mt-6 pt-5 border-t border-white/60 space-y-2.5">
          <div class="text-[length:var(--text-xs)] font-semibold text-[var(--fg-secondary)]">最近打开的工程</div>
          <div class="flex flex-wrap gap-1.5">
            <button
              v-for="item in store.recentProjects"
              :key="item.path"
              type="button"
              :title="item.path"
              class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 font-medium hover:text-[var(--accent-active)] cursor-pointer"
              @click="emit('openRecentProject', item.path)"
            >
              {{ item.name }}
            </button>
          </div>
        </div>

        <div class="relative z-10 mt-7 pt-6 border-t border-white/60 grid grid-cols-1 sm:grid-cols-3 gap-3 text-[length:var(--text-xs)] text-[var(--fg-secondary)]">
          <div class="rounded-[var(--radius-lg)] border border-white/75 bg-white/48 backdrop-blur-md p-[var(--pad-card-dense)] shadow-[inset_0_1px_0_rgba(255,255,255,0.88),0_2px_8px_rgba(43,33,50,0.04)] flex items-start gap-2.5">
            <span class="mt-0.5 flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--pink-soft)] border border-[#f2cad9] shrink-0">
              <AudioLines class="h-3.5 w-3.5 text-[var(--pink)]" />
            </span>
            <div>
              <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">波形试听与拖拽</div>
              <div class="mt-0.5 leading-snug">边缘拉伸调起止时间，整块拖动防重叠磁吸。</div>
            </div>
          </div>

          <div class="rounded-[var(--radius-lg)] border border-white/75 bg-white/48 backdrop-blur-md p-[var(--pad-card-dense)] shadow-[inset_0_1px_0_rgba(255,255,255,0.88),0_2px_8px_rgba(43,33,50,0.04)] flex items-start gap-2.5">
            <span class="mt-0.5 flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--mint-soft)] border border-[var(--mint-border)] shrink-0">
              <Sparkles class="h-3.5 w-3.5 text-[var(--mint)]" />
            </span>
            <div>
              <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">多选一键填补空隙</div>
              <div class="mt-0.5 leading-snug">列表多选或波形框选，接平句间空隙不误伤间奏。</div>
            </div>
          </div>

          <div class="rounded-[var(--radius-lg)] border border-white/75 bg-white/48 backdrop-blur-md p-[var(--pad-card-dense)] shadow-[inset_0_1px_0_rgba(255,255,255,0.88),0_2px_8px_rgba(43,33,50,0.04)] flex items-start gap-2.5">
            <span class="mt-0.5 flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] bg-[var(--accent-soft)] border border-[var(--accent-border)] shrink-0">
              <Keyboard class="h-3.5 w-3.5 text-[var(--accent)]" />
            </span>
            <div>
              <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">全键盘快速精修</div>
              <div class="mt-0.5 leading-snug">
                <kbd class="studio-kbd">Space</kbd> 试听本句，
                <span class="whitespace-nowrap"><kbd class="studio-kbd">[</kbd> / <kbd class="studio-kbd">]</kbd></span> 对齐指针，
                <kbd class="studio-kbd">Ctrl+Z</kbd> 随时撤销。
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  </main>
</template>

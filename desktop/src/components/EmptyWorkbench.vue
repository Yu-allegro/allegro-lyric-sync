<script setup lang="ts">
import { AudioLines, FileJson2, FolderOpen, Keyboard, Sparkles } from 'lucide-vue-next'
import { useProjectStore } from '../stores/project'

const emit = defineEmits<{
  openProject: []
  openRecentProject: [path: string]
  goAlign: []
}>()

const store = useProjectStore()
</script>

<template>
  <main class="flex-1 flex items-center justify-center p-8 overflow-auto">
    <section
      class="w-full max-w-[680px] rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--surface)] p-8 shadow-sm"
    >
      <div class="flex flex-col sm:flex-row sm:items-center gap-5">
        <div
          class="h-14 w-14 rounded-2xl bg-[var(--accent-soft)] border border-[#dccff6] flex items-center justify-center shrink-0"
        >
          <FileJson2 class="h-7 w-7 text-[var(--accent)]" />
        </div>
        <div class="space-y-1.5">
          <h1 class="text-[20px] font-bold tracking-tight text-[var(--fg)]">
            打开已有工程，或先新建一次 AI 打轴
          </h1>
          <p class="text-[13.5px] text-[var(--fg-secondary)] leading-relaxed">
            支持 <span class="font-medium text-[var(--fg)]">.lyric.json</span> 与旧版
            <span class="font-medium text-[var(--fg)]">.pjsk.json</span> 工程文件；打轴完成后也会自动把时间轴载入此处供微调与重导出。
          </p>
        </div>
      </div>

      <div class="mt-6 flex flex-wrap items-center gap-3">
        <button
          type="button"
          class="inline-flex items-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-2.5 text-[14px] font-semibold text-[var(--fg-on-accent)] hover:bg-[var(--accent-hover)] active:bg-[var(--accent-active)] transition-colors cursor-pointer"
          @click="emit('openProject')"
        >
          <FolderOpen class="h-4 w-4" />
          打开工程文件…
        </button>

        <button
          type="button"
          class="inline-flex items-center gap-2 rounded-xl border border-[var(--border-strong)] bg-[var(--surface)] px-4 py-2.5 text-[13.5px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] transition-colors cursor-pointer"
          @click="emit('goAlign')"
        >
          <Sparkles class="h-4 w-4 text-[var(--accent)]" />
          去新建 AI 打轴
        </button>
      </div>

      <div v-if="store.recentProjects.length > 0" class="mt-5 pt-4 border-t border-[var(--border)] space-y-2">
        <div class="text-[12px] font-semibold text-[var(--fg-secondary)]">最近打开的工程</div>
        <div class="flex flex-wrap gap-1.5">
          <button
            v-for="item in store.recentProjects"
            :key="item.path"
            type="button"
            :title="item.path"
            class="rounded-lg border border-[var(--border)] bg-[var(--surface-alt)] px-2.5 py-1 text-[12px] font-medium text-[var(--fg)] hover:border-[var(--accent)] hover:bg-[var(--accent-soft)] cursor-pointer"
            @click="emit('openRecentProject', item.path)"
          >
            {{ item.name }}
          </button>
        </div>
      </div>

      <div class="mt-7 pt-6 border-t border-[var(--border)] grid grid-cols-1 sm:grid-cols-3 gap-4 text-[12.5px] text-[var(--fg-secondary)]">
        <div class="flex items-start gap-2.5">
          <AudioLines class="h-4 w-4 text-[var(--pink)] mt-0.5 shrink-0" />
          <div>
            <div class="font-semibold text-[var(--fg)]">波形试听与拖拽</div>
            <div class="mt-0.5 leading-snug">边缘拉伸调起止时间，整块拖动防重叠磁吸。</div>
          </div>
        </div>
        <div class="flex items-start gap-2.5">
          <Sparkles class="h-4 w-4 text-[var(--mint)] mt-0.5 shrink-0" />
          <div>
            <div class="font-semibold text-[var(--fg)]">多选一键填补空隙</div>
            <div class="mt-0.5 leading-snug">列表多选或波形框选，接平句间空隙不误伤间奏。</div>
          </div>
        </div>
        <div class="flex items-start gap-2.5">
          <Keyboard class="h-4 w-4 text-[var(--accent)] mt-0.5 shrink-0" />
          <div>
            <div class="font-semibold text-[var(--fg)]">全键盘快速精修</div>
            <div class="mt-0.5 leading-snug">Space 试听本句，[ / ] 对齐指针，Ctrl+Z 随时撤销。</div>
          </div>
        </div>
      </div>
    </section>
  </main>
</template>

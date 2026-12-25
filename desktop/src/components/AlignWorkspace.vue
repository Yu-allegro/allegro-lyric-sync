<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileAudio,
  FileText,
  FolderOpen,
  Play,
  ShieldAlert,
  ShieldCheck,
  Square,
  X,
} from 'lucide-vue-next'
import {
  pickExportDirectory,
  pickMediaFile,
  pickTrackTextFile,
} from '../api/bridge'
import { useProjectStore } from '../stores/project'
import {
  FORMAT_OPTIONS,
  TRACK_OPTIONS,
  type AlignDepth,
  type ExportFormatKey,
  type TrackKey,
} from '../types/project'
import { formatElapsedSeconds } from '../utils/alignValidation'
import { onGlassPointerLeave, onGlassPointerMove } from '../utils/glassGlare'

const emit = defineEmits<{
  models: []
  openDoctor: []
  openProject: []
  openRecentProject: [path: string]
}>()

const store = useProjectStore()

const firstSetup = ref(false)
try {
  firstSetup.value = !localStorage.getItem('allegro.setup.dismissed')
} catch { /* Storage may be unavailable. */ }

function dismissSetup() {
  firstSetup.value = false
  try { localStorage.setItem('allegro.setup.dismissed', '1') } catch { /* Session only. */ }
}

const logsExpanded = ref(false)
const logScrollRef = ref<HTMLDivElement | null>(null)

const depthOptions: Array<{ value: AlignDepth; title: string; desc: string }> = [
  { value: 'heavy', title: '完整深度（推荐）', desc: '分离人声 + OWSM 锚点 + 两遍音节细化' },
  { value: 'auto', title: '自动路由', desc: '符合 MMS 条件时直接完整对齐，否则先快速初判' },
  { value: 'fast', title: '快速预览', desc: '不分离人声，适合快速试看节奏' },
]

const mmsUnavailable = computed(() => {
  if (!store.runtime) return '正在检测模型…'
  if (store.runtime.mmsStatus === 'disabled') return '环境配置已关闭 MMS'
  if (store.runtime.mmsStatus !== 'ready') return '未找到完整的 MMS 权重，请在「模型管理与向导」中检查或下载'
  return store.alignForm.depth === 'fast' ? '快速预览不使用 MMS' : ''
})

const trackOrder = ref<TrackKey[]>(['ja', 'romaji', 'zh', 'en'])
const enabledTracks = computed(() => {
  const map: Record<string, TrackKey> = { 日: 'ja', 罗: 'romaji', 中: 'zh', 英: 'en' }
  const out = new Set<TrackKey>()
  for (const ch of store.alignForm.tracks) {
    if (map[ch]) out.add(map[ch])
  }
  return out
})

function toggleTrack(key: TrackKey) {
  const charMap: Record<TrackKey, string> = { ja: '日', romaji: '罗', zh: '中', en: '英' }
  const next = new Set(enabledTracks.value)
  if (next.has(key)) {
    if (next.size <= 1) return
    next.delete(key)
  } else {
    next.add(key)
  }
  store.alignForm.tracks = trackOrder.value
    .filter((k) => next.has(k))
    .map((k) => charMap[k])
    .join('')
}

function toggleFormat(fmt: ExportFormatKey) {
  const list = store.alignForm.formats
  const idx = list.indexOf(fmt)
  if (idx >= 0) {
    if (list.length <= 1) return
    list.splice(idx, 1)
  } else {
    list.push(fmt)
  }
}

async function browseMedia() {
  const path = await pickMediaFile()
  if (path) store.setAlignMedia(path)
}

async function browseTrack(kind: 'ja' | 'romaji' | 'zh' | 'en', label: string) {
  const path = await pickTrackTextFile(label)
  if (path) await store.setAlignTrackFile(kind, path)
}

async function browseOutdir() {
  const dir = await pickExportDirectory(store.alignForm.outdir || undefined)
  if (dir) store.alignForm.outdir = dir
}

const isRunning = computed(() => store.alignStatus !== 'idle')
const defaultOutdirHint = computed(() => {
  const media = store.alignForm.mediaPath.trim()
  if (!media) return '默认与音视频放在同一文件夹'
  return `默认：${media.replace(/[\\/][^\\/]+$/, '')}`
})

watch(
  () => store.alignError,
  (err) => {
    if (err) logsExpanded.value = true
  },
)

watch(
  () => store.alignLogs.length,
  async () => {
    if (!logsExpanded.value) return
    await nextTick()
    if (logScrollRef.value) {
      logScrollRef.value.scrollTop = logScrollRef.value.scrollHeight
    }
  },
)
</script>

<template>
  <main class="flex-1 min-h-0 overflow-auto p-4">
    <div class="mx-auto max-w-[1160px] flex flex-col gap-4">
      <!-- 运行环境状态条（通透染色玻璃条） -->
      <div
        class="lg-rim flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-lg)] border px-4 py-2.5 backdrop-blur-md shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_8px_22px_-12px_rgba(43,33,50,0.14)]"
        :class="
          store.runtime?.ready
            ? 'border-white/75 bg-[var(--surface-mint)]'
            : 'border-white/75 bg-[var(--warning-soft)]'
        "
      >
        <div class="flex items-center gap-2.5 min-w-0">
          <ShieldCheck
            v-if="store.runtime?.ready"
            class="size-[var(--space-5)] text-[var(--success)] shrink-0"
          />
          <ShieldAlert
            v-else
            class="size-[var(--space-5)] text-[var(--warning)] shrink-0"
          />
          <div class="min-w-0 text-[length:var(--text-sm)]">
            <span
              class="font-semibold"
              :class="store.runtime?.ready ? 'text-[var(--success)]' : 'text-[var(--warning)]'"
            >
              {{ store.runtime?.ready ? '基础路径已识别' : '需要检查 Python 推理环境' }}
            </span>
            <span class="ml-2 text-[var(--fg-secondary)] truncate">
              {{
                store.runtime?.pythonPath
                  ? `当前解释器：${store.runtime.pythonPath}`
                  : '未检测到可用 Python 推理环境'
              }}
            </span>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-[var(--space-3)] shrink-0">
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 font-medium cursor-pointer"
            @click="emit('openDoctor')"
          >
            环境体检与路径设置…
          </button>
          <button
            type="button"
            class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 font-medium cursor-pointer"
            :disabled="isRunning"
            @click="emit('models')"
          >
            模型管理与向导
          </button>
        </div>
      </div>

      <div v-if="!isRunning && firstSetup && !store.modelReport" class="flex gap-3 items-center rounded-[var(--radius-lg)] border border-white/75 bg-white/72 backdrop-blur-md px-[var(--space-5)] py-[var(--space-3-5)] text-[length:var(--text-sm)]">
        <div class="grow">
          <strong>首次使用</strong>　先检查 Python、显卡与模型，再选择打轴模式。已有工程可直接打开校对。
        </div>
        <button class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 font-medium cursor-pointer shrink-0" @click="emit('models')">开始设置</button>
        <button class="btn-tactile ctrl-sm w-[var(--control-h-sm)] rounded-full text-[var(--fg-muted)] hover:bg-white/80 hover:text-[var(--fg)] cursor-pointer shrink-0" aria-label="隐藏首次设置提示" @click="dismissSetup"><X class="size-4" /></button>
      </div>
      <div v-else-if="!isRunning && store.modelReport" class="px-2 text-[length:var(--text-sm)]" role="status">
        上次检测 · {{ store.modelReport.gpu || '未检出 CUDA' }} ·
        {{ !store.modelReport.fast ? '基础资源不完整，请检查模型管理' : store.modelReport.heavy ?
          '快速与完整模式资源已检测到' : '完整模式缺少资源，建议使用快速预览' }}
      </div>

      <!-- 主双栏表单 -->
      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <!-- 左栏：素材与歌词 -->
        <section class="studio-card studio-card-refract p-[var(--pad-card)] flex flex-col gap-[var(--space-4)]">
          <div>
            <div class="flex items-center gap-2">
              <span
                class="inline-flex h-[var(--space-6)] items-center rounded-full bg-[var(--accent-soft)] border border-white/80 px-2 text-[length:var(--text-2xs)] font-bold text-[var(--accent-active)] tabular-nums shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
              >
                01
              </span>
              <h1 class="text-[length:var(--text-lg)] font-bold tracking-[-0.01em] text-[var(--fg)]">素材与歌词</h1>
            </div>
            <p class="text-[length:var(--text-sm)] text-[var(--fg-secondary)] mt-1">
              支持直接把视频、音频或歌词文件拖入窗口。译文轨道需与日文歌词逐行对应。
            </p>
          </div>

          <!-- 音视频 -->
          <div
            data-drop-target="media"
            class="space-y-1 rounded-[var(--radius-lg)] border p-2.5 -mx-2.5 transition-colors duration-150"
            :class="
              store.dragHoverTarget === 'media'
                ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                : 'border-transparent'
            "
          >
            <div class="flex items-center justify-between gap-2">
              <label class="block text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">
                音视频文件 <span class="text-[var(--pink)]">*</span>
              </label>
              <span
                v-if="store.dragHoverTarget === 'media'"
                class="text-[length:var(--text-xs)] font-semibold text-[var(--accent-active)]"
              >
                松开填入音视频
              </span>
            </div>
            <div class="flex items-center gap-2">
              <div class="relative flex-1 min-w-0">
                <FileAudio class="h-4 w-4 text-[var(--fg-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  v-model="store.alignForm.mediaPath"
                  type="text"
                  :disabled="isRunning"
                  placeholder="选择或拖入 .mp4 / .mkv / .wav / .m4a…"
                  aria-label="音视频文件路径"
                  class="studio-input w-full h-[var(--control-h-md)] rounded-[var(--radius-md)] pl-[var(--space-7)] pr-3 text-[length:var(--text-sm)] disabled:opacity-60"
                />
              </div>
              <button
                type="button"
                :disabled="isRunning"
                class="btn-tactile btn-secondary-studio ctrl-md gap-1 rounded-full px-3.5 font-medium disabled:opacity-45 cursor-pointer shrink-0"
                @click="browseMedia"
              >
                <FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" />
                浏览…
              </button>
            </div>
          </div>

          <!-- 日文主歌词 -->
          <div
            data-drop-target="ja"
            class="space-y-1 rounded-[var(--radius-lg)] border p-2.5 -mx-2.5 transition-colors duration-150"
            :class="
              store.dragHoverTarget === 'ja'
                ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                : 'border-transparent'
            "
          >
            <div class="flex items-center justify-between gap-2">
              <label class="block text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">
                日文歌词文件（主对齐轨道） <span class="text-[var(--pink)]">*</span>
              </label>
              <span
                v-if="store.dragHoverTarget === 'ja'"
                class="text-[length:var(--text-xs)] font-semibold text-[var(--accent-active)]"
              >
                松开设为日文歌词
              </span>
            </div>
            <div class="flex items-center gap-2">
              <div class="relative flex-1 min-w-0">
                <FileText class="h-4 w-4 text-[var(--fg-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  :value="store.alignForm.lyricsPath"
                  type="text"
                  readonly
                  placeholder="选择日文歌词 .txt（一行一句，与演唱顺序一致）"
                  aria-label="日文歌词文件路径"
                  class="studio-input w-full h-[var(--control-h-md)] rounded-[var(--radius-md)] pl-[var(--space-7)] pr-3 text-[length:var(--text-sm)]"
                />
              </div>
              <button
                type="button"
                :disabled="isRunning"
                class="btn-tactile btn-secondary-studio ctrl-md gap-1 rounded-full px-3.5 font-medium disabled:opacity-45 cursor-pointer shrink-0"
                @click="browseTrack('ja', '日文歌词')"
              >
                选择…
              </button>
            </div>
            <p v-if="store.alignForm.lyricsError" class="text-[length:var(--text-xs)] text-[var(--danger)] font-medium">
              {{ store.alignForm.lyricsError }}
            </p>
            <div
              v-else-if="store.alignForm.lyricsCount > 0"
              class="flex flex-wrap items-center gap-2 text-[length:var(--text-xs)] text-[var(--success)]"
            >
              <span class="inline-flex items-center gap-1 font-medium tabular-nums">
                <CheckCircle2 class="h-3.5 w-3.5" />
                已读取 {{ store.alignForm.lyricsCount }} 行
              </span>
              <span v-if="store.alignForm.lyricsSample.length" class="text-[var(--fg-muted)] truncate">
                首句：{{ store.alignForm.lyricsSample[0] }}
              </span>
            </div>
          </div>

          <!-- 可选人工轨道 -->
          <div class="pt-3 border-t border-white/60 space-y-2">
            <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">
              可选人工译文与读音轨道（逐行覆盖输出）
            </div>

            <div
              v-for="item in [
                {
                  key: 'romaji' as const,
                  label: '手工罗马音',
                  path: store.alignForm.romajiPath,
                  count: store.alignForm.romajiCount,
                  err: store.alignValidation.trackErrors.romaji,
                },
                {
                  key: 'zh' as const,
                  label: '中文字幕',
                  path: store.alignForm.zhPath,
                  count: store.alignForm.zhCount,
                  err: store.alignValidation.trackErrors.zh,
                },
                {
                  key: 'en' as const,
                  label: '英文字幕',
                  path: store.alignForm.enPath,
                  count: store.alignForm.enCount,
                  err: store.alignValidation.trackErrors.en,
                },
              ]"
              :key="item.key"
              :data-drop-target="item.key"
              class="space-y-1 rounded-[var(--radius-lg)] border px-2.5 py-1.5 -mx-2.5 transition-colors duration-150"
              :class="
                store.dragHoverTarget === item.key
                  ? 'border-[var(--accent)] bg-[var(--accent-soft)]'
                  : 'border-transparent'
              "
            >
              <div class="flex items-center gap-2">
                <span class="w-20 text-[length:var(--text-sm)] font-medium text-[var(--fg-secondary)] shrink-0">
                  {{ item.label }}
                </span>
                <input
                  :value="item.path"
                  type="text"
                  readonly
                  placeholder="未选（可留空）"
                  :aria-label="`${item.label}文件路径`"
                  class="studio-input flex-1 min-w-0 h-[var(--control-h-sm)] rounded-[var(--radius-md)] px-2.5 text-[length:var(--text-sm)]"
                />
                <button
                  type="button"
                  :disabled="isRunning"
                  class="btn-tactile btn-secondary-studio ctrl-sm rounded-full px-3 font-medium disabled:opacity-45 cursor-pointer shrink-0"
                  @click="browseTrack(item.key, item.label)"
                >
                  选择…
                </button>
                <button
                  v-if="item.path"
                  type="button"
                  :disabled="isRunning"
                  :aria-label="`清除${item.label}`"
                  class="btn-tactile btn-secondary-studio ctrl-sm w-[var(--control-h-sm)] rounded-full shrink-0 text-[var(--fg-muted)] hover:text-[var(--danger)] hover:bg-[var(--danger-soft)] disabled:opacity-45 cursor-pointer"
                  @click="store.setAlignTrackFile(item.key, '')"
                >
                  <X class="h-3.5 w-3.5" />
                </button>
                <span
                  v-if="store.dragHoverTarget === item.key"
                  class="text-[length:var(--text-xs)] font-semibold text-[var(--accent-active)] shrink-0"
                >
                  松开填入
                </span>
              </div>
              <p v-if="item.err" class="pl-22 text-[length:var(--text-xs)] text-[var(--danger)] font-medium">
                {{ item.err }}
              </p>
              <p
                v-else-if="item.path && item.count !== null"
                class="pl-22 text-[length:var(--text-xs)] text-[var(--success)] tabular-nums"
              >
                已核对 {{ item.count }} 行，与日文歌词一致
              </p>
            </div>
          </div>
        </section>

        <!-- 右栏：对齐路线与输出 -->
        <section class="studio-card studio-card-refract p-[var(--pad-card)] flex flex-col gap-[var(--space-4)]">
          <div>
            <div class="flex items-center gap-2">
              <span
                class="inline-flex h-[var(--space-6)] items-center rounded-full bg-[var(--accent-soft)] border border-white/80 px-2 text-[length:var(--text-2xs)] font-bold text-[var(--accent-active)] tabular-nums shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
              >
                02
              </span>
              <h2 class="text-[length:var(--text-lg)] font-bold tracking-[-0.01em] text-[var(--fg)]">对齐路线与导出设置</h2>
            </div>
            <p class="text-[length:var(--text-sm)] text-[var(--fg-secondary)] mt-1">
              每次推理在独立子进程执行，结束自动回收全部显存与内存。
            </p>
          </div>

          <!-- 对齐深度 -->
          <div class="space-y-1.5">
            <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">对齐深度</div>
            <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <label
                v-for="opt in depthOptions"
                :key="opt.value"
                class="btn-tactile rounded-[var(--radius-lg)] border border-white/75 bg-white/52 backdrop-blur-md px-3 py-2.5 cursor-pointer shadow-[inset_0_1px_0_rgba(255,255,255,0.85),0_2px_6px_rgba(48,26,36,0.04)] hover:bg-white/72 has-[:checked]:border-[var(--accent-border)] has-[:checked]:bg-[var(--accent-soft)] has-[:checked]:shadow-[inset_0_1.5px_0_rgba(255,255,255,0.9),0_6px_16px_-4px_rgba(191,63,107,0.28)]"
                :class="{ 'opacity-60 pointer-events-none': isRunning }"
              >
                <div class="flex items-center gap-1.5">
                  <input
                    v-model="store.alignForm.depth"
                    type="radio"
                    :value="opt.value"
                    :disabled="isRunning"
                    class="accent-[var(--accent)]"
                  />
                  <span class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">{{ opt.title }}</span>
                </div>
                <p class="mt-1 text-[length:var(--text-xs)] text-[var(--fg-secondary)] leading-snug">
                  {{ opt.desc }}
                </p>
              </label>
            </div>
          </div>

          <!-- 增强选项 -->
          <div class="lg-well flex flex-col gap-2 rounded-[var(--radius-lg)] px-[var(--space-4)] py-2.5 text-[length:var(--text-sm)]">
            <label class="flex items-center gap-2 cursor-pointer">
              <input
                v-model="store.alignForm.qwenRescue"
                type="checkbox"
                :disabled="isRunning"
                class="accent-[var(--accent)]"
              />
              <span class="font-medium text-[var(--fg)]">低置信行自动启用 Qwen3 兜底对齐</span>
              <span class="text-[var(--fg-muted)]">（推荐开启，无模型时自动跳过）</span>
            </label>
            <label class="flex flex-wrap items-center gap-x-2 gap-y-1"
              :class="mmsUnavailable || isRunning ? 'cursor-not-allowed text-[var(--fg-muted)]' : 'cursor-pointer'">
              <input
                type="checkbox"
                :checked="!mmsUnavailable && store.alignForm.mmsEnabled"
                :disabled="isRunning || !!mmsUnavailable"
                class="accent-[var(--accent)]"
                @change="store.alignForm.mmsEnabled = ($event.target as HTMLInputElement).checked"
              />
              <span class="font-medium">MMS 日文歌唱时间校准</span>
              <span class="text-[var(--fg-muted)]">{{ mmsUnavailable || '已检测到模型 · 适用于含假名的歌词，需 CUDA' }}</span>
            </label>
            <label class="flex items-center gap-2 cursor-pointer">
              <input
                v-model="store.alignForm.spectralSnap"
                type="checkbox"
                :disabled="isRunning"
                class="accent-[var(--accent)]"
              />
              <span class="font-medium text-[var(--fg)]">字级声谱吸附后处理（实验性）</span>
              <span class="text-[var(--fg-muted)]">（微调逐字边界）</span>
            </label>
          </div>

          <!-- 导出轨道与格式 -->
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div class="space-y-1.5">
              <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">输出轨道</div>
              <div class="flex flex-wrap gap-1.5">
                <button
                  v-for="t in TRACK_OPTIONS"
                  :key="t.key"
                  type="button"
                  :disabled="isRunning"
                  class="btn-tactile btn-toggle-studio ctrl-sm font-medium"
                  :aria-pressed="enabledTracks.has(t.key)"
                  @click="toggleTrack(t.key)"
                >
                  {{ t.label }}
                </button>
              </div>
            </div>

            <div class="space-y-1.5">
              <div class="text-[length:var(--text-sm)] font-semibold text-[var(--fg)]">输出格式</div>
              <div class="flex flex-wrap gap-1.5">
                <button
                  v-for="fmt in FORMAT_OPTIONS"
                  :key="fmt.key"
                  type="button"
                  :disabled="isRunning"
                  class="btn-tactile btn-toggle-studio ctrl-sm font-medium"
                  :aria-pressed="store.alignForm.formats.includes(fmt.key)"
                  @click="toggleFormat(fmt.key)"
                >
                  {{ fmt.label }}
                </button>
              </div>
            </div>
          </div>

          <!-- 导出目录与开关 -->
          <div class="space-y-2">
            <div class="flex items-center gap-2">
              <input
                v-model="store.alignForm.outdir"
                type="text"
                :disabled="isRunning"
                :placeholder="defaultOutdirHint"
                aria-label="打轴完成后字幕输出目录"
                class="studio-input flex-1 min-w-0 h-[var(--control-h-md)] rounded-[var(--radius-md)] px-3 text-[length:var(--text-sm)] disabled:opacity-60"
              />
              <button
                type="button"
                :disabled="isRunning"
                class="btn-tactile btn-secondary-studio ctrl-md gap-1 rounded-full px-3.5 font-medium disabled:opacity-45 cursor-pointer shrink-0"
                @click="browseOutdir"
              >
                目录…
              </button>
            </div>

            <div class="flex flex-wrap items-center gap-4 text-[length:var(--text-sm)]">
              <label class="flex items-center gap-1.5 cursor-pointer">
                <input
                  v-model="store.alignForm.autoExport"
                  type="checkbox"
                  :disabled="isRunning"
                  class="accent-[var(--accent)]"
                />
                <span>打轴完成后自动导出字幕</span>
              </label>
              <label
                class="flex items-center gap-1.5 cursor-pointer"
                :class="{ 'opacity-45 pointer-events-none': !store.alignForm.autoExport }"
              >
                <input
                  v-model="store.alignForm.openWhenDone"
                  type="checkbox"
                  :disabled="isRunning || !store.alignForm.autoExport"
                  class="accent-[var(--accent)]"
                />
                <span>导出后打开文件夹</span>
              </label>
            </div>
          </div>
        </section>
      </div>

      <!-- 操作、进度条与烟熏暗色液态玻璃推理日志 -->
      <section class="studio-card studio-card-refract p-[var(--pad-card)] flex flex-col gap-3">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex flex-wrap items-center gap-2.5">
            <span
              class="inline-flex h-[var(--space-6)] items-center rounded-full bg-[var(--accent-soft)] border border-white/80 px-2 text-[length:var(--text-2xs)] font-bold text-[var(--accent-active)] tabular-nums shadow-[inset_0_1px_0_rgba(255,255,255,0.8)]"
            >
              03
            </span>

            <button
              v-if="!isRunning"
              type="button"
              :disabled="!store.alignValidation.canStart"
              class="btn-tactile btn-primary-glass lg-glare inline-flex items-center gap-2 rounded-full h-[var(--control-h-lg)] px-5 text-[length:var(--text-md)] font-semibold disabled:opacity-45 disabled:pointer-events-none cursor-pointer"
              @pointermove="onGlassPointerMove"
              @pointerleave="onGlassPointerLeave"
              @click="store.startAlignment()"
            >
              <Play class="h-4 w-4 fill-current" />
              开始 AI 打轴
            </button>

            <button
              v-else
              type="button"
              class="btn-tactile inline-flex items-center gap-2 rounded-full border h-[var(--control-h-lg)] px-5 text-[length:var(--text-md)] font-semibold backdrop-blur-md cursor-pointer"
              :class="
                store.alignStatus === 'stopping'
                  ? 'border-white/40 bg-[var(--danger)] text-white hover:opacity-90 shadow-sm'
                  : 'border-[var(--danger-border)] bg-[var(--danger-soft)] text-[var(--danger)] hover:bg-[#f9dce4]'
              "
              @click="store.requestStopAlignment()"
            >
              <Square class="h-3.5 w-3.5 fill-current" />
              {{
                store.alignStatus === 'stopping'
                  ? '再次点击立即强行终止'
                  : '安全停止（当前阶段结束后释放显存）'
              }}
            </button>

            <span
              v-if="!isRunning && store.alignValidation.blockingReason"
              class="text-[length:var(--text-sm)] text-[var(--fg-secondary)]"
            >
              {{ store.alignValidation.blockingReason }}
            </span>

            <span
              v-else-if="isRunning"
              class="text-[length:var(--text-sm)] font-medium text-[var(--accent-active)]"
            >
              {{ store.alignStage || '正在初始化…' }}
            </span>
          </div>

          <div class="flex items-center gap-3 text-[length:var(--text-sm)]">
            <span
              v-if="isRunning || store.alignPercent > 0"
              class="rounded-full bg-white/60 border border-white/80 px-2.5 py-0.5 tabular-nums font-semibold text-[var(--fg-secondary)]"
            >
              {{ store.alignPercent }}% · 已用时 {{ formatElapsedSeconds(store.alignElapsedSec) }}
            </span>
            <button
              type="button"
              class="text-[length:var(--text-sm)] font-medium text-[var(--accent)] hover:underline underline-offset-4 cursor-pointer"
              @click="emit('openProject')"
            >
              已有工程文件？点此打开或拖入
            </button>
          </div>
        </div>

        <div v-if="store.gpuUsage" class="flex items-center gap-3 text-xs tabular-nums"
          title="NVIDIA GPU 0 全卡显存，含其他应用及子进程。每秒采样，峰值可能低于瞬时峰值。">
          <span>GPU 0 · {{ isRunning ? '整卡显存' : '任务末次采样' }}</span>
          <meter class="w-28" min="0" :max="store.gpuUsage.total" :high="store.gpuUsage.total * 0.9"
            :optimum="0" :value="store.gpuUsage.used" aria-label="整卡显存占用" />
          <span :class="{ 'text-rose-700 font-bold': store.gpuUsage.used >= store.gpuUsage.total * 0.9 }">
            {{ store.gpuUsage.used }} / {{ store.gpuUsage.total }} MiB · 采样峰值 {{ store.gpuUsage.peak }} MiB
          </span>
        </div>
        <!-- 进度条 -->
        <div
          v-if="isRunning || store.alignPercent > 0"
          role="progressbar" aria-label="打轴阶段进度" :aria-valuenow="store.alignPercent"
          class="h-2.5 w-full rounded-full bg-white/55 overflow-hidden border border-white/80 shadow-[inset_0_1px_2px_rgba(43,33,50,0.08)]"
        >
          <div
            class="h-full rounded-full bg-[linear-gradient(90deg,var(--accent)_0%,#ff9eb9_100%)] transition-[width] duration-300 ease-out"
            :class="{ 'progress-shimmer': isRunning }"
            :style="{ width: `${Math.max(2, store.alignPercent)}%` }"
          />
        </div>

        <!-- 失败提示 -->
        <div
          v-if="store.alignError"
          class="flex items-start gap-2 rounded-[var(--radius-lg)] border border-[var(--danger-border)] bg-[var(--danger-soft)] backdrop-blur-md px-[var(--space-4)] py-2 text-[length:var(--text-sm)] text-[var(--danger)]"
        >
          <AlertTriangle class="h-4 w-4 mt-0.5 shrink-0" />
          <span class="break-all">{{ store.alignError }}</span>
        </div>

        <!-- 烟熏暗玫瑰液态玻璃推理日志抽屉 -->
        <div class="rounded-[var(--radius-lg)] border border-white/15 overflow-hidden bg-[#2a1922]/88 backdrop-blur-xl text-[#fbf0f4] shadow-[inset_0_1px_0_rgba(255,255,255,0.14),0_8px_22px_-8px_rgba(40,18,28,0.34)]">
          <button
            type="button"
            class="w-full flex items-center justify-between px-[var(--space-4)] py-2 text-[length:var(--text-sm)] font-medium hover:bg-white/8 transition-colors cursor-pointer"
            @click="logsExpanded = !logsExpanded"
          >
            <span class="flex items-center gap-2">
              <span
                class="h-2 w-2 rounded-full"
                :class="isRunning ? 'bg-[#ffbbcc] shadow-[0_0_6px_rgba(255,187,204,0.9)]' : 'bg-[#a88997]'"
                aria-hidden="true"
              />
              <span>推理日志</span>
              <span class="text-[#d4bcc7] text-[length:var(--text-xs)] tabular-nums">
                ({{ store.alignLogs.length }} 条)
              </span>
            </span>
            <ChevronUp v-if="logsExpanded" class="h-4 w-4 text-[#d4bcc7]" />
            <ChevronDown v-else class="h-4 w-4 text-[#d4bcc7]" />
          </button>

          <div
            v-show="logsExpanded"
            ref="logScrollRef"
            class="max-h-56 overflow-auto border-t border-white/12 bg-[#201219]/65 px-[var(--space-4)] py-2.5 text-[length:var(--text-xs)] leading-relaxed tabular-nums space-y-0.5"
          >
            <div v-if="!store.alignLogs.length" class="text-[#d4bcc7]">
              点击「开始 AI 打轴」后，这里会实时输出阶段进度与模型日志。
            </div>
            <div
              v-for="entry in store.alignLogs"
              :key="entry.id"
              class="break-all"
              :class="{
                'text-[#ff9eb5]': entry.level === 'ERROR' || entry.level === 'CRITICAL',
                'text-[#f4cd75]': entry.level === 'WARNING',
                'text-[#fbf0f4]': entry.level !== 'ERROR' && entry.level !== 'CRITICAL' && entry.level !== 'WARNING',
              }"
            >
              {{ entry.message }}
            </div>
          </div>
        </div>
      </section>

      <!-- 最近打开的工程快捷入口 -->
      <section
        v-if="store.recentProjects.length > 0"
        class="studio-card px-4 py-3 flex flex-wrap items-center gap-2"
      >
        <span class="text-[length:var(--text-sm)] font-semibold text-[var(--fg-secondary)] shrink-0">
          最近打开的工程：
        </span>
        <div class="flex flex-wrap items-center gap-1.5">
          <span
            v-for="item in store.recentProjects"
            :key="item.path"
            class="btn-secondary-studio inline-flex h-[var(--control-h-sm)] items-center rounded-full text-[length:var(--text-xs)]"
          >
            <button
              type="button"
              :disabled="isRunning"
              :title="item.path"
              class="px-3 py-1 font-medium text-[var(--fg)] hover:text-[var(--accent-active)] disabled:opacity-45 cursor-pointer"
              @click="emit('openRecentProject', item.path)"
            >
              {{ item.name }}
            </button>
            <button
              type="button"
              aria-label="从最近列表移除"
              class="pr-2.5 py-1 text-[var(--fg-muted)] hover:text-[var(--danger)] cursor-pointer"
              @click="store.dismissRecentProject(item.path)"
            >
              <X class="h-3 w-3" />
            </button>
          </span>
        </div>
      </section>
    </div>
  </main>
</template>

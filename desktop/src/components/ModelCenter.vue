<script setup lang="ts">
import InstallPanel from './InstallPanel.vue'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { attachDialogLightDismiss } from '../utils/dialogFallback'
import { invoke } from '@tauri-apps/api/core'
import { open } from '@tauri-apps/plugin-dialog'
import { CheckCircle2, FolderOpen, X } from 'lucide-vue-next'
import type { ModelReport } from '../types/project'
import { useProjectStore } from '../stores/project'

const emit = defineEmits<{ doctor: [] }>()
const store = useProjectStore()
const dialog = ref<HTMLDialogElement>()
let cleanupLightDismiss: (() => void) | undefined
onMounted(() => {
  cleanupLightDismiss = attachDialogLightDismiss(dialog.value!)
})
onBeforeUnmount(() => cleanupLightDismiss?.())

const checking = ref(false)
const installingTab = ref(false)
const busy = computed(() => checking.value || store.installing)
async function installed() {
  checking.value = true
  try {
    await store.loadRuntime()
  } finally {
    checking.value = false
  }
  paths.value = { ...store.runtime?.modelPaths }
  store.modelReport = null
  installingTab.value = false
  if (!dialog.value?.open) return
  await inspect(false)
}
const paths = ref<Record<string, string>>({})
const result = ref<ModelReport | null>(null)
const message = ref('')
const error = ref('')
const tiers = { base: '快速预览必需', heavy: '完整打轴额外需要', optional: '可选增强' }
const locations = [
  ['hub', 'Hugging Face 缓存', '选 hub 目录，内含 models--facebook--omniASR-CTC-300M 或 models--espnet--owsm_ctc_v4_1B'],
  ['omni', 'omniASR 专用缓存', '覆盖通用缓存，只影响 omniASR。选择包含 models--facebook--omniASR-CTC-300M 的 hub 目录'],
  ['owsm', 'OWSM 专用缓存', '覆盖通用缓存，只影响 OWSM。选择包含 models--espnet--owsm_ctc_v4_1B 的 hub 目录'],
  ['separator', 'BS-PolarFormer', '包含权重、配置和 MSST 源码的目录'],
  ['worker', 'OWSM 解释器', '选择独立环境的 python.exe'],
  ['pitch', 'RMVPE', '选择 rmvpe.pt 权重文件'],
  ['qwen', 'Qwen3 ForcedAligner', '包含 config.json 和 safetensors 权重的目录'],
  ['mms', 'MMS Karaoke', 'CC BY-NC-SA 4.0 · 仅限非商业使用，选择包含模型与词表的目录'],
] as const
const changed = computed(() => locations.some(([key]) => paths.value[key] !== store.runtime?.modelPaths?.[key]))
const ready = computed(() => store.runtime?.ready && result.value?.fast && !changed.value)

function show() {
  if (busy.value) return
  installingTab.value = false
  paths.value = { ...store.runtime?.modelPaths }
  result.value = store.modelReport
  message.value = error.value = ''
  dialog.value?.showModal()
}
defineExpose({ show })

function doctor() {
  dialog.value?.close()
  emit('doctor')
}

function setPath(key: string, path?: string) {
  if (path) paths.value[key] = path
  else delete paths.value[key]
  result.value = null
  message.value = error.value = ''
}

async function choose(key: string, title: string) {
  try {
    const path = await open({
      title: '关联本地资源 · ' + title,
      directory: !['worker', 'pitch'].includes(key),
      multiple: false,
    })
    if (typeof path === 'string') setPath(key, path)
  } catch (err) {
    error.value = String(err)
  }
}

async function inspect(save: boolean) {
  if (busy.value || store.alignStatus !== 'idle') return
  checking.value = true
  result.value = null
  message.value = error.value = ''
  try {
    const report = await invoke<ModelReport>('inspect_models', { paths: { ...paths.value }, save })
    result.value = report
    if (save) {
      await store.loadRuntime()
      message.value = '已保存到桌面设置，下次打轴生效。'
    }
    if (!changed.value) store.modelReport = report
  } catch (err) {
    error.value = String(err)
  } finally {
    checking.value = false
  }
}

function finish() {
  if (!ready.value) return
  store.alignForm.depth = result.value?.heavy ? 'heavy' : 'fast'
  dialog.value?.close()
  store.setStatus('已应用推荐模式，请选择音视频和歌词。', 'success')
}
</script>

<template>
  <dialog ref="dialog" :closedby="busy ? 'none' : 'any'" aria-labelledby="models-title" class="app-dialog models"
    @cancel="busy && $event.preventDefault()">
    <header class="flex items-center justify-between px-[var(--pad-dialog)] pt-[var(--space-5)] pb-[var(--space-4)] border-b border-[var(--border-subtle)]">
      <h1 id="models-title" class="text-[length:var(--text-lg)] font-bold tracking-[-0.015em] text-[var(--fg)]">模型管理与首次设置</h1>
      <button aria-label="关闭" class="btn-tactile btn-secondary-studio ctrl-icon-md text-[var(--fg-muted)] hover:text-[var(--fg)] cursor-pointer" :disabled="busy" @click="dialog?.close()"><X class="h-4 w-4" /></button>
    </header>
    <nav aria-label="资源设置" class="flex items-center gap-[var(--space-3)] px-[var(--pad-dialog)] py-[var(--space-3-5)] border-b border-[var(--border-subtle)]">
      <button class="btn-tactile btn-toggle-studio ctrl-sm font-medium" :aria-pressed="!installingTab" :disabled="busy" @click="installingTab = false">本地检测与关联</button>
      <button class="btn-tactile btn-toggle-studio ctrl-sm font-medium" :aria-pressed="installingTab" :disabled="busy || changed"
        :title="changed ? '请先保存路径或重新打开窗口' : '配置独立环境与下载权重'" @click="installingTab = true">安装环境与下载模型</button>
    </nav>
    <InstallPanel v-if="installingTab" @installed="installed" />
    <template v-else>
    <article class="px-[var(--pad-dialog)] pb-[var(--space-4)] overflow-y-auto text-[length:var(--text-sm)]">
      <div class="row">
        <div><h2>01　连接运行环境</h2>
          <p>{{ store.runtime?.pythonPath || '请先选择 Python 解释器' }}</p>
          <p>{{ store.runtime?.ffmpegPath || '需要安装 FFmpeg 并添加到 PATH' }}</p>
        </div>
        <button class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer" :disabled="busy" @click="doctor">环境设置</button>
      </div>
      <h2 class="mt-4">02　检查本地资源</h2>
      <p>默认沿用已有环境。检测会运行所选解释器并检查依赖与文件，不加载模型权重。只关联可信的软件和模型。</p>
      <details class="my-[var(--space-4)] rounded-[var(--radius-lg)] border border-white/75 bg-white/65 px-[var(--space-5)] py-[var(--space-4)]">
        <summary class="font-semibold cursor-pointer">关联已有模型或恢复默认路径 · {{ Object.keys(paths).length }} 项自定义</summary>
        <div v-for="[key, title, help] in locations" :key="key" class="row">
          <div class="min-w-0">
            <strong>{{ title }}</strong><p>{{ help }}</p>
            <p v-if="paths[key]" class="font-mono">{{ paths[key] }}</p>
          </div>
          <button v-if="paths[key]" class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer" :disabled="busy" @click="setPath(key)">恢复默认</button>
          <button class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer" :disabled="busy" :aria-label="'选择' + title" @click="choose(key, title)">
            <FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" /> 选择
          </button>
        </div>
      </details>
      <div class="flex gap-2 items-center flex-wrap">
        <button class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer" :disabled="busy || !store.runtime?.pythonPath" @click="inspect(false)">
          {{ busy ? '正在检查，请稍候…' : '检测环境与模型' }}
        </button>
        <button v-if="changed" class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer" :disabled="busy" @click="inspect(true)">验证并保存路径</button>
        <span v-if="changed">尚未保存</span>
      </div>
      <p class="my-2" role="status">{{ message }}</p>
      <div v-if="error" class="text-[var(--danger)] break-all" role="alert">{{ error }}</div>
      <template v-if="result">
        <section v-for="(name, tier) in tiers" :key="tier">
          <h3 v-if="result.rows.some(row => row.tier === tier)" class="mt-4 text-[var(--accent)] font-bold">{{ name }}</h3>
          <div v-for="row in result.rows.filter(r => r.tier === tier)" :key="row.key" class="row">
            <div class="min-w-0">
              <strong>{{ row.title }}</strong>
              <p v-if="row.path" class="font-mono">{{ row.path }}</p>
              <p v-if="row.detail">{{ row.detail }}</p>
            </div>
            <span v-if="row.bytes" class="whitespace-nowrap text-[length:var(--text-xs)]">{{ (row.bytes / 1048576).toFixed(1) }} MiB</span>
            <span class="whitespace-nowrap" :class="row.ok ? 'text-[var(--success)]' : 'text-[var(--warning)]'">
              <CheckCircle2 v-if="row.ok" class="inline size-4" />
              {{ row.ok ? '已检测' : tier === 'optional' ? '可跳过' : '需处理' }}
            </span>
          </div>
        </section>
      </template>
    </article>
    <footer class="flex items-center justify-between gap-[var(--space-4)] px-[var(--pad-dialog)] py-[var(--space-4)] border-t border-[var(--border-subtle)] bg-white/60">
      <div><h2>03　选择打轴模式</h2>
        <p>{{ !result ? '检测后可应用推荐模式' : !result.fast || !store.runtime?.ready ? '请先补齐基础环境' :
          result.heavy ? '完整模式所需资源已检测到' : '建议先使用快速预览' }}</p>
      </div>
      <button class="btn-tactile btn-primary-glass ctrl-md rounded-full px-5 font-semibold disabled:opacity-45 cursor-pointer" :disabled="!ready || busy" @click="finish">
        {{ ready ? (result?.heavy ? '使用完整模式' : '使用快速预览') : '应用推荐模式' }}
      </button>
    </footer>
    </template>
  </dialog>
</template>

<style scoped>
dialog.models { max-width: min(730px, calc(100vw - 32px)); }
article { max-height: 61vh; }
.row { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3-5); padding-block: var(--space-4); border-bottom: 1px solid var(--border); }
.row > div { flex: 1; min-width: 0; }
h2 { font-size: var(--text-md); font-weight: 700; }
p { overflow-wrap: anywhere; color: var(--fg-secondary); font-size: var(--text-xs); margin-top: var(--space-2); }
button:disabled { cursor: default; }
button.btn-secondary-studio:disabled, nav button:disabled { opacity: .55; }
</style>

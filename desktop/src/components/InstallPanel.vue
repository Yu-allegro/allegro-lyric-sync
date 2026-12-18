<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { open } from '@tauri-apps/plugin-dialog'
import { Download, FolderOpen } from 'lucide-vue-next'
import catalog from '../../../allegro_lyric_sync/model_catalog.json'
import { useProjectStore } from '../stores/project'

const emit = defineEmits<{ installed: [] }>()
const store = useProjectStore()
type Key = keyof typeof catalog
type Profile = 'models' | 'cpu' | 'cuda'
type Progress = { label: string; done?: number; total?: number }
const profiles = [
  ['models', '仅下载模型', '沿用当前 Python'],
  ['cpu', 'CPU 快速预览', 'Python、FFmpeg 与 CPU 依赖'],
  ['cuda', 'NVIDIA 完整环境', 'CUDA 12.8 版 PyTorch 和 OWSM 独立环境'],
] as const
const options = [
  ['omni', 'omniASR 300M', '所有模式 · 歌词对齐'],
  ['owsm', 'OWSM CTC 1B', '完整模式 · 锚点定位'],
  ['separator', 'BS-PolarFormer', '完整模式 · 人声分离，含 MSST 源码'],
  ['pitch', 'RMVPE', '可选 · 音高分析'],
  ['qwen', 'Qwen3 ForcedAligner', '可选 · 低置信行校准'],
  ['mms', 'MMS Karaoke', '可选 · 日语歌唱校准'],
] as const
const profile = ref<Profile>(store.runtime?.pythonPath ? 'models' : 'cpu')
const keys = ref<Key[]>(profile.value === 'cpu' ? ['omni'] : [])
const directory = ref('')
const consent = ref(false)
const error = ref('')
const stopping = ref(false)
const progress = ref<Progress>({ label: '' })
const size = (key: Key) => catalog[key].reduce((sum, item) => sum + item.size, 0)
const total = computed(() => keys.value.reduce((sum, key) => sum + size(key), 0))
const gib = (bytes: number) => (bytes / 2 ** 30).toFixed(2)
const reservation = computed(() => ({ models: 0, cpu: 3, cuda: 24 })[profile.value])
const valid = computed(() => directory.value && (profile.value !== 'models' ||
  (keys.value.length && store.runtime?.pythonPath)) && (!keys.value.includes('mms') || consent.value))
watch(profile, mode => {
  keys.value = mode === 'cuda' ? ['omni', 'separator', 'owsm'] : mode === 'cpu' ? ['omni'] : []
  consent.value = false
})

async function browse() {
  try {
    const selected = await open({ directory: true, multiple: false, title: '选择安装目录，建议使用空间充足的本地磁盘' })
    if (typeof selected === 'string') directory.value = selected
  } catch (e) {
    error.value = String(e)
  }
}

async function start() {
  if (!valid.value || store.installing || store.alignStatus !== 'idle') return
  error.value = ''
  progress.value = { label: '正在准备安装目录…' }
  store.installing = true
  let unlisten: (() => void) | undefined
  try {
    unlisten = await listen<Progress>('setup-progress', e => { progress.value = e.payload })
    await invoke('install_resources', {
      directory: directory.value, profile: profile.value, keys: [...keys.value], mmsConsent: consent.value,
    })
  } catch (e) {
    error.value = String(e)
    return
  } finally {
    unlisten?.()
    store.installing = false
    stopping.value = false
  }
  emit('installed')
}

async function stop() {
  stopping.value = true
  try {
    await invoke('cancel_setup')
  } catch (e) {
    stopping.value = false
    error.value = String(e)
  }
}
</script>

<template>
  <fieldset :disabled="store.installing" class="setup overflow-y-auto px-6 text-[13px]">
    <legend class="font-bold pt-3">01　选择环境</legend>
    <div class="grid grid-cols-3 gap-2 mt-2">
      <label v-for="[id, name, detail] in profiles" :key="id" class="choice">
        <input v-model="profile" type="radio" :value="id" name="profile" />
        <strong>{{ name }}</strong><small>{{ detail }}</small>
      </label>
    </div>
    <p v-if="profile === 'models' && !store.runtime?.pythonPath">未找到 Python，请选择 CPU 或 NVIDIA 环境。</p>
    <p v-else-if="profile === 'cuda'">需要兼容 CUDA 12.8 的 NVIDIA 驱动。安装器不会更改显卡驱动。</p>
    <h2>02　按需下载</h2>
    <div class="grid grid-cols-2 gap-2">
      <label v-for="[id, name, detail] in options" :key="id" class="choice">
        <input v-model="keys" type="checkbox" :value="id" />
        <strong>{{ name }}</strong>
        <span class="float-right text-xs">{{ Math.ceil(size(id) / 2 ** 20) }} MiB</span>
        <small>{{ detail }}</small>
      </label>
    </div>
    <label v-if="keys.includes('mms')" class="block mt-2 text-amber-900">
      <input v-model="consent" type="checkbox" />
      我已了解 MMS Karaoke 采用 CC BY-NC-SA 4.0，仅限非商业使用。
    </label>
    <h2>03　选择位置</h2>
    <div class="flex items-center gap-3">
      <button class="preview-control shrink-0" @click="browse"><FolderOpen class="inline size-4" /> 选择目录</button>
      <span class="break-all">{{ directory ? directory + '\\Allegro-Managed-v1' : '请选择可信、可写的本地目录' }}</span>
    </div>
    <p>模型来自 Hugging Face 与 GitHub，完成后校验 SHA-256。同一位置可续传。环境安装使用 uv、PyPI 和 PyTorch 官方源。</p>
    <p>成功后切换到所选资源，原环境与 .env 保留。只更新所选模型的路径，可在本地检测页恢复默认。</p>
  </fieldset>
  <footer class="px-6 py-4 border-t border-black/5 bg-white/60 text-[13px]">
    <p v-if="error" class="break-all max-h-20 overflow-auto text-rose-800" role="alert">{{ error }}</p>
    <div class="flex items-center gap-3">
      <div class="grow" aria-live="polite">
        <template v-if="store.installing">
          <strong>{{ stopping ? '正在停止…' : progress.label }}</strong>
          <progress class="w-full block my-1" :max="progress.total || 1" :value="progress.total ? progress.done : undefined" />
          <small v-if="progress.total">{{ gib(progress.done || 0) }} / {{ gib(progress.total) }} GiB</small>
        </template>
        <template v-else>
          <strong>模型共 {{ gib(total) }} GiB</strong>
          <small>含环境预留，建议至少 {{ (Number(gib(total)) + reservation + 0.25).toFixed(2) }} GiB 可用空间</small>
        </template>
      </div>
      <button v-if="store.installing" class="preview-control" :disabled="stopping" @click="stop">停止</button>
      <button v-else class="preview-control primary" :disabled="!valid" @click="start">
        <Download class="inline size-4" /> {{ profile === 'models' ? '下载并启用' : '安装并启用' }}
      </button>
    </div>
  </footer>
</template>

<style scoped>
.setup { max-height: 56vh; min-width: 0; }
.choice { background: #ffffffa8; border: 1px solid var(--border); border-radius: 14px; padding: 10px; cursor: pointer; }
.choice:has(input:checked) { background: var(--accent-soft); border-color: var(--accent); }
small, p { display: block; font-size: 12px; color: var(--fg-secondary); margin: 5px 0; }
input, progress { accent-color: var(--accent); }
input { margin-right: 6px; vertical-align: middle; }
h2 { margin: 15px 0 8px; font-weight: 700; }
.primary:enabled { background: var(--accent); color: white; }
button:disabled { opacity: .5; }
</style>

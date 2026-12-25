<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { open } from '@tauri-apps/plugin-dialog'
import { Download, FolderOpen } from 'lucide-vue-next'
import { downloadableModels } from '../modelCredits'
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
  ['cuda', 'NVIDIA 完整环境', 'CUDA 12.8 版 PyTorch、人声分离与 OWSM 对齐环境'],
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
const reservation = computed(() => ({ models: 0, cpu: 2, cuda: 12 })[profile.value])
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
  <fieldset :disabled="store.installing" class="setup overflow-y-auto px-[var(--pad-dialog)] text-[length:var(--text-sm)]">
    <legend class="font-bold pt-3">01　选择环境</legend>
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-[var(--space-3)] mt-[var(--space-3)]">
      <label v-for="[id, name, detail] in profiles" :key="id" class="choice">
        <input v-model="profile" type="radio" :value="id" name="profile" />
        <strong>{{ name }}</strong><small>{{ detail }}</small>
      </label>
    </div>
    <p v-if="profile === 'models' && !store.runtime?.pythonPath">未找到 Python，请选择 CPU 或 NVIDIA 环境。</p>
    <p v-else-if="profile === 'cuda'">需要兼容 CUDA 12.8 的 NVIDIA 驱动。安装器不会更改显卡驱动。</p>
    <h2>02　按需下载</h2>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-[var(--space-3)]">
      <label v-for="{ id, name, detail, license } in downloadableModels" :key="id" class="choice">
        <input v-model="keys" type="checkbox" :value="id" />
        <strong>{{ name }}</strong>
        <span class="float-right text-[length:var(--text-xs)]">{{ Math.ceil(size(id) / 2 ** 20) }} MiB</span>
        <small>{{ license }} · {{ detail }}</small>
      </label>
    </div>
    <label v-if="keys.includes('mms')" class="block mt-2 text-[var(--warning)]">
      <input v-model="consent" type="checkbox" />
      我已了解 MMS Karaoke 采用 CC BY-NC-SA 4.0，仅限非商业使用。
    </label>
    <h2>03　选择位置</h2>
    <div class="flex items-center gap-3">
      <button class="btn-tactile btn-secondary-studio ctrl-sm gap-1.5 rounded-full px-3 font-medium cursor-pointer shrink-0" @click="browse"><FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" /> 选择目录</button>
      <span class="break-all">{{ directory ? directory + '\\Allegro-Managed-v1' : '请选择可信、可写的本地目录' }}</span>
    </div>
    <p>模型从官方源下载并自动校验完整性，中断后选同一目录可续传；运行环境将从官方源独立安装，不影响系统已有环境。</p>
    <p>成功后切换到所选资源，原环境与 .env 保留。只更新所选模型的路径，可在本地检测页恢复默认。</p>
  </fieldset>
  <footer class="px-[var(--pad-dialog)] py-[var(--space-4)] border-t border-[var(--border-subtle)] bg-white/60 text-[length:var(--text-sm)]">
    <p v-if="error" class="break-all max-h-20 overflow-auto text-[var(--danger)]" role="alert">{{ error }}</p>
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
      <button v-if="store.installing" class="btn-tactile btn-secondary-studio ctrl-md rounded-full px-4 font-medium text-[var(--danger)] hover:bg-[var(--danger-soft)] hover:border-[var(--danger-border)] disabled:opacity-45 cursor-pointer shrink-0" :disabled="stopping" @click="stop">停止</button>
      <button v-else class="btn-tactile btn-primary-glass ctrl-md gap-1.5 rounded-full px-5 font-semibold disabled:opacity-45 cursor-pointer shrink-0" :disabled="!valid" @click="start">
        <Download class="h-3.5 w-3.5" /> {{ profile === 'models' ? '下载并启用' : '安装并启用' }}
      </button>
    </div>
  </footer>
</template>

<style scoped>
.setup { max-height: 56vh; min-width: 0; }
.choice { background: #ffffffa8; border: 1px solid var(--border); border-radius: var(--radius-md); padding: var(--space-3-5); cursor: pointer; }
.choice:has(input:checked) { background: var(--accent-soft); border-color: var(--accent-border); }
small, p { display: block; font-size: var(--text-xs); margin: var(--space-2) 0; }
small, .setup p { color: var(--fg-secondary); }
input, progress { accent-color: var(--accent); }
input { margin-right: var(--space-2-5); vertical-align: middle; }
h2 { font-size: var(--text-md); margin: var(--space-5) 0 var(--space-3); font-weight: 700; }
.setup button:disabled { opacity: .5; }
</style>

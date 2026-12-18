<script setup lang="ts">
import { ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { AudioLines, BookOpen, ExternalLink, X } from 'lucide-vue-next'
import { version } from '../../package.json'
import apache from '../../../LICENSE?raw'
import dnd from '../../../allegro_lyric_sync/_vendor/tkinterdnd2/LICENSE?raw'
import cmu from '../../../allegro_lyric_sync/text/data/cmudict/LICENSE?raw'

const dialog = ref<HTMLDialogElement>()
const error = ref('')
const licenses = [
  { name: 'Allegro Lyric Sync', tag: 'Apache-2.0', text: apache },
  { name: 'TkinterDnD2', tag: 'MIT', text: dnd },
  { name: 'CMUdict', tag: 'BSD', text: cmu },
]

function show() {
  error.value = ''
  dialog.value?.querySelectorAll('details').forEach(item => { item.open = false })
  dialog.value?.showModal()
  dialog.value?.querySelector('article')?.scrollTo(0, 0)
}
defineExpose({ show })

async function visit(key: 'project' | 'everyric' | 'mms') {
  error.value = ''
  try {
    await invoke('open_credit', { key })
  } catch (err) {
    error.value = String(err)
  }
}
</script>

<template>
  <dialog ref="dialog" class="app-dialog credits" aria-labelledby="about-title">
    <header class="flex items-center justify-between border-b border-black/5 px-6 py-4">
      <h1 id="about-title" class="font-bold text-base">关于与许可</h1>
      <button autofocus aria-label="关闭" class="p-2 rounded-full hover:bg-white" @click="dialog?.close()">
        <X class="size-4" />
      </button>
    </header>
    <article class="overflow-y-auto px-6 pb-6 text-[14px] leading-relaxed" tabindex="0">
      <div class="flex flex-wrap items-center gap-3 py-5">
        <span class="rounded-2xl bg-rose-100 p-3 text-rose-700"><AudioLines class="size-7" /></span>
        <div class="grow">
          <h2 class="text-lg font-bold">Allegro Lyric Sync <small>v{{ version }}</small></h2>
          <p>Y.M.Z · Yu-allegro · Apache-2.0</p>
        </div>
        <button class="preview-control" @click="visit('project')">GitHub <ExternalLink /></button>
      </div>
      <p v-if="error" role="alert" class="text-red-700">{{ error }}</p>
      <p>日文歌词打轴与多轨字幕校对工作台。项目源码采用 Apache-2.0 许可，第三方组件、词典和模型各自遵循上游许可。</p>
      <h3>项目与致谢</h3>
      <div class="row">
        <div><strong>Everyric2</strong><p>本项目的上游，提供歌词对齐与音频处理基础。</p></div>
        <button class="preview-control" @click="visit('everyric')">上游项目 <ExternalLink /></button>
      </div>
      <div class="row"><div><strong>Tauri · Vue · Pinia</strong><p>桌面窗口、校对界面与工程状态管理</p></div></div>
      <h3>音频与模型</h3>
      <div class="row"><div><strong>FFmpeg · BS-PolarFormer</strong><p>音视频解码、人声分离与试听</p></div></div>
      <div class="row"><div><strong>OWSM CTC · omniASR · Qwen3-ForcedAligner</strong><p>歌词定位、音节细化与低置信行校准</p></div></div>
      <div class="row"><div><strong>RMVPE · FCPE</strong><p>音高分析</p></div></div>
      <div class="row">
        <div><strong>MMS Karaoke</strong> <span class="badge">CC BY-NC-SA 4.0</span>
          <p>NextFire 日文歌唱校准模型，仅限非商业使用。</p></div>
        <button class="preview-control" @click="visit('mms')">模型页 <ExternalLink /></button>
      </div>
      <h3><BookOpen class="inline size-4 mr-1" />许可全文</h3>
      <details v-for="item in licenses" :key="item.name">
        <summary>{{ item.name }} <span class="badge">{{ item.tag }}</span></summary>
        <pre tabindex="0">{{ item.text }}</pre>
      </details>
    </article>
  </dialog>
</template>

<style scoped>
dialog.credits {
  --lg-dialog-bg: rgba(255, 251, 252, 0.97);
  max-width: min(690px, calc(100vw - 32px));
  overflow: hidden;
  background-image: linear-gradient(135deg, #ffffffb3, transparent 36%, #ffe6ef33);
}
dialog.credits[open]::backdrop {
  background-color: rgba(48, 26, 36, 0.35);
  backdrop-filter: blur(16px);
  -webkit-backdrop-filter: blur(16px);
}
article { max-height: min(68vh, 640px); }
button, summary { cursor: pointer; }
button svg { display: inline; width: 15px; height: 15px; vertical-align: -3px; }
button { white-space: nowrap; }
p, small { color: var(--fg-secondary); }
h3 { color: var(--accent); font-weight: 700; margin: 20px 0 4px; font-size: 14px; }
.row, details { padding: 10px 0; border-bottom: 1px solid var(--border); }
.row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.badge { background: #fff9; border: 1px solid var(--border); border-radius: 6px; padding: 2px 6px; font-size: 11px; }
pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  background: #fff;
  border: 1px solid var(--border);
  padding: 16px;
  margin-top: 10px;
  border-radius: 12px;
  font-size: 14px;
  line-height: 1.7;
}
</style>

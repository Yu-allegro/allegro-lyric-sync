<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CheckCircle2, DownloadCloud, FolderOpen, RotateCcw, Stethoscope, X, AlertTriangle } from 'lucide-vue-next'
import { pickEnvFile, pickPythonExecutable, runDoctorCommand } from '../api/bridge'
import { useProjectStore } from '../stores/project'
import { attachDialogLightDismiss } from '../utils/dialogFallback'

const props = defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  close: []
  openUpdate: []
}>()

const store = useProjectStore()
const dialogRef = ref<HTMLDialogElement | null>(null)
let cleanupLightDismiss: (() => void) | null = null

const pythonDraft = ref('')
const envDraft = ref('')
const savingPath = ref(false)
const pathError = ref('')

const runningDoctor = ref(false)
const doctorExitCode = ref<number | null>(null)
const doctorOutput = ref('')
const doctorError = ref('')

watch(
  () => props.open,
  async (isOpen) => {
    const dlg = dialogRef.value
    if (!dlg) return
    if (isOpen && !dlg.open) {
      await store.loadRuntime()
      pythonDraft.value = store.runtime?.pythonOverride ?? ''
      envDraft.value = store.runtime?.envOverride ?? ''
      pathError.value = ''
      doctorError.value = ''
      dlg.showModal()
    } else if (!isOpen && dlg.open) {
      dlg.close('')
    }
  },
)

onMounted(() => {
  if (dialogRef.value) {
    cleanupLightDismiss = attachDialogLightDismiss(dialogRef.value)
  }
})

onBeforeUnmount(() => {
  cleanupLightDismiss?.()
})

function onDialogClose() {
  if (dialogRef.value) {
    dialogRef.value.returnValue = ''
  }
  emit('close')
}

function closeDialog() {
  dialogRef.value?.close('')
}

async function browsePython() {
  const chosen = await pickPythonExecutable(pythonDraft.value || store.runtime?.pythonPath || undefined)
  if (chosen) {
    pythonDraft.value = chosen
    await applyRuntimeOverrides(chosen, envDraft.value)
  }
}

async function browseEnvFile() {
  const chosen = await pickEnvFile(envDraft.value || store.runtime?.envFilePath || undefined)
  if (chosen) {
    envDraft.value = chosen
    await applyRuntimeOverrides(pythonDraft.value, chosen)
  }
}

async function applyRuntimeOverrides(pythonVal: string, envVal: string) {
  savingPath.value = true
  pathError.value = ''
  try {
    await store.updateRuntimeOverrides(pythonVal, envVal)
  } catch (err) {
    pathError.value = err instanceof Error ? err.message : String(err)
  } finally {
    savingPath.value = false
  }
}

async function resetPythonAuto() {
  pythonDraft.value = ''
  await applyRuntimeOverrides('', envDraft.value)
}

async function resetEnvAuto() {
  envDraft.value = ''
  await applyRuntimeOverrides(pythonDraft.value, '')
}

function openUpdateFromDoctor() {
  closeDialog()
  emit('openUpdate')
}

async function runFullDoctor() {
  runningDoctor.value = true
  doctorError.value = ''
  doctorOutput.value = ''
  doctorExitCode.value = null
  try {
    const res = await runDoctorCommand()
    doctorExitCode.value = res.exitCode
    doctorOutput.value = res.output
  } catch (err) {
    doctorError.value = err instanceof Error ? err.message : String(err)
  } finally {
    runningDoctor.value = false
  }
}
</script>

<template>
  <dialog
    ref="dialogRef"
    class="app-dialog"
    style="max-width: min(680px, calc(100vw - 32px));"
    closedby="any"
    aria-labelledby="doctor-title"
    @close="onDialogClose"
  >
    <div class="p-5 flex flex-col gap-4">
      <div class="flex items-start justify-between gap-3">
        <div>
          <h1 id="doctor-title" class="text-[16px] font-bold text-[var(--fg)]">
            推理环境体检与 Python 设置
          </h1>
          <p class="mt-0.5 text-[12.5px] text-[var(--fg-secondary)]">
            检查本地 Python 虚拟环境、ffmpeg 与模型权重目录是否完备。
          </p>
        </div>
        <button
          type="button"
          aria-label="关闭弹窗"
          class="rounded-lg p-1 text-[var(--fg-muted)] hover:bg-[var(--surface-alt)] hover:text-[var(--fg)] cursor-pointer"
          @click="closeDialog"
        >
          <X class="h-4 w-4" />
        </button>
      </div>

      <!-- 快速状态概览 -->
      <div class="rounded-xl border border-[var(--border)] bg-[var(--surface-alt)] p-3 space-y-1.5 text-[12.5px]">
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--fg-secondary)]">对齐源码位置</span>
          <span class="font-medium text-[var(--fg)] truncate max-w-[440px]">
            {{ store.runtime?.repoRoot || '未检测到' }}
            <span v-if="store.runtime?.bundledSource" class="ml-1 text-[var(--success)]">（内置安装包）</span>
          </span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--fg-secondary)]">当前 Python 解释器</span>
          <span class="font-medium text-[var(--fg)] truncate max-w-[440px]">
            {{ store.runtime?.pythonPath || '未检测到' }}
          </span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--fg-secondary)]">模型路径配置（.env）</span>
          <span
            class="font-medium truncate max-w-[440px]"
            :class="store.runtime?.envFileExists ? 'text-[var(--success)]' : 'text-[var(--warning)]'"
          >
            {{ store.runtime?.envFilePath || '未发现 .env 文件' }}
          </span>
        </div>
        <div class="flex items-center justify-between gap-2">
          <span class="text-[var(--fg-secondary)]">ffmpeg 音视频工具</span>
          <span
            class="font-medium truncate max-w-[440px]"
            :class="store.runtime?.ffmpegPath ? 'text-[var(--success)]' : 'text-[var(--danger)]'"
          >
            {{ store.runtime?.ffmpegPath || '未检测到 ffmpeg' }}
          </span>
        </div>
      </div>

      <!-- 自定义 Python 路径 -->
      <div class="space-y-1.5">
        <div class="text-[12.5px] font-semibold text-[var(--fg)]">
          自定义 Python 解释器路径（留空则自动探测）
        </div>
        <div class="flex items-center gap-2">
          <input
            v-model="pythonDraft"
            type="text"
            placeholder="例如：D:\Everyric2-master\.venv\Scripts\python.exe"
            aria-label="自定义 Python 解释器路径"
            class="flex-1 min-w-0 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px]"
          />
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px] font-medium hover:bg-[var(--accent-soft)] cursor-pointer shrink-0"
            @click="browsePython"
          >
            <FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" />
            浏览…
          </button>
          <button
            type="button"
            :disabled="savingPath"
            class="rounded-lg bg-[var(--accent)] px-3 py-1.5 text-[12.5px] font-semibold text-[var(--fg-on-accent)] hover:bg-[var(--accent-hover)] disabled:opacity-45 cursor-pointer shrink-0"
            @click="applyRuntimeOverrides(pythonDraft, envDraft)"
          >
            保存
          </button>
          <button
            v-if="pythonDraft"
            type="button"
            title="恢复自动探测"
            class="rounded-lg border border-[var(--border)] p-1.5 text-[var(--fg-secondary)] hover:bg-[var(--surface-alt)] cursor-pointer"
            @click="resetPythonAuto"
          >
            <RotateCcw class="h-3.5 w-3.5" />
          </button>
        </div>

        <div class="pt-1 text-[12.5px] font-semibold text-[var(--fg)]">
          自定义模型配置文件（.env，留空则自动查找）
        </div>
        <div class="flex items-center gap-2">
          <input
            v-model="envDraft"
            type="text"
            placeholder="例如：D:\视频\pjsk-lyric-sync\.env"
            aria-label="自定义 .env 配置文件路径"
            class="flex-1 min-w-0 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px]"
          />
          <button
            type="button"
            class="inline-flex items-center gap-1 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-2.5 py-1.5 text-[12.5px] font-medium hover:bg-[var(--accent-soft)] cursor-pointer shrink-0"
            @click="browseEnvFile"
          >
            <FolderOpen class="h-3.5 w-3.5 text-[var(--accent)]" />
            浏览…
          </button>
          <button
            type="button"
            :disabled="savingPath"
            class="rounded-lg bg-[var(--accent)] px-3 py-1.5 text-[12.5px] font-semibold text-[var(--fg-on-accent)] hover:bg-[var(--accent-hover)] disabled:opacity-45 cursor-pointer shrink-0"
            @click="applyRuntimeOverrides(pythonDraft, envDraft)"
          >
            保存
          </button>
          <button
            v-if="envDraft"
            type="button"
            title="恢复自动查找"
            class="rounded-lg border border-[var(--border)] p-1.5 text-[var(--fg-secondary)] hover:bg-[var(--surface-alt)] cursor-pointer"
            @click="resetEnvAuto"
          >
            <RotateCcw class="h-3.5 w-3.5" />
          </button>
        </div>
        <p v-if="pathError" class="text-[12px] text-[var(--danger)] font-medium">
          {{ pathError }}
        </p>
      </div>

      <!-- 完整模型体检 -->
      <div class="space-y-2">
        <div class="flex items-center justify-between gap-2">
          <button
            type="button"
            :disabled="runningDoctor || !store.runtime?.pythonPath"
            class="inline-flex items-center gap-1.5 rounded-lg border border-[#d7c9f5] bg-[var(--accent-soft)] px-3.5 py-1.5 text-[13px] font-semibold text-[var(--accent-active)] hover:bg-[var(--accent-soft-hover)] disabled:opacity-45 cursor-pointer"
            @click="runFullDoctor"
          >
            <Stethoscope class="h-4 w-4" />
            {{ runningDoctor ? '正在加载引擎检测（约 5–15 秒）…' : '运行完整模型与依赖体检' }}
          </button>

          <span
            v-if="doctorExitCode !== null"
            class="inline-flex items-center gap-1 text-[12.5px] font-semibold"
            :class="doctorExitCode === 0 ? 'text-[var(--success)]' : 'text-[var(--warning)]'"
          >
            <CheckCircle2 v-if="doctorExitCode === 0" class="h-4 w-4" />
            <AlertTriangle v-else class="h-4 w-4" />
            {{ doctorExitCode === 0 ? '全部必选模型就绪' : '存在缺失项，请查看下方报告' }}
          </span>
        </div>

        <p v-if="doctorError" class="rounded-lg bg-[var(--danger-soft)] px-3 py-2 text-[12.5px] text-[var(--danger)]">
          {{ doctorError }}
        </p>

        <pre
          v-if="doctorOutput"
          class="max-h-60 overflow-auto rounded-xl border border-[#3d3347] bg-[#2a2230] p-3 text-[12px] leading-relaxed text-[#f4edf7] tabular-nums whitespace-pre-wrap"
        >{{ doctorOutput }}</pre>
      </div>

      <div class="flex items-center justify-between gap-2 pt-1">
        <button
          type="button"
          class="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-3.5 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--accent-soft)] cursor-pointer"
          @click="openUpdateFromDoctor"
        >
          <DownloadCloud class="h-4 w-4 text-[var(--accent)]" />
          检查应用更新…
        </button>

        <button
          type="button"
          class="rounded-lg border border-[var(--border-strong)] bg-[var(--surface)] px-4 py-1.5 text-[13px] font-medium text-[var(--fg)] hover:bg-[var(--surface-alt)] cursor-pointer"
          @click="closeDialog"
        >
          关闭
        </button>
      </div>
    </div>
  </dialog>
</template>

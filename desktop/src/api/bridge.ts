import { convertFileSrc, invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { getCurrentWebview } from '@tauri-apps/api/webview'
import { open, save } from '@tauri-apps/plugin-dialog'
import { relaunch } from '@tauri-apps/plugin-process'
import { check, type Update } from '@tauri-apps/plugin-updater'
import type {
  AlignFinishedEvent,
  AlignLogEvent,
  AlignProgressEvent,
  DoctorResult,
  DiagnosticReport,
  DiagnosticSegmentInput,
  LyricProject,
  LyricsPreviewResult,
  MediaStatusResult,
  OpenProjectResult,
  RealignLineRequest,
  RealignLineResult,
  RuntimeInfo,
  StartAlignRequest,
  StopAlignResult,
  WaveformPayload,
} from '../types/project'

export interface DragDropPayload {
  type: 'enter' | 'over' | 'drop' | 'leave'
  paths?: string[]
  position?: { x: number; y: number }
}

export async function openProjectCommand(path: string): Promise<OpenProjectResult> {
  return invoke<OpenProjectResult>('open_project', { path })
}

export function diagnoseProjectTimingCommand(segments: DiagnosticSegmentInput[], mediaPath?: string | null) {
  return invoke<DiagnosticReport>('diagnose_project_timing', { segments, mediaPath })
}

export function realignLineCommand(request: RealignLineRequest): Promise<RealignLineResult> {
  return invoke<RealignLineResult>('realign_line', { request })
}

export function projectReuseError(project: LyricProject): Promise<string> {
  return invoke<string>('project_reuse_error', { project })
}

export async function saveProjectCommand(path: string, project: LyricProject): Promise<void> {
  return invoke<void>('save_project', { path, project })
}

export async function checkExportConflictsCommand(project: LyricProject): Promise<string[]> {
  return invoke<string[]>('check_export_conflicts', { project })
}

export async function exportProjectCommand(project: LyricProject): Promise<string[]> {
  return invoke<string[]>('export_project', { project })
}

export async function importTrackFileCommand(path: string): Promise<string[]> {
  return invoke<string[]>('import_track_file', { path })
}

export async function checkMediaStatusCommand(path: string): Promise<MediaStatusResult> {
  return invoke<MediaStatusResult>('check_media_status', { path })
}

export async function prepareWaveformCommand(mediaPath: string): Promise<WaveformPayload> {
  return invoke<WaveformPayload>('prepare_waveform', { mediaPath })
}

export async function openFolderCommand(path: string): Promise<void> {
  return invoke<void>('open_folder', { path })
}

export async function detectRuntimeCommand(): Promise<RuntimeInfo> {
  return invoke<RuntimeInfo>('detect_runtime')
}

export async function saveRuntimeSettingsCommand(
  pythonPath: string,
  envFilePath?: string,
): Promise<RuntimeInfo> {
  return invoke<RuntimeInfo>('save_runtime_settings', { pythonPath, envFilePath })
}

export async function checkAppUpdate(): Promise<Update | null> {
  return check()
}

export async function relaunchApp(): Promise<void> {
  await relaunch()
}

export async function runDoctorCommand(): Promise<DoctorResult> {
  return invoke<DoctorResult>('run_doctor')
}

export async function previewLyricsFileCommand(path: string): Promise<LyricsPreviewResult> {
  return invoke<LyricsPreviewResult>('preview_lyrics_file', { path })
}

export async function startAlignCommand(request: StartAlignRequest): Promise<void> {
  return invoke<void>('start_align', { request })
}

export async function stopAlignCommand(force: boolean): Promise<StopAlignResult> {
  return invoke<StopAlignResult>('stop_align', { force })
}

export async function subscribeAlignEvents(handlers: {
  onGpu: (payload: [number, number]) => void
  onProgress: (payload: AlignProgressEvent) => void
  onLog: (payload: AlignLogEvent) => void
  onFinished: (payload: AlignFinishedEvent) => void
}): Promise<() => void> {
  const listeners: Array<() => void> = []
  const dispose = () => listeners.forEach(unlisten => unlisten())
  try {
    listeners.push(await listen<AlignProgressEvent>('align://progress', e => handlers.onProgress(e.payload)))
    listeners.push(await listen<AlignLogEvent>('align://log', e => handlers.onLog(e.payload)))
    listeners.push(await listen<AlignFinishedEvent>('align://finished', e => handlers.onFinished(e.payload)))
    listeners.push(await listen<[number, number]>('align://gpu', e => handlers.onGpu(e.payload)))
    return dispose
  } catch (err) {
    dispose()
    throw err
  }
}

export function localFileToAssetUrl(filePath: string): string {
  return convertFileSrc(filePath)
}

export async function pickProjectFile(): Promise<string | null> {
  const selected = await open({
    title: '打开歌词工程文件',
    multiple: false,
    filters: [
      { name: '歌词打轴工程', extensions: ['lyric.json', 'pjsk.json', 'json'] },
    ],
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickSaveProjectPath(defaultPath?: string): Promise<string | null> {
  const selected = await save({
    title: '保存歌词工程文件',
    defaultPath,
    filters: [
      { name: '歌词打轴工程', extensions: ['lyric.json'] },
    ],
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickTrackTextFile(label: string): Promise<string | null> {
  const selected = await open({
    title: `选择${label}文件`,
    multiple: false,
    filters: [{ name: '纯文本歌词', extensions: ['txt', 'lrc'] }],
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickMediaFile(): Promise<string | null> {
  const selected = await open({
    title: '选择音频或视频文件',
    multiple: false,
    filters: [
      { name: '音视频文件', extensions: ['mp4', 'mkv', 'mov', 'webm', 'wav', 'mp3', 'm4a', 'flac', 'aac', 'ogg'] },
    ],
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickExportDirectory(defaultPath?: string): Promise<string | null> {
  const selected = await open({
    title: '选择字幕导出目录',
    directory: true,
    multiple: false,
    defaultPath,
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickPythonExecutable(defaultPath?: string): Promise<string | null> {
  const selected = await open({
    title: '选择 Python 解释器可执行文件',
    multiple: false,
    defaultPath,
    filters: [{ name: 'Python 解释器', extensions: ['exe'] }],
  })
  return typeof selected === 'string' ? selected : null
}

export async function pickEnvFile(defaultPath?: string): Promise<string | null> {
  const selected = await open({
    title: '选择模型路径配置文件（.env）',
    multiple: false,
    defaultPath,
  })
  return typeof selected === 'string' ? selected : null
}

export async function subscribeDragDrop(
  handler: (payload: DragDropPayload) => void,
): Promise<() => void> {
  const webview = getCurrentWebview()
  return webview.onDragDropEvent((event) => {
    const p = event.payload
    if (p.type === 'enter') {
      handler({ type: 'enter', paths: p.paths, position: p.position })
    } else if (p.type === 'over') {
      handler({ type: 'over', position: p.position })
    } else if (p.type === 'drop') {
      handler({ type: 'drop', paths: p.paths, position: p.position })
    } else {
      handler({ type: 'leave' })
    }
  })
}

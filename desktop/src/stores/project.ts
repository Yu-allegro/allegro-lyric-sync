import { ask } from '@tauri-apps/plugin-dialog'
import { isTauri } from '@tauri-apps/api/core'
import { analyzeTimingStructure, LOW_CONFIDENCE_THRESHOLD } from '../utils/diagnostics'
import { draftFor } from '../utils/drafts'
import { readPlayback } from '../utils/playback'
import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import type { Update } from '@tauri-apps/plugin-updater'
import {
  checkAppUpdate,
  checkExportConflictsCommand,
  checkMediaStatusCommand,
  detectRuntimeCommand,
  diagnoseProjectTimingCommand,
  exportProjectCommand,
  importTrackFileCommand,
  localFileToAssetUrl,
  openFolderCommand,
  openProjectCommand,
  projectReuseError,
  pickMediaFile,
  pickProjectFile,
  pickSaveProjectPath,
  pickTrackTextFile,
  prepareWaveformCommand,
  previewLyricsFileCommand,
  realignLineCommand,
  relaunchApp,
  saveProjectCommand,
  saveRuntimeSettingsCommand,
  startAlignCommand,
  stopAlignCommand,
} from '../api/bridge'
import type {
  AlignDepth,
  AlignFinishedEvent,
  AlignStatus,
  AvailableUpdateInfo,
  DiagnosticFinding,
  DiagnosticReport,
  DiagnosticsFilter,
  DiagnosticSeverity,
  ExportFormatKey,
  LineRealignCandidate,
  LyricProject,
  RuntimeInfo,
  ModelReport,
  Segment,
  WaveformPayload,
  WorkbenchTab,
} from '../types/project'
import { validateAlignForm } from '../utils/alignValidation'
import type { DropTargetKey } from '../utils/dropRouting'
import {
  loadAlignPrefs,
  loadRecentProjects,
  recordRecentProject,
  removeRecentProject,
  saveAlignPrefs,
  type RecentProjectItem,
} from '../utils/preferences'
import {
  TimingHistory,
  cloneSegments,
  fillTextGaps,
  formatIndexRange,
  nudgeSegment,
  shiftSegments,
  updateSegmentTiming,
} from '../utils/timing'

export { LOW_CONFIDENCE_THRESHOLD }

export type PlayMode = 'idle' | 'line' | 'continuous'

export interface PlayRequest {
  id: number
  mode: 'line' | 'continuous'
  startTime: number
  stopTime: number | null
}

export const useProjectStore = defineStore('project', () => {
  const filePath = ref<string>('')
  const project = ref<LyricProject | null>(null)
  const dirty = ref(false)
  const wordMode = ref(false)
  const editRevision = ref(0)
  const pendingAction = ref('')
  const guarding = ref(false)
  type Decision = 'save' | 'discard' | 'cancel'
  let decide: ((choice: Decision) => void) | undefined

  function resolveUnsaved(choice: Decision) {
    decide?.(choice)
    decide = undefined
    pendingAction.value = ''
  }

  async function guardProject(action: string) {
    if (guarding.value || downloadingUpdate.value || alignStatus.value !== 'idle') return false
    if (!dirty.value || !project.value) return true
    guarding.value = true
    try {
      const choice = await new Promise<Decision>(resolve => {
        decide = resolve
        pendingAction.value = action
      })
      if (choice === 'save') return await saveProject()
      return choice === 'discard'
    } finally {
      guarding.value = false
    }
  }

  async function discardForExit() {
    if (!dirty.value) return
    clearTimeout(draftTimer)
    await draftFor(filePath.value, null).catch(draftError)
    dirty.value = false
  }
  const mediaExists = ref(false)
  const reuseError = ref('')

  const selectedIndices = ref<number[]>([])
  const activeIndex = ref<number | null>(null)
  const selectionAnchor = ref<number | null>(null)

  const lowConfidenceOnly = ref(false)
  const searchQuery = ref('')

  const waveform = ref<WaveformPayload | null>(null)
  const waveformLoading = ref(false)
  const waveformError = ref('')
  const audioSrc = ref('')

  const playback = readPlayback()
  const playbackRate = ref(playback.rate)
  const lightMode = ref(playback.light)
  const loopActiveLine = ref(false)
  watch([playbackRate, lightMode], ([rate, light]) => {
    try {
      localStorage.setItem('allegro.playback', JSON.stringify({ rate, light }))
    } catch {
      setStatus('无法保存试听与渲染偏好', 'warning')
    }
  })

  const playhead = ref(0)
  const isPlaying = ref(false)
  const playMode = ref<PlayMode>('idle')
  const playRequest = ref<PlayRequest | null>(null)
  const stopRequestId = ref(0)

  const history = new TimingHistory(60)
  const historyTick = ref(0)

  const activeTab = ref<WorkbenchTab>('align')
  const runtime = ref<RuntimeInfo | null>(null)
  const savedPrefs = loadAlignPrefs()
  const alignForm = ref({
    mediaPath: '',
    lyricsPath: '',
    lyricsCount: 0,
    lyricsSample: [] as string[],
    lyricsError: '',
    romajiPath: '',
    romajiCount: null as number | null,
    romajiError: '',
    zhPath: '',
    zhCount: null as number | null,
    zhError: '',
    enPath: '',
    enCount: null as number | null,
    enError: '',
    depth: savedPrefs.depth as AlignDepth,
    tracks: savedPrefs.tracks,
    formats: [...savedPrefs.formats] as ExportFormatKey[],
    outdir: savedPrefs.outdir,
    spectralSnap: savedPrefs.spectralSnap,
    qwenRescue: savedPrefs.qwenRescue,
    mmsEnabled: savedPrefs.mmsEnabled,
    autoExport: savedPrefs.autoExport,
    openWhenDone: savedPrefs.openWhenDone,
  })
  const recentProjects = ref<RecentProjectItem[]>(loadRecentProjects())
  const alignStatus = ref<AlignStatus>('idle')
  const installing = ref(false)
  const modelReport = ref<ModelReport | null>(null)
  const gpuUsage = ref<{ used: number; total: number; peak: number } | null>(null)
  function recordGpu([used, total]: [number, number]) {
    if (alignStatus.value === 'idle' || used < 0 || used > total || total <= 0) return
    gpuUsage.value = { used, total, peak: Math.max(gpuUsage.value?.peak ?? 0, used) }
  }
  const alignStage = ref('')
  const alignPercent = ref(0)
  const alignElapsedSec = ref(0)
  const alignLogs = ref<Array<{ id: number; level: string; message: string }>>([])
  const alignError = ref('')
  const lastExportedFiles = ref<string[]>([])
  const dragHoverTarget = ref<DropTargetKey | null>(null)
  let nextLogId = 1

  const availableUpdate = ref<AvailableUpdateInfo | null>(null)
  const checkingUpdate = ref(false)
  const downloadingUpdate = ref(false)
  const downloadPercent = ref(0)
  const updateStatusText = ref('')
  let pendingUpdateHandle: Update | null = null

  watch(
    () => [
      alignForm.value.depth,
      alignForm.value.tracks,
      alignForm.value.formats.join(','),
      alignForm.value.outdir,
      alignForm.value.spectralSnap,
      alignForm.value.qwenRescue,
      alignForm.value.mmsEnabled,
      alignForm.value.autoExport,
      alignForm.value.openWhenDone,
    ],
    () => {
      saveAlignPrefs({
        depth: alignForm.value.depth,
        tracks: alignForm.value.tracks,
        formats: [...alignForm.value.formats],
        outdir: alignForm.value.outdir,
        spectralSnap: alignForm.value.spectralSnap,
        qwenRescue: alignForm.value.qwenRescue,
        mmsEnabled: alignForm.value.mmsEnabled,
        autoExport: alignForm.value.autoExport,
        openWhenDone: alignForm.value.openWhenDone,
      })
    },
  )

  const statusTone = ref<'info' | 'success' | 'warning' | 'error'>('info')
  const statusMessage = ref('选择音视频与日文歌词即可开始 AI 自动打轴，或拖入已有工程文件调轴')

  const segments = computed<Segment[]>(() => project.value?.outcome?.segments ?? [])
  const diagnosticsReport = ref<DiagnosticReport | null>(null)
  const diagnosticsFilter = ref<DiagnosticsFilter>('all')
  const reviewedLineIndices = ref<number[]>([])
  const focusedWordIndex = ref<number | null>(null)
  const flaggedLineIndices = computed(() => diagnosticsReport.value?.summary.flaggedLineIndices ?? [])
  const isLineReviewed = (index: number) => reviewedLineIndices.value.includes(index)
  const unresolvedFlaggedLineIndices = computed(() =>
    flaggedLineIndices.value.filter(i => !isLineReviewed(i)))

  const diagnosticsMaps = computed(() => {
    const lines = new Map<number, DiagnosticFinding[]>()
    const words = new Map<string, DiagnosticFinding[]>()
    for (const finding of diagnosticsReport.value?.findings ?? []) {
      const { lineIndex, wordIndex } = finding
      if (!lines.has(lineIndex)) lines.set(lineIndex, [])
      lines.get(lineIndex)!.push(finding)
      if (wordIndex !== undefined) {
        const key = `${lineIndex}:${wordIndex}`
        if (!words.has(key)) words.set(key, [])
        words.get(key)!.push(finding)
      }
    }
    return { lines, words }
  })
  const lineDiagnosticsMap = computed(() => diagnosticsMaps.value.lines)
  const wordDiagnosticsMap = computed(() => diagnosticsMaps.value.words)
  const findingsForLine = (i: number) => lineDiagnosticsMap.value.get(i) ?? []
  const findingsForWord = (i: number, j: number) => wordDiagnosticsMap.value.get(`${i}:${j}`) ?? []
  function lineMaxSeverity(index: number): DiagnosticSeverity | null {
    const findings = findingsForLine(index)
    if (findings.some(f => f.severity === 'error')) return 'error'
    if (findings.some(f => f.severity === 'warning')) return 'warning'
    return findings.length ? 'info' : null
  }

  function toggleLineReviewed(index: number) {
    if (isLineReviewed(index)) reviewedLineIndices.value = reviewedLineIndices.value.filter(i => i !== index)
    else reviewedLineIndices.value.push(index)
  }

  function jumpToIssue(direction: 'next' | 'prev') {
    const indices = unresolvedFlaggedLineIndices.value
    if (!indices.length) return
    const forward = direction === 'next'
    const ordered = forward ? indices : [...indices].reverse()
    const current = activeIndex.value
    const index = ordered.find(i => current === null || (forward ? i > current : i < current)) ?? ordered[0]
    selectRow(index, { syncPlayhead: true })
    const word = findingsForLine(index)[0]?.wordIndex
    focusedWordIndex.value = word ?? null
    const wordStart = word !== undefined ? segments.value[index]?.words?.[word]?.start : undefined
    if (typeof wordStart === 'number' && Number.isFinite(wordStart)) playhead.value = wordStart
  }

  let diagnosticsVersion = 0
  let diagnosticsTimer: ReturnType<typeof setTimeout> | undefined
  function refreshDiagnostics() {
    clearTimeout(diagnosticsTimer)
    const version = ++diagnosticsVersion
    if (!project.value) {
      diagnosticsReport.value = null
      return
    }
    const media = project.value.paths?.media
    const available = mediaExists.value && !!media?.trim()
    const native = available && isTauri()
    const snapshot = segments.value
    diagnosticsReport.value = analyzeTimingStructure(snapshot, available ? {
      acousticStatus: 'unavailableNoVocals',
      acousticNote: native ? '正在检查分离人声缓存。' : '预览模式仅检查字幕时间和置信度。',
    } : {})
    if (!native) return
    diagnosticsTimer = setTimeout(async () => {
      try {
        const report = await diagnoseProjectTimingCommand(snapshot, media)
        if (version === diagnosticsVersion && report) diagnosticsReport.value = report
      } catch {
        if (version === diagnosticsVersion && diagnosticsReport.value) {
          diagnosticsReport.value.acousticStatus = 'unavailableUnreadable'
          diagnosticsReport.value.acousticNote = '人声检查失败，已保留字幕时间和置信度检查结果。'
        }
      }
    }, 200)
  }

  watch(project, () => {
    waveformVersion++
    reviewedLineIndices.value = []
    diagnosticsFilter.value = 'all'
    lowConfidenceOnly.value = false
    focusedWordIndex.value = null
  }, { flush: 'sync' })
  watch(activeIndex, () => { focusedWordIndex.value = null }, { flush: 'sync' })
  // Loading, committing timing and moving through history all replace the segment array.
  watch([segments, mediaExists, () => project.value?.paths?.media], refreshDiagnostics, { flush: 'sync' })

  const projectName = computed(() => {
    if (filePath.value) {
      const parts = filePath.value.replace(/\\/g, '/').split('/')
      return parts[parts.length - 1] || filePath.value
    }
    const media = project.value?.paths.media
    if (media) {
      const parts = media.replace(/\\/g, '/').split('/')
      return parts[parts.length - 1] || '未命名工程'
    }
    return '未命名工程'
  })

  const canUndo = computed(() => {
    void historyTick.value
    return history.canUndo
  })
  const canRedo = computed(() => {
    void historyTick.value
    return history.canRedo
  })
  const undoLabel = computed(() => {
    void historyTick.value
    return history.undoLabel
  })
  const redoLabel = computed(() => {
    void historyTick.value
    return history.redoLabel
  })

  const lowConfidenceCount = computed(() =>
    segments.value.filter(
      (s) => typeof s.confidence === 'number' && s.confidence < LOW_CONFIDENCE_THRESHOLD,
    ).length,
  )

  const selectedAdjacentGapCount = computed(() => {
    const ordered = [...selectedIndices.value].sort((a, b) => a - b)
    let count = 0
    for (let k = 0; k + 1 < ordered.length; k++) {
      if (ordered[k + 1] !== ordered[k] + 1) continue
      const a = segments.value[ordered[k]]
      const b = segments.value[ordered[k + 1]]
      if (a && b && b.start - a.end > 1e-3) count++
    }
    return count
  })

  function setStatus(
    message: string,
    tone: 'info' | 'success' | 'warning' | 'error' = 'info',
  ) {
    statusMessage.value = message
    statusTone.value = tone
  }

  function effectiveRomaji(index: number): string {
    const manual = project.value?.texts.romaji?.[index]?.trim()
    if (manual) return manual
    const auto = segments.value[index]?.pron?.romaji
    return typeof auto === 'string' ? auto : ''
  }

  function effectiveZh(index: number): string {
    return project.value?.texts.zh?.[index] ?? ''
  }

  function effectiveEn(index: number): string {
    return project.value?.texts.en?.[index] ?? ''
  }

  function isLowConfidence(index: number): boolean {
    const c = segments.value[index]?.confidence
    return typeof c === 'number' && c < LOW_CONFIDENCE_THRESHOLD
  }

  const filteredIndices = computed(() => {
    const q = searchQuery.value.trim().toLowerCase()
    const out: number[] = []
    for (let i = 0; i < segments.value.length; i++) {
      const filter = diagnosticsFilter.value
      if ((lowConfidenceOnly.value || filter === 'lowConfidence') && !isLowConfidence(i)) continue
      if (filter === 'issues' && !lineDiagnosticsMap.value.has(i)) continue
      if (filter === 'errors' && lineMaxSeverity(i) !== 'error') continue
      if (q) {
        const ja = (segments.value[i].text || '').toLowerCase()
        const ro = effectiveRomaji(i).toLowerCase()
        const zh = effectiveZh(i).toLowerCase()
        const en = effectiveEn(i).toLowerCase()
        if (!ja.includes(q) && !ro.includes(q) && !zh.includes(q) && !en.includes(q)) {
          continue
        }
      }
      out.push(i)
    }
    return out
  })

  let base = ''
  let draftTimer: ReturnType<typeof setTimeout> | undefined
  function markEdited() {
    dirty.value = true
    editRevision.value++
  }
  function draftError() {
    setStatus('暂存不可用，请按 Ctrl+S 手动保存工程', 'warning')
  }
  function flushDraft() {
    clearTimeout(draftTimer)
    if (!dirty.value || !project.value) return
    void draftFor(filePath.value, {
      savedAt: Date.now(), base, project: JSON.parse(JSON.stringify(project.value)),
    }).catch(draftError)
  }
  watch([editRevision, dirty], () => {
    clearTimeout(draftTimer)
    if (dirty.value) draftTimer = setTimeout(flushDraft, 1500)
  })

  async function recoverDraft(path: string, original: string) {
    try {
      const draft = await draftFor(path)
      if (!draft || draft.base !== original || JSON.stringify(draft.project) === original) return
      const time = new Date(draft.savedAt).toLocaleString()
      const name = draft.project.paths.media.split(/[\\/]/).pop() || '未命名工程'
      if (await ask(`发现「${name}」在 ${time} 的未保存暂存，是否恢复？`,
        { title: '恢复工程', okLabel: '恢复', cancelLabel: '忽略' })) return draft.project
      void draftFor(path, null).catch(draftError)
    } catch {
      draftError()
    }
  }

  async function recoverUnnamed() {
    const recovered = await recoverDraft('', '')
    if (!recovered || project.value || alignStatus.value !== 'idle') return
    const error = recovered.outcome ? await projectReuseError(recovered) : ''
    if (!project.value && alignStatus.value === 'idle') loadEditor('', recovered, true, false, error)
  }

  let waveformVersion = 0
  async function refreshWaveform(mediaPath: string) {
    const version = ++waveformVersion
    stopAudio()
    waveformLoading.value = false
    waveform.value = null
    audioSrc.value = ''
    waveformError.value = ''
    if (!mediaPath.trim()) {
      mediaExists.value = false
      refreshDiagnostics()
      return
    }
    waveformLoading.value = true
    try {
      const status = await checkMediaStatusCommand(mediaPath)
      if (version !== waveformVersion) return
      mediaExists.value = status.exists
      if (!status.exists) {
        waveformError.value = '未找到关联音视频文件，可点击「重新定位音视频」恢复试听，仍可直接编辑与导出字幕。'
        return
      }
      const data = await prepareWaveformCommand(mediaPath)
      if (version !== waveformVersion) return
      waveform.value = data
      audioSrc.value = localFileToAssetUrl(data.wavPath)
    } catch (err) {
      if (version !== waveformVersion) return
      waveformError.value = err instanceof Error ? err.message : String(err)
    } finally {
      if (version === waveformVersion) {
        waveformLoading.value = false
        refreshDiagnostics()
      }
    }
  }

  async function openProjectFromPath(path: string) {
    stopAudio()
    const res = await openProjectCommand(path)
    const original = JSON.stringify(res.project)
    // A dirty editor reaches this point only after the user chooses to discard.
    const discard = dirty.value
    const previous = filePath.value
    const recovered = discard && previous === res.path ? undefined : await recoverDraft(res.path, original)
    const error = recovered?.outcome ? await projectReuseError(recovered) : res.reuseError
    if (discard) void draftFor(previous, null).catch(draftError)
    base = original
    loadEditor(res.path, recovered ?? res.project, !!recovered, res.mediaExists, error)
    recentProjects.value = recordRecentProject(res.path)
  }

  function loadEditor(path: string, data: LyricProject, restored: boolean, exists: boolean, error: string) {
    filePath.value = path
    project.value = data
    dirty.value = restored
    if (restored) editRevision.value++
    mediaExists.value = exists
    reuseError.value = error
    history.clear()
    historyTick.value++
    wordMode.value = false
    lowConfidenceOnly.value = false
    searchQuery.value = ''

    const segCount = data.outcome?.segments.length ?? 0
    if (segCount > 0) {
      selectedIndices.value = [0]
      activeIndex.value = 0
      selectionAnchor.value = 0
      playhead.value = data.outcome!.segments[0].start
    } else {
      selectedIndices.value = []
      activeIndex.value = null
      selectionAnchor.value = null
      playhead.value = 0
    }

    setStatus(`已载入工程「${projectName.value}」，共 ${segCount} 句歌词`, 'success')
    if (restored) setStatus('已恢复暂存，请确认后保存工程', 'success')
    activeTab.value = 'edit'
    void refreshWaveform(data.paths.media)
  }

  async function openProjectDialog(): Promise<boolean> {
    const selected = await pickProjectFile()
    if (!selected) return false
    try {
      await openProjectFromPath(selected)
      return true
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
      return false
    }
  }

  async function saveSnapshot(path: string) {
    const previous = filePath.value
    const current = project.value!
    const snapshot = JSON.stringify(current)
    await saveProjectCommand(path, JSON.parse(snapshot))
    if (project.value !== current || previous !== filePath.value) return false
    clearTimeout(draftTimer)
    base = snapshot
    filePath.value = path
    void draftFor(previous, null).catch(draftError)
    if (previous !== path) void draftFor(path, null).catch(draftError)
    dirty.value = JSON.stringify(current) !== snapshot
    if (dirty.value) {
      flushDraft()
      setStatus('保存期间有新修改，请再次保存', 'warning')
    }
    return !dirty.value
  }

  async function saveProject(): Promise<boolean> {
    if (!project.value) return false
    if (!filePath.value) {
      return saveProjectAs()
    }
    try {
      if (!await saveSnapshot(filePath.value)) return false
      recentProjects.value = recordRecentProject(filePath.value)
      setStatus(`工程已保存：${projectName.value}`, 'success')
      return true
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
      return false
    }
  }

  async function saveProjectAs(): Promise<boolean> {
    if (!project.value) return false
    const stem =
      project.value.paths.media
        ?.replace(/\\/g, '/')
        .split('/')
        .pop()
        ?.replace(/\.[^.]+$/, '') || '字幕工程'
    const defaultTarget = filePath.value || `${stem}.lyric.json`
    const chosen = await pickSaveProjectPath(defaultTarget)
    if (!chosen) return false
    try {
      if (!await saveSnapshot(chosen)) return false
      recentProjects.value = recordRecentProject(chosen)
      setStatus(`工程已另存为：${projectName.value}`, 'success')
      return true
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
      return false
    }
  }

  async function relinkMedia() {
    if (!project.value) return
    const current = project.value
    const chosen = await pickMediaFile()
    if (!chosen || current !== project.value) return
    try {
      const status = await checkMediaStatusCommand(chosen)
      if (current !== project.value) return
      if (!status.exists) throw new Error('所选文件不存在，原工程未修改')
      const old = current.aligned_media
      if (current.outcome && (old.size == null || old.mtime_ns == null ||
          old.size !== status.identity.size || String(old.mtime_ns) !== String(status.identity.mtime_ns))) {
        throw new Error('文件大小或修改时间与原音频不符，已保留原工程。请在自动打轴页为新文件重新打轴。')
      }
      const candidate = { ...current, paths: { ...current.paths, media: chosen },
        aligned_media: current.outcome ? status.identity : old }
      const error = current.outcome ? await projectReuseError(candidate) : ''
      if (project.value !== current) return
      current.paths.media = chosen
      current.aligned_media = candidate.aligned_media
      reuseError.value = error
      markEdited()
      setStatus('已重新关联音视频文件，正在生成试听波形…', 'info')
      await refreshWaveform(chosen)
      if (!waveformError.value) {
        setStatus('音视频关联成功，波形与试听已就绪', 'success')
      }
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
    }
  }

  async function importTrack(trackKey: 'romaji' | 'zh' | 'en', path?: string) {
    if (!project.value) return
    const labels = { romaji: '手工罗马音', zh: '中文字幕', en: '英文字幕' }
    const chosen = path || (await pickTrackTextFile(labels[trackKey]))
    if (!chosen) return
    try {
      const lines = await importTrackFileCommand(chosen)
      const expected = project.value.texts.ja.length
      if (lines.length !== expected) {
        setStatus(
          `${labels[trackKey]}共 ${lines.length} 行，与日文歌词（${expected} 行）数量不一致，请先对齐行数后再导入`,
          'error',
        )
        return
      }
      project.value.paths[trackKey] = chosen
      project.value.texts[trackKey] = lines
      markEdited()
      setStatus(`已导入${labels[trackKey]}（${lines.length} 行）`, 'success')
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
    }
  }

  function updateRowText(index: number, field: 'romaji' | 'zh' | 'en', value: string) {
    if (!project.value || index < 0 || index >= project.value.texts.ja.length) return
    const count = project.value.texts.ja.length
    if (field === 'romaji') {
      const auto = segments.value[index]?.pron?.romaji ?? ''
      if (project.value.texts.romaji === null) {
        if (value.trim() === '' || value === auto) return
        project.value.texts.romaji = Array.from({ length: count }, () => '')
      }
      if (project.value.texts.romaji[index] === value) return
      project.value.texts.romaji[index] = value
      markEdited()
      return
    }

    if (project.value.texts[field] === null) {
      if (value === '') return
      project.value.texts[field] = Array.from({ length: count }, () => '')
    }
    if (project.value.texts[field]![index] === value) return
    project.value.texts[field]![index] = value
    markEdited()
  }

  function selectRow(
    index: number,
    options: { toggle?: boolean; range?: boolean; syncPlayhead?: boolean } = {},
  ) {
    if (index < 0 || index >= segments.value.length) return
    const { toggle = false, range = false, syncPlayhead = false } = options
    if (range && selectionAnchor.value !== null) {
      const lo = Math.min(selectionAnchor.value, index)
      const hi = Math.max(selectionAnchor.value, index)
      const next: number[] = []
      for (let i = lo; i <= hi; i++) next.push(i)
      selectedIndices.value = next
      activeIndex.value = index
    } else if (toggle) {
      const set = new Set(selectedIndices.value)
      if (set.has(index)) {
        set.delete(index)
      } else {
        set.add(index)
      }
      const next = Array.from(set).sort((a, b) => a - b)
      selectedIndices.value = next
      activeIndex.value = set.has(index) ? index : next[0] ?? null
      selectionAnchor.value = index
    } else {
      selectedIndices.value = [index]
      activeIndex.value = index
      selectionAnchor.value = index
    }

    if (syncPlayhead && segments.value[index]) {
      playhead.value = segments.value[index].start
    }
  }

  function setSelectedRange(indices: number[], primary?: number | null) {
    const valid = Array.from(
      new Set(indices.filter((i) => i >= 0 && i < segments.value.length)),
    ).sort((a, b) => a - b)
    selectedIndices.value = valid
    activeIndex.value =
      primary != null && valid.includes(primary) ? primary : (valid[0] ?? null)
    if (activeIndex.value !== null) {
      selectionAnchor.value = activeIndex.value
    }
  }

  function selectAllRows() {
    if (!filteredIndices.value.length) return
    setSelectedRange(filteredIndices.value, activeIndex.value)
  }

  let currentRealignRequestId = 0
  const lineRealignPending = ref<{ lineIndex: number; baseRevision: number; requestId: number } | null>(null)
  const lineRealignCandidate = ref<LineRealignCandidate | null>(null)
  const lineRealignError = ref('')

  function cancelLineRealign() {
    currentRealignRequestId++
    lineRealignPending.value = null
    lineRealignCandidate.value = null
    lineRealignError.value = ''
  }

  watch([project, editRevision], cancelLineRealign, { flush: 'sync' })
  watch(activeIndex, index => {
    const target = lineRealignPending.value?.lineIndex ?? lineRealignCandidate.value?.lineIndex
    if (lineRealignError.value || (target !== undefined && target !== index)) cancelLineRealign()
  }, { flush: 'sync' })

  async function requestLineRealign(index?: number) {
    const target = index ?? activeIndex.value
    if (target === null || !project.value) return
    const seg = segments.value[target]
    if (!seg) return
    const mediaPath = project.value.paths.media
    if (!mediaExists.value || !mediaPath.trim()) {
      return setStatus('请先关联有效音视频文件后再尝试单句重算', 'warning')
    }
    if (alignStatus.value !== 'idle') {
      return setStatus('正在执行整曲打轴，请等待完成后再使用单句重算', 'warning')
    }

    const requestId = ++currentRealignRequestId
    const baseRevision = editRevision.value
    lineRealignPending.value = { lineIndex: target, baseRevision, requestId }
    lineRealignCandidate.value = null
    lineRealignError.value = ''
    const original = cloneSegments([seg])[0]
    let res
    try {
      res = await realignLineCommand({
        segment: original, mediaPath, language: 'ja',
        floorSec: target > 0 ? segments.value[target - 1].end : 0,
        ceilSec: target + 1 < segments.value.length ? segments.value[target + 1].start : null,
      })
    } catch (err) {
      if (requestId !== currentRealignRequestId) return
      lineRealignPending.value = null
      lineRealignError.value = err instanceof Error ? err.message : String(err)
      return setStatus(lineRealignError.value, 'warning')
    }
    if (requestId !== currentRealignRequestId) return
    lineRealignPending.value = null
    if (!project.value?.outcome || editRevision.value !== baseRevision || !segments.value[target]) {
      return setStatus('重算期间时间轴已改动，已放弃过期候选结果')
    }
    if (res.status !== 'ok' || !res.candidate) {
      lineRealignError.value = res.message || '单句重算未生成有效结果'
      return setStatus(lineRealignError.value, 'warning')
    }
    const candidate = res.candidate
    lineRealignCandidate.value = {
      lineIndex: target, baseRevision, original, candidate, audioSource: res.audioSource,
      oldStart: res.oldStart ?? original.start, oldEnd: res.oldEnd ?? original.end,
      newStart: res.newStart ?? candidate.start, newEnd: res.newEnd ?? candidate.end,
      windowStart: res.windowStart, windowEnd: res.windowEnd,
      wordCount: res.wordCount ?? candidate.words?.length ?? 0,
      pronPreserved: res.pronPreserved,
    }
    setStatus('已生成单句重算候选，请试听后决定是否应用')
  }

  function auditionLineRealignCandidate() {
    const cand = lineRealignCandidate.value
    if (cand && audioSrc.value) playActiveLine({ start: cand.newStart, end: cand.newEnd })
  }

  function applyLineRealignCandidate() {
    const cand = lineRealignCandidate.value
    if (!cand || !project.value?.outcome) return
    if (editRevision.value !== cand.baseRevision || !segments.value[cand.lineIndex]) {
      cancelLineRealign()
      return setStatus('时间轴已发生改动，已放弃过期候选结果', 'warning')
    }
    const next = cloneSegments(segments.value)
    next[cand.lineIndex] = cloneSegments([cand.candidate])[0]
    // commitTiming increments editRevision and synchronously clears the preview.
    commitTiming(`重算第 ${cand.lineIndex + 1} 行`, next)
  }

  function commitTiming(
    label: string,
    nextSegments: Segment[],
    beforeOverride?: Segment[],
    feedback?: string,
  ) {
    if (!project.value?.outcome) return
    const before = beforeOverride ?? project.value.outcome.segments
    history.push(label, before)
    historyTick.value++
    project.value.outcome.segments = cloneSegments(nextSegments)
    markEdited()
    setStatus(feedback || `已完成：${label}`, 'success')
  }

  function nudgeActiveLine(startDelta: number, endDelta: number) {
    if (activeIndex.value === null || !project.value?.outcome) return
    const idx = activeIndex.value
    const segs = project.value.outcome.segments
    const next = nudgeSegment(segs, idx, { startDelta, endDelta })
    if (next[idx].start === segs[idx].start && next[idx].end === segs[idx].end) return
    const actionName =
      Math.abs(startDelta - endDelta) < 1e-9
        ? `平移第 ${idx + 1} 行`
        : startDelta !== 0
          ? `微调第 ${idx + 1} 行开始时间`
          : `微调第 ${idx + 1} 行结束时间`
    commitTiming(actionName, next)
  }

  function updateLineTimingStrict(index: number, start: number, end: number) {
    if (!project.value?.outcome) return
    const segs = project.value.outcome.segments
    const next = updateSegmentTiming(segs, index, start, end, {
      preventOverlap: true,
      strict: true,
    })
    if (next[index].start === segs[index].start && next[index].end === segs[index].end) return
    commitTiming(`修改第 ${index + 1} 行时间`, next)
  }

  function snapActiveBoundary(edge: 'start' | 'end') {
    if (activeIndex.value === null || !project.value?.outcome) return
    const idx = activeIndex.value
    const segs = project.value.outcome.segments
    const cur = segs[idx]
    if (!cur) return
    const targetStart = edge === 'start' ? playhead.value : cur.start
    const targetEnd = edge === 'end' ? playhead.value : cur.end
    try {
      const next = updateSegmentTiming(segs, idx, targetStart, targetEnd, {
        preventOverlap: true,
        strict: true,
      })
      if (next[idx].start === cur.start && next[idx].end === cur.end) return
      commitTiming(
        edge === 'start' ? `对齐第 ${idx + 1} 行开始到指针` : `对齐第 ${idx + 1} 行结束到指针`,
        next,
      )
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'warning')
    }
  }

  function fillSelectedGaps() {
    if (!project.value?.outcome) return
    if (selectedIndices.value.length < 2) {
      setStatus('请先按住 Shift / Ctrl 多选或框选至少两句相邻歌词', 'warning')
      return
    }
    const segs = project.value.outcome.segments
    const { segments: next, report } = fillTextGaps(segs, {
      maxGap: null,
      keepGap: 0,
      indices: selectedIndices.value,
    })
    if (report.filledCount === 0) {
      setStatus('所选相邻句之间没有需要填补的空隙', 'info')
      return
    }
    const rangeLabel = formatIndexRange(selectedIndices.value)
    commitTiming(
      `填充选中空隙（${rangeLabel}）`,
      next,
      segs,
      `已填补 ${report.filledCount} 处句间空隙，共延伸 ${report.totalFilledSeconds.toFixed(2)} 秒`,
    )
  }

  function applyBatchGapFill(options: {
    scope: 'all' | 'selected' | 'fromActive'
    maxGap: number | null
    keepGap: number
  }) {
    if (!project.value?.outcome) return
    const segs = project.value.outcome.segments
    const startIndex = options.scope === 'fromActive' && activeIndex.value !== null ? activeIndex.value : 0
    const indices = options.scope === 'selected' ? selectedIndices.value : null
    const { segments: next, report } = fillTextGaps(segs, {
      maxGap: options.maxGap,
      keepGap: options.keepGap,
      startIndex,
      indices,
    })
    if (report.filledCount === 0) {
      setStatus('当前条件下没有可填补的空隙', 'info')
      return
    }
    commitTiming(
      '批量填补空隙',
      next,
      segs,
      `已填补 ${report.filledCount} 处空隙（累计 ${report.totalFilledSeconds.toFixed(2)} 秒${report.skippedLongCount ? `，保留长间奏 ${report.skippedLongCount} 处` : ''}）`,
    )
  }

  function applyShift(options: {
    deltaSeconds: number
    scope: 'all' | 'selected' | 'fromActive'
  }) {
    if (!project.value?.outcome) return
    const segs = project.value.outcome.segments
    const startIndex = options.scope === 'fromActive' && activeIndex.value !== null ? activeIndex.value : 0
    const indices = options.scope === 'selected' ? selectedIndices.value : null
    const next = shiftSegments(segs, options.deltaSeconds, { startIndex, indices })
    const first = indices?.[0] ?? startIndex
    if (!segs[first]) return
    const ms = Math.round((next[first].start - segs[first].start) * 1000)
    if (!ms) {
      setStatus('已到时间轴起点或偏移不足 1 毫秒，未修改时间', 'info')
      return
    }
    const sign = ms >= 0 ? `+${ms}` : `${ms}`
    commitTiming(`整体偏移 ${sign}ms`, next)
  }

  function undo() {
    if (!project.value?.outcome) return
    const res = history.undo(project.value.outcome.segments)
    if (!res) return
    historyTick.value++
    project.value.outcome.segments = res.segments
    markEdited()
    setStatus(`已撤销：${res.label}`, 'info')
  }

  function redo() {
    if (!project.value?.outcome) return
    const res = history.redo(project.value.outcome.segments)
    if (!res) return
    historyTick.value++
    project.value.outcome.segments = res.segments
    markEdited()
    setStatus(`已重做：${res.label}`, 'info')
  }

  function playActiveLine(span?: { start: number; end: number }) {
    if (!audioSrc.value) {
      setStatus('当前工程未关联可播放的音视频文件', 'warning')
      return
    }
    const idx = activeIndex.value ?? 0
    const seg = span ?? segments.value[idx]
    if (!seg) return
    playRequest.value = {
      id: (playRequest.value?.id ?? 0) + 1,
      mode: 'line',
      startTime: seg.start,
      stopTime: seg.end,
    }
  }

  function playContinuousFromPlayhead() {
    if (!audioSrc.value) {
      setStatus('当前工程未关联可播放的音视频文件', 'warning')
      return
    }
    playRequest.value = {
      id: (playRequest.value?.id ?? 0) + 1,
      mode: 'continuous',
      startTime: playhead.value,
      stopTime: null,
    }
  }

  function stopAudio() {
    stopRequestId.value += 1
    isPlaying.value = false
    playMode.value = 'idle'
  }

  type ExportSettings = Pick<LyricProject, 'tracks' | 'formats' | 'outdir'>

  function updateExportSettings(patch: Partial<ExportSettings>) {
    const current = project.value
    if (!current) return
    const { tracks = current.tracks, formats = current.formats, outdir = current.outdir } = patch
    const formatsChanged = formats.length !== current.formats.length ||
      formats.some((format, i) => format !== current.formats[i])
    if (tracks === current.tracks && outdir === current.outdir && !formatsChanged) return
    current.tracks = tracks
    current.outdir = outdir
    if (formatsChanged) current.formats = [...formats]
    markEdited()
  }

  async function checkExportConflicts(settings: ExportSettings): Promise<string[]> {
    if (!project.value) return []
    return checkExportConflictsCommand({ ...project.value, ...settings })
  }

  async function runExport(): Promise<string[]> {
    if (!project.value) throw new Error('尚未打开任何工程')
    if (project.value.outcome) {
      reuseError.value = await projectReuseError(project.value)
      if (reuseError.value) throw new Error(reuseError.value)
    }
    const written = await exportProjectCommand(project.value)
    setStatus(`已导出 ${written.length} 个字幕文件`, 'success')
    return written
  }

  async function openOutputFolder(path?: string) {
    const target =
      path ||
      project.value?.outdir ||
      project.value?.paths.media ||
      filePath.value
    if (!target) return
    await openFolderCommand(target)
  }

  const alignValidation = computed(() =>
    validateAlignForm({
      mediaPath: alignForm.value.mediaPath,
      lyricsPath: alignForm.value.lyricsPath,
      lyricsCount: alignForm.value.lyricsCount,
      lyricsError: alignForm.value.lyricsError,
      romajiPath: alignForm.value.romajiPath,
      romajiCount: alignForm.value.romajiCount,
      romajiError: alignForm.value.romajiError,
      zhPath: alignForm.value.zhPath,
      zhCount: alignForm.value.zhCount,
      zhError: alignForm.value.zhError,
      enPath: alignForm.value.enPath,
      enCount: alignForm.value.enCount,
      enError: alignForm.value.enError,
      tracks: alignForm.value.tracks,
      formats: alignForm.value.formats,
      runtimeReady: Boolean(runtime.value?.ready),
    }),
  )

  async function loadRuntime() {
    try {
      runtime.value = await detectRuntimeCommand()
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'warning')
    }
  }

  async function updateRuntimeOverrides(pythonPath: string, envFilePath?: string) {
    const next = await saveRuntimeSettingsCommand(pythonPath, envFilePath)
    runtime.value = next
    modelReport.value = null
    return next
  }

  function dismissRecentProject(path: string) {
    recentProjects.value = removeRecentProject(path)
  }

  async function checkForUpdates(silent = false) {
    if (checkingUpdate.value || downloadingUpdate.value) return
    checkingUpdate.value = true
    if (!silent) {
      updateStatusText.value = '正在连接 GitHub Releases 检查新版本…'
    }
    try {
      const update = await checkAppUpdate()
      if (update) {
        pendingUpdateHandle = update
        availableUpdate.value = {
          version: update.version,
          date: update.date,
          body: update.body,
        }
        updateStatusText.value = `发现新版本 v${update.version}`
      } else {
        pendingUpdateHandle = null
        availableUpdate.value = null
        if (!silent) {
          updateStatusText.value = '当前已是最新版本'
        }
      }
    } catch (err) {
      if (!silent) {
        const raw = err instanceof Error ? err.message : String(err)
        if (raw.includes('404') || raw.toLowerCase().includes('not found')) {
          updateStatusText.value = '暂未获取到可用的新版本安装包，请稍后再试或前往发布页下载'
        } else {
          updateStatusText.value = `检查更新失败：${raw}`
        }
      }
    } finally {
      checkingUpdate.value = false
    }
  }

  async function installAvailableUpdate() {
    const handle = pendingUpdateHandle
    if (!handle || downloadingUpdate.value) return
    if (alignStatus.value !== 'idle') {
      updateStatusText.value = '请先停止打轴或等待任务结束，再安装更新。'
      return
    }
    if (!await guardProject('安装更新并重启')) return
    downloadingUpdate.value = true
    downloadPercent.value = 0
    updateStatusText.value = '正在下载更新安装包…'
    let downloaded = 0
    let total = 0
    let discardedDirty = false
    try {
      await handle.download((event) => {
        if (event.event === 'Started') {
          total = event.data.contentLength ?? 0
          downloaded = 0
          downloadPercent.value = 0
        } else if (event.event === 'Progress') {
          downloaded += event.data.chunkLength
          if (total > 0) {
            downloadPercent.value = Math.min(100, Math.round((downloaded / total) * 100))
          }
        } else if (event.event === 'Finished') {
          downloadPercent.value = 100
          updateStatusText.value = '下载并校验完成，正在安装并重启…'
        }
      })
      discardedDirty = dirty.value
      await discardForExit()
      await handle.install()
      await relaunchApp()
    } catch (err) {
      if (discardedDirty) {
        dirty.value = true
        flushDraft()
      }
      updateStatusText.value = `下载或安装更新失败：${err instanceof Error ? err.message : String(err)}`
    } finally {
      downloadingUpdate.value = false
    }
  }

  function setAlignMedia(path: string) {
    alignForm.value.mediaPath = path
    alignError.value = ''
  }

  async function setAlignTrackFile(kind: 'ja' | 'romaji' | 'zh' | 'en', path: string) {
    const trimmed = path.trim()
    if (!trimmed) {
      if (kind === 'ja') {
        alignForm.value.lyricsPath = ''
        alignForm.value.lyricsCount = 0
        alignForm.value.lyricsSample = []
        alignForm.value.lyricsError = ''
      } else if (kind === 'romaji') {
        alignForm.value.romajiPath = ''
        alignForm.value.romajiCount = null
        alignForm.value.romajiError = ''
      } else if (kind === 'zh') {
        alignForm.value.zhPath = ''
        alignForm.value.zhCount = null
        alignForm.value.zhError = ''
      } else {
        alignForm.value.enPath = ''
        alignForm.value.enCount = null
        alignForm.value.enError = ''
      }
      return
    }

    try {
      const res = await previewLyricsFileCommand(trimmed)
      if (kind === 'ja') {
        alignForm.value.lyricsPath = trimmed
        alignForm.value.lyricsCount = res.lineCount
        alignForm.value.lyricsSample = res.preview
        alignForm.value.lyricsError = res.lineCount === 0 ? '日文歌词文件为空，请检查内容' : ''
      } else if (kind === 'romaji') {
        alignForm.value.romajiPath = trimmed
        alignForm.value.romajiCount = res.lineCount
        alignForm.value.romajiError = ''
      } else if (kind === 'zh') {
        alignForm.value.zhPath = trimmed
        alignForm.value.zhCount = res.lineCount
        alignForm.value.zhError = ''
      } else {
        alignForm.value.enPath = trimmed
        alignForm.value.enCount = res.lineCount
        alignForm.value.enError = ''
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      if (kind === 'ja') {
        alignForm.value.lyricsPath = trimmed
        alignForm.value.lyricsCount = 0
        alignForm.value.lyricsSample = []
        alignForm.value.lyricsError = msg
      } else if (kind === 'romaji') {
        alignForm.value.romajiPath = trimmed
        alignForm.value.romajiCount = null
        alignForm.value.romajiError = msg
      } else if (kind === 'zh') {
        alignForm.value.zhPath = trimmed
        alignForm.value.zhCount = null
        alignForm.value.zhError = msg
      } else {
        alignForm.value.enPath = trimmed
        alignForm.value.enCount = null
        alignForm.value.enError = msg
      }
    }
  }

  function appendAlignLog(level: string, message: string) {
    alignLogs.value.push({ id: nextLogId++, level, message })
    if (alignLogs.value.length > 600) {
      alignLogs.value.splice(0, alignLogs.value.length - 600)
    }
  }

  async function startAlignment() {
    if (alignStatus.value !== 'idle') return
    if (!alignValidation.value.canStart) {
      alignError.value = alignValidation.value.blockingReason
      setStatus(alignValidation.value.blockingReason, 'warning')
      return
    }
    if (!await guardProject('开始打轴并替换当前工程')) return
    stopAudio()
    alignError.value = ''
    lastExportedFiles.value = []
    alignLogs.value = []
    gpuUsage.value = null
    alignStage.value = '正在启动推理进程'
    alignPercent.value = 1
    alignElapsedSec.value = 0
    alignStatus.value = 'running'
    setStatus('正在执行 AI 歌词打轴，请稍候…', 'info')

    try {
      await startAlignCommand({
        mediaPath: alignForm.value.mediaPath,
        lyricsPath: alignForm.value.lyricsPath,
        romajiPath: alignForm.value.romajiPath,
        zhPath: alignForm.value.zhPath,
        enPath: alignForm.value.enPath,
        depth: alignForm.value.depth,
        tracks: alignForm.value.tracks,
        formats: [...alignForm.value.formats],
        outdir: alignForm.value.outdir,
        spectralSnap: alignForm.value.spectralSnap,
        qwenRescue: alignForm.value.qwenRescue,
        mmsEnabled: alignForm.value.mmsEnabled && runtime.value?.mmsStatus === 'ready'
          && alignForm.value.depth !== 'fast',
        autoExport: alignForm.value.autoExport,
        openWhenDone: alignForm.value.openWhenDone,
      })
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      alignStatus.value = 'idle'
      alignError.value = msg
      setStatus(msg, 'error')
    }
  }

  async function requestStopAlignment() {
    if (alignStatus.value === 'idle') return
    const previous = alignStatus.value
    const force = previous === 'stopping'
    try {
      const res = await stopAlignCommand(force)
      // The finished event can arrive before the stop command returns.
      if (alignStatus.value !== previous) return
      if (res.state === 'graceful') {
        alignStatus.value = 'stopping'
        appendAlignLog('WARNING', res.message)
        setStatus(res.message, 'warning')
      } else if (res.state === 'forced') {
        appendAlignLog('ERROR', res.message)
        setStatus(res.message, 'warning')
      }
    } catch (err) {
      setStatus(err instanceof Error ? err.message : String(err), 'error')
    }
  }

  function handleAlignFinished(payload: AlignFinishedEvent) {
    alignStatus.value = 'idle'
    alignElapsedSec.value = payload.elapsedSec

    if (payload.status === 'cancelled') {
      alignStage.value = '已停止'
      setStatus(payload.message, 'warning')
      appendAlignLog('WARNING', payload.message)
      return
    }

    if (payload.status === 'error' || !payload.project) {
      const msg = payload.error || payload.message || '打轴失败'
      alignError.value = msg
      alignStage.value = '执行失败'
      setStatus(msg, 'error')
      appendAlignLog('ERROR', msg)
      return
    }

    alignPercent.value = 100
    alignStage.value = '打轴完成'
    lastExportedFiles.value = payload.exportedFiles ?? []

    // Load resulting project into the editing workbench without discarding on export failure
    if (dirty.value && filePath.value) void draftFor(filePath.value, null).catch(draftError)
    base = ''
    filePath.value = ''
    project.value = payload.project
    markEdited()
    mediaExists.value = true
    reuseError.value = ''
    history.clear()
    historyTick.value++
    wordMode.value = false
    lowConfidenceOnly.value = false
    searchQuery.value = ''

    const segCount = payload.project.outcome?.segments.length ?? 0
    if (segCount > 0) {
      selectedIndices.value = [0]
      activeIndex.value = 0
      selectionAnchor.value = 0
      playhead.value = payload.project.outcome!.segments[0].start
    } else {
      selectedIndices.value = []
      activeIndex.value = null
      selectionAnchor.value = null
      playhead.value = 0
    }

    if (payload.exportError) {
      alignError.value = `打轴已成功，但自动导出失败：${payload.exportError}`
      setStatus(payload.message, 'warning')
      appendAlignLog('WARNING', payload.message)
    } else {
      setStatus(payload.message, 'success')
      appendAlignLog('INFO', payload.message)
    }

    activeTab.value = 'edit'
    void refreshWaveform(payload.project.paths.media)
  }

  return {
    filePath,
    project,
    dirty,
    wordMode,
    filteredIndices,
    diagnosticsReport, diagnosticsFilter, reviewedLineIndices, focusedWordIndex,
    flaggedLineIndices, unresolvedFlaggedLineIndices, lineDiagnosticsMap, wordDiagnosticsMap,
    lineMaxSeverity, findingsForLine, findingsForWord, isLineReviewed,
    refreshDiagnostics, jumpToIssue, toggleLineReviewed,
    lineRealignPending, lineRealignCandidate, lineRealignError,
    requestLineRealign, cancelLineRealign, auditionLineRealignCandidate, applyLineRealignCandidate,
    mediaExists,
    reuseError,
    selectedIndices,
    activeIndex,
    lowConfidenceOnly,
    searchQuery,
    waveform,
    waveformLoading,
    waveformError,
    audioSrc,
    playhead,
    isPlaying,
    playMode,
    playRequest,
    stopRequestId,
    activeTab,
    runtime,
    alignForm,
    alignStatus,
    installing, modelReport, gpuUsage, recordGpu,
    alignStage,
    alignPercent,
    alignElapsedSec,
    alignLogs,
    alignError,
    lastExportedFiles,
    dragHoverTarget,
    recentProjects,
    availableUpdate,
    checkingUpdate,
    downloadingUpdate,
    downloadPercent,
    updateStatusText,
    alignValidation,
    statusTone,
    statusMessage,
    segments,
    projectName,
    canUndo,
    canRedo,
    undoLabel,
    redoLabel,
    lowConfidenceCount,
    selectedAdjacentGapCount,
    setStatus,
    effectiveRomaji,
    effectiveZh,
    effectiveEn,
    isLowConfidence,
    refreshWaveform,
    guardProject, pendingAction, guarding, resolveUnsaved, discardForExit,
    playbackRate, lightMode, loopActiveLine, recoverUnnamed, flushDraft,
    openProjectFromPath,
    openProjectDialog,
    saveProject,
    saveProjectAs,
    relinkMedia,
    importTrack,
    updateRowText,
    selectRow,
    setSelectedRange,
    selectAllRows,
    commitTiming,
    nudgeActiveLine,
    updateLineTimingStrict,
    snapActiveBoundary,
    fillSelectedGaps,
    applyBatchGapFill,
    applyShift,
    undo,
    redo,
    playActiveLine,
    playContinuousFromPlayhead,
    stopAudio,
    updateExportSettings,
    checkExportConflicts,
    runExport,
    openOutputFolder,
    loadRuntime,
    updateRuntimeOverrides,
    dismissRecentProject,
    checkForUpdates,
    installAvailableUpdate,
    setAlignMedia,
    setAlignTrackFile,
    appendAlignLog,
    startAlignment,
    requestStopAlignment,
    handleAlignFinished,
  }
})

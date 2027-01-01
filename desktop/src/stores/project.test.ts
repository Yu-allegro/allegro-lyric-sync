import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import { ask } from '@tauri-apps/plugin-dialog'
import { checkAppUpdate, relaunchApp, checkMediaStatusCommand, openProjectCommand, pickMediaFile, projectReuseError, saveProjectCommand, stopAlignCommand } from '../api/bridge'
import { draftFor } from '../utils/drafts'
import { changeRate, readPlayback } from '../utils/playback'
import type { LyricProject } from '../types/project'
import { useProjectStore } from './project'
import { diagnoseProjectTimingCommand, realignLineCommand } from '../api/bridge'
import { analyzeTimingStructure } from '../utils/diagnostics'

vi.mock('../utils/drafts', () => ({ draftFor: vi.fn() }))
vi.mock('@tauri-apps/plugin-dialog', () => ({ ask: vi.fn() }))
vi.mock('../api/bridge', () => ({ checkAppUpdate: vi.fn(), relaunchApp: vi.fn(),
  diagnoseProjectTimingCommand: vi.fn(),
  realignLineCommand: vi.fn(),
  openProjectCommand: vi.fn(), saveProjectCommand: vi.fn(),
  pickMediaFile: vi.fn(), checkMediaStatusCommand: vi.fn(), projectReuseError: vi.fn(), stopAlignCommand: vi.fn() }))

const path = 'song.lyric.json'
const original = { paths: { media: '' }, tracks: '日', formats: ['srt'], outdir: '', outcome: null } as LyricProject

beforeEach(() => {
  vi.useFakeTimers()
  vi.resetAllMocks()
  setActivePinia(createPinia())
  vi.mocked(openProjectCommand).mockResolvedValue({
    path, project: structuredClone(original), mediaExists: false, reuseError: '',
  })
  vi.mocked(draftFor).mockResolvedValue(undefined)
})

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function issueProject(): LyricProject {
  return {
    ...original, paths: { ...original.paths, media: 'mix.wav' },
    texts: { ja: ['春', '夏', '秋'], zh: null, en: null, romaji: null },
    outcome: { depth: 'fast', engine: '', alignment_text: '', segments: [
      { text: '春', start: 0, end: 1, confidence: 0.2 },
      { text: '夏', start: 1, end: 2 },
      { text: '秋', start: 2, end: 3, words: [{ start: 2.4, end: 2.4 }] },
    ] },
  }
}

function realignStore() {
  const store = useProjectStore()
  store.project = issueProject()
  store.mediaExists = true
  store.selectRow(1)
  return store
}

const realigned = {
  text: '夏', start: 1.14, end: 1.93,
  words: [{ word: '夏', start: 1.14, end: 1.93 }],
}

it('previews and auditions without editing, then applies one line and undoes all its timing tracks', async () => {
  const store = realignStore()
  const before = issueProject().outcome!.segments
  before[1] = {
    ...before[1], words: [{ word: '夏', start: 1, end: 2 }],
    pron_segs: { romaji: [{ text: 'natsu', start: 1.1, end: 1.9 }] },
    pron_segments: [{ text: 'なつ', start: 1.05, end: 1.95 }],
  }
  store.project!.outcome!.segments = structuredClone(before)
  vi.mocked(realignLineCommand).mockResolvedValueOnce({
    status: 'ok', message: '', candidate: realigned, audioSource: 'vocals',
    windowStart: 1, windowEnd: 2, wordCount: 1, pronPreserved: false,
  })
  await store.requestLineRealign()
  expect(realignLineCommand).toHaveBeenCalledWith({
    segment: before[1], floorSec: 1, ceilSec: 2, mediaPath: 'mix.wav', language: 'ja',
  })
  expect(store.lineRealignCandidate).toMatchObject({ lineIndex: 1, original: before[1], candidate: realigned })
  store.audioSrc = 'mix.wav'
  store.auditionLineRealignCandidate()
  expect(store.playRequest).toMatchObject({ mode: 'line', startTime: 1.14, stopTime: 1.93 })
  expect(store.segments).toEqual(before)
  expect(store.dirty).toBe(false)
  store.applyLineRealignCandidate()
  expect(store.lineRealignCandidate).toBeNull()
  expect(store.segments).toEqual([before[0], realigned, before[2]])
  store.undo()
  expect(store.segments).toEqual(before)
})

it.each(['edit', 'cancel', 'selection', 'project'])('ignores late realignment after %s', async change => {
  const store = realignStore()
  let finish!: () => void
  vi.mocked(realignLineCommand).mockReturnValueOnce(new Promise(resolve => {
    finish = () => resolve({ status: 'ok', message: '', candidate: realigned })
  }))
  const request = store.requestLineRealign()
  expect(store.lineRealignPending?.lineIndex).toBe(1)
  const expected = issueProject().outcome!.segments
  if (change === 'edit') {
    store.updateLineTimingStrict(1, 1.2, 1.8)
    expected[1] = { text: '夏', start: 1.2, end: 1.8 }
  } else if (change === 'cancel') store.cancelLineRealign()
  else if (change === 'selection') store.selectRow(2)
  else store.project = issueProject()
  expect(store.lineRealignPending).toBeNull()
  finish()
  await request
  expect(store.lineRealignCandidate).toBeNull()
  expect(store.lineRealignError).toBe('')
  expect(store.segments).toEqual(expected)
})

it.each(['unavailable', 'failed'] as const)('shows a warning without editing when realignment is %s', async status => {
  const store = realignStore()
  vi.mocked(realignLineCommand).mockResolvedValueOnce({ status, message: '无法重算本行' })
  await store.requestLineRealign()
  expect(store.lineRealignPending).toBeNull()
  expect(store.lineRealignError).toBe('无法重算本行')
  expect(store.statusTone).toBe('warning')
  expect(store.segments).toEqual(issueProject().outcome!.segments)
  store.selectRow(0)
  expect(store.lineRealignError).toBe('')
})

it('combines filters, wraps issue navigation and keeps reviews out of the project', async () => {
  const store = useProjectStore()
  store.project = issueProject()
  store.selectRow(0)
  store.diagnosticsFilter = 'issues'
  expect(store.filteredIndices).toEqual([0, 2])
  store.searchQuery = '秋'
  expect(store.filteredIndices).toEqual([2])
  store.lowConfidenceOnly = true
  expect(store.filteredIndices).toEqual([])
  store.searchQuery = ''
  expect(store.filteredIndices).toEqual([0])
  store.lowConfidenceOnly = false
  store.diagnosticsFilter = 'errors'
  expect(store.filteredIndices).toEqual([2])
  store.diagnosticsFilter = 'lowConfidence'
  expect(store.filteredIndices).toEqual([0])
  store.diagnosticsFilter = 'all'
  store.jumpToIssue('next')
  expect(store.selectedIndices).toEqual([2])
  expect(store.focusedWordIndex).toBe(0)
  expect(store.playhead).toBe(2.4)
  expect(store.findingsForWord(2, 0)).toEqual(store.findingsForLine(2))
  store.jumpToIssue('next')
  expect(store.activeIndex).toBe(0)
  expect(store.focusedWordIndex).toBeNull()
  expect(store.playhead).toBe(0)
  store.jumpToIssue('prev')
  expect(store.activeIndex).toBe(2)
  store.toggleLineReviewed(2)
  expect(store.unresolvedFlaggedLineIndices).toEqual([0])
  store.jumpToIssue('next')
  expect(store.activeIndex).toBe(0)
  expect(store.dirty).toBe(false)
  expect(store.project).toEqual(issueProject())
  store.toggleLineReviewed(2)
  expect(store.isLineReviewed(2)).toBe(false)
  store.toggleLineReviewed(0)
  await store.openProjectFromPath(path)
  expect(store.reviewedLineIndices).toEqual([])
  expect(store.flaggedLineIndices).toEqual([])
})

it('rechecks edits and history synchronously while retaining session reviews', () => {
  const store = useProjectStore()
  store.project = issueProject()
  store.toggleLineReviewed(2)
  const fixed = issueProject().outcome!.segments
  fixed[2].words![0].end = 2.8
  store.commitTiming('修改字词', fixed)
  expect(store.flaggedLineIndices).toEqual([0])
  store.undo()
  expect(store.lineMaxSeverity(2)).toBe('error')
  expect(store.unresolvedFlaggedLineIndices).toEqual([0])
  store.redo()
  expect(store.lineMaxSeverity(2)).toBeNull()
  expect(store.isLineReviewed(2)).toBe(true)
  store.project = null
  expect(store.diagnosticsReport).toBeNull()
  expect(store.reviewedLineIndices).toEqual([])
})

it('ignores late results and retains structural findings on a rejected check', async () => {
  vi.stubGlobal('isTauri', true)
  const store = useProjectStore()
  const command = vi.mocked(diagnoseProjectTimingCommand)
  const old = analyzeTimingStructure([])
  let finish!: () => void
  command.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve(old) }))
  store.project = issueProject()
  store.mediaExists = true
  store.refreshDiagnostics()
  await vi.advanceTimersByTimeAsync(250)
  expect(command).toHaveBeenCalledTimes(1)
  const latest = analyzeTimingStructure(store.segments, {
    acousticStatus: 'vocalCacheChecked', acousticNote: '已检查人声。',
  })
  command.mockResolvedValueOnce(latest)
  store.refreshDiagnostics()
  await vi.advanceTimersByTimeAsync(250)
  finish()
  await Promise.resolve()
  expect(store.diagnosticsReport).toEqual(latest)
  command.mockRejectedValueOnce(new Error('read failed'))
  store.refreshDiagnostics()
  await vi.advanceTimersByTimeAsync(250)
  expect(store.diagnosticsReport?.acousticStatus).toBe('unavailableUnreadable')
  expect(store.flaggedLineIndices).toEqual([0, 2])
})

it('debounces repeated edits and clears the draft only on successful save', async () => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  store.updateExportSettings({ tracks: '日中' })
  await nextTick()
  await vi.advanceTimersByTimeAsync(1000)
  store.updateExportSettings({ tracks: '日英' })
  await nextTick()
  await vi.advanceTimersByTimeAsync(1499)
  expect(draftFor).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(1)
  expect(draftFor).toHaveBeenLastCalledWith(path, expect.objectContaining({
    project: expect.objectContaining({ tracks: '日英' }),
  }))
  vi.mocked(saveProjectCommand).mockRejectedValueOnce(new Error('disk full'))
  expect(await store.saveProject()).toBe(false)
  expect(store.dirty).toBe(true)
  expect(draftFor).not.toHaveBeenCalledWith(path, null)
  expect(await store.saveProject()).toBe(true)
  expect(draftFor).toHaveBeenCalledWith(path, null)
  expect(store.dirty).toBe(false)
})

it.each([true, false])('checks the saved project before restoring a draft (match %s)', async matches => {
  vi.mocked(draftFor).mockResolvedValueOnce({
    savedAt: 1, base: matches ? JSON.stringify(original) : 'different',
    project: { ...original, tracks: '日中' },
  })
  vi.mocked(ask).mockResolvedValue(true)
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  expect(store.dirty).toBe(matches)
  expect(store.project?.tracks).toBe(matches ? '日中' : '日')
  expect(ask).toHaveBeenCalledTimes(matches ? 1 : 0)
})

it('restores an unnamed alignment without assigning a disk path', async () => {
  vi.mocked(draftFor).mockResolvedValueOnce({ savedAt: 1, base: '', project: original })
  vi.mocked(ask).mockResolvedValue(true)
  const store = useProjectStore()
  await store.recoverUnnamed()
  expect(store.filePath).toBe('')
  expect(store.dirty).toBe(true)
  expect(store.activeTab).toBe('edit')
})

it('blocks replacement on cancellation, failed save and running jobs', async () => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  store.updateExportSettings({ tracks: '日英' })
  const cancelled = store.guardProject('重新打轴')
  expect(await store.guardProject('关闭')).toBe(false)
  store.resolveUnsaved('cancel')
  expect(await cancelled).toBe(false)
  vi.mocked(saveProjectCommand).mockRejectedValueOnce(new Error('disk full'))
  const failed = store.guardProject('更新')
  store.resolveUnsaved('save')
  expect(await failed).toBe(false)
  expect(store.dirty).toBe(true)
  const discarded = store.guardProject('关闭')
  store.resolveUnsaved('discard')
  expect(await discarded).toBe(true)
  store.alignStatus = 'running'
  expect(await store.guardProject('更新')).toBe(false)
})

it.each([true, false])('only reuses a matching media identity (match %s)', async matches => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  const old = { size: 50, mtime_ns: '1765432100123456700' }
  store.project!.aligned_media = old
  store.project!.outcome = { segments: [] } as unknown as LyricProject['outcome']
  store.reuseError = '旧文件'
  vi.mocked(pickMediaFile).mockResolvedValue('new.wav')
  vi.mocked(projectReuseError).mockResolvedValue('歌词已变更')
  vi.mocked(checkMediaStatusCommand).mockResolvedValue({
    exists: true, identity: { ...old, mtime_ns: matches ? old.mtime_ns : '1765432100123456701' },
  })
  await store.relinkMedia()
  expect(store.project!.paths.media).toBe(matches ? 'new.wav' : '')
  expect(store.reuseError).toBe(matches ? '歌词已变更' : '旧文件')
  expect(store.dirty).toBe(matches)
})

it('does not enter stopping after the finished event has already arrived', async () => {
  const store = useProjectStore()
  store.alignStatus = 'running'
  vi.mocked(stopAlignCommand).mockResolvedValue({ state: 'graceful', message: '正在停止' })
  const stop = store.requestStopAlignment()
  store.handleAlignFinished({ status: 'cancelled', message: '已停止', elapsedSec: 1, exportedFiles: [] })
  await stop
  expect(store.alignStatus).toBe('idle')
  expect(store.alignStage).toBe('已停止')
})

it('retains the sampled whole-card peak and ignores late or invalid telemetry', () => {
  const store = useProjectStore()
  store.alignStatus = 'running'
  store.recordGpu([3400, 8188])
  store.recordGpu([2200, 8188])
  store.recordGpu([9000, 8188])
  store.alignStatus = 'idle'
  store.recordGpu([6000, 8188])
  expect(store.gpuUsage).toEqual({ used: 2200, total: 8188, peak: 3400 })
})

it('bounds playback shortcuts and validates persisted settings', () => {
  expect(changeRate(0.5, -1)).toBe(0.5)
  expect(changeRate(1.25, 1)).toBe(1.25)
  expect(changeRate(1, -1)).toBe(0.75)
  vi.stubGlobal('localStorage', { getItem: () => '{"rate":99,"light":true}' })
  expect(readPlayback()).toEqual({ rate: 1, light: true })
})

it('removes an ignored draft and shows only the media filename', async () => {
  vi.mocked(draftFor).mockResolvedValueOnce({
    savedAt: 1, base: JSON.stringify(original),
    project: { ...original, paths: { ...original.paths, media: 'C:\\Music\\song.wav' } },
  })
  vi.mocked(ask).mockResolvedValue(false)
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  expect(vi.mocked(ask).mock.calls[0][0]).toContain('「song.wav」')
  expect(draftFor).toHaveBeenLastCalledWith(path, null)
  expect(store.dirty).toBe(false)
})

it('keeps unchanged export settings clean', async () => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  store.updateExportSettings({ tracks: '日', formats: ['srt'], outdir: '' })
  expect(store.dirty).toBe(false)
})

async function openRows() {
  const store = useProjectStore()
  const segments = [
    { text: 'A', start: 0, end: 1, confidence: 1 },
    { text: 'B', start: 1, end: 2, confidence: 0.1 },
    { text: 'AB', start: 2, end: 3, confidence: 0.2 },
  ]
  vi.mocked(openProjectCommand).mockResolvedValueOnce({
    path, mediaExists: false, reuseError: '',
    project: {
      ...original,
      texts: { ja: segments.map(s => s.text), romaji: null, zh: null, en: null },
      outcome: { segments, depth: 'fast', engine: '', alignment_text: '' },
    },
  })
  store.wordMode = true
  await store.openProjectFromPath(path)
  return store
}

it('resets word mode and skips history for unchanged boundaries at zero', async () => {
  const store = await openRows()
  expect(store.wordMode).toBe(false)
  store.nudgeActiveLine(-0.1, -0.1)
  store.updateLineTimingStrict(0, 0, 1)
  store.snapActiveBoundary('start')
  expect(store.canUndo).toBe(false)
  expect(store.dirty).toBe(false)
})

it('selects visible rows and leaves selection alone for empty results', async () => {
  const store = await openRows()
  store.lowConfidenceOnly = true
  store.selectAllRows()
  expect(store.selectedIndices).toEqual([1, 2])
  store.searchQuery = 'a'
  store.selectAllRows()
  expect(store.selectedIndices).toEqual([2])
  expect(store.activeIndex).toBe(2)
  store.lowConfidenceOnly = false
  store.selectAllRows()
  expect(store.selectedIndices).toEqual([0, 2])
  store.searchQuery = 'missing'
  store.selectAllRows()
  expect(store.selectedIndices).toEqual([0, 2])
})

it('deletes the discarded draft before installing an update', async () => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  store.updateExportSettings({ tracks: '日中' })
  const download = vi.fn().mockResolvedValue(undefined)
  const install = vi.fn().mockResolvedValue(undefined)
  vi.mocked(checkAppUpdate).mockResolvedValue({
    version: '2', download, install,
  } as unknown as Awaited<ReturnType<typeof checkAppUpdate>>)
  await store.checkForUpdates()
  const installing = store.installAvailableUpdate()
  store.resolveUnsaved('discard')
  await installing
  expect(download).toHaveBeenCalledOnce()
  expect(install).toHaveBeenCalledOnce()
  expect(draftFor).toHaveBeenLastCalledWith(path, null)
  expect(relaunchApp).toHaveBeenCalledOnce()
  expect(download.mock.invocationCallOrder[0])
    .toBeLessThan(vi.mocked(draftFor).mock.invocationCallOrder.at(-1)!)
  expect(vi.mocked(draftFor).mock.invocationCallOrder.at(-1)!)
    .toBeLessThan(install.mock.invocationCallOrder[0])
})

it('restores dirty state and draft when update install fails', async () => {
  const store = useProjectStore()
  await store.openProjectFromPath(path)
  store.updateExportSettings({ tracks: '日中' })
  const download = vi.fn().mockImplementation(async () => {
    store.availableUpdate = null
  })
  const install = vi.fn().mockRejectedValue(new Error('install failed'))
  vi.mocked(checkAppUpdate).mockResolvedValue({
    version: '2', download, install,
  } as unknown as Awaited<ReturnType<typeof checkAppUpdate>>)
  await store.checkForUpdates()
  const installing = store.installAvailableUpdate()
  store.resolveUnsaved('discard')
  await installing
  expect(download).toHaveBeenCalledOnce()
  expect(install).toHaveBeenCalledOnce()
  expect(store.dirty).toBe(true)
  expect(draftFor).toHaveBeenLastCalledWith(
    path,
    expect.objectContaining({ project: expect.objectContaining({ tracks: '日中' }) }),
  )
})

import { expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { LyricProject, Segment } from '../types/project'
import { useProjectStore } from '../stores/project'
import { editableWords, moveWordEdge } from './wordTiming'

function sample(): Segment {
  return {
    text: '春、風', start: 1, end: 3,
    words: [
      { word: '春', start: 1, end: 2 },
      { word: '、', start: 2, end: 2 },
      { word: '風', start: 2, end: 3 },
    ],
    pron_segments: [{ start: 1, end: 2, text: 'はる' }],
    pron_segs: { romaji: [{ start: 1, end: 1.5 }, { start: 1.5, end: 2 }, { start: 2, end: 3 }] },
  }
}

it('moves shared edges with punctuation and retimes readings without matching array indices', () => {
  const before = sample()
  expect(editableWords(before)).toEqual([0, 2])
  const edited = moveWordEdge(before, 2, 'start', 2.2001)
  expect(edited.words?.map(w => [w.start, w.end])).toEqual([[1, 2.2], [2.2, 2.2], [2.2, 3]])
  expect(edited.pron_segments?.[0].end).toBe(2.2)
  expect(edited.pron_segs?.romaji?.map(w => w.end)).toEqual([1.6, 2.2, 3])
  expect(before).toEqual(sample())
})

it('keeps gaps independent and clamps both sides to the line and adjacent tokens', () => {
  const seg = sample()
  expect(moveWordEdge(seg, 0, 'end', 10).words?.[2].start).toBe(2.99)
  expect(moveWordEdge(seg, 2, 'start', -1).words?.[0].end).toBe(1.01)
  expect(moveWordEdge(seg, 0, 'start', -1)).toBe(seg)
  seg.words![2].start = 2.5
  expect(moveWordEdge(seg, 0, 'end', 2.1).words?.[2].start).toBe(2.5)
  expect(moveWordEdge(seg, 0, 'end', 3).words?.[0].end).toBe(2.5)
  expect(moveWordEdge(seg, 1, 'end', 3)).toBe(seg)
})

it('leaves missing or invalid timing intact', () => {
  const seg = sample()
  seg.words![2].start = 1.9
  expect(editableWords(seg)).toEqual([])
  expect(moveWordEdge(seg, 0, 'end', 2.4)).toBe(seg)
  expect(editableWords({ ...seg, words: undefined })).toEqual([])
})

it('saves one history item per edit, restores readings and previews only the selected span', () => {
  setActivePinia(createPinia())
  const store = useProjectStore()
  store.project = { outcome: { segments: [sample()] } } as LyricProject
  const next = moveWordEdge(sample(), 0, 'end', 2.2)
  store.commitTiming('调整', [next])
  expect(store.dirty).toBe(true)
  store.undo()
  expect(store.segments[0]).toEqual(sample())
  expect(store.canUndo).toBe(false)
  store.redo()
  expect(store.segments[0]).toEqual(next)
  store.audioSrc = 'sample.wav'
  store.playActiveLine(store.segments[0].words![2])
  expect(store.playRequest).toMatchObject({ startTime: 2.2, stopTime: 3 })
  store.dirty = false
})

import { describe, expect, it } from 'vitest'
import type { Segment } from '../types/project'
import {
  TimingHistory,
  fillTextGaps,
  formatIndexRange,
  formatMsTs,
  nudgeSegment,
  parseTs,
  previewFillTextGaps,
  shiftSegments,
  updateSegmentTiming,
} from './timing'

function makeSampleSegments(): Segment[] {
  return [
    {
      text: '一句目',
      start: 1.0,
      end: 2.0,
      words: [
        { word: '一', start: 1.0, end: 1.4 },
        { word: '句目', start: 1.4, end: 2.0 },
      ],
    },
    {
      text: '二句目',
      start: 2.35,
      end: 3.5,
      words: [{ word: '二句目', start: 2.35, end: 3.5 }],
    },
    {
      text: '三句目',
      start: 6.0,
      end: 7.2,
    },
  ]
}

describe('timing helpers', () => {
  it('formats and parses timestamps cleanly', () => {
    expect(formatMsTs(83.45)).toBe('01:23.450')
    expect(parseTs('01:23.450')).toBe(83.45)
    expect(parseTs('1:02:03,500')).toBe(3723.5)
    expect(() => parseTs('-1')).toThrow()
  })

  it('nudges whole line while preventing neighbor overlap and shifting word spans', () => {
    const segs = makeSampleSegments()
    const moved = nudgeSegment(segs, 0, { startDelta: 0.5, endDelta: 0.5 })
    // Clamped so end <= 2.35 => start = 1.35, end = 2.35
    expect(moved[0].start).toBe(1.35)
    expect(moved[0].end).toBe(2.35)
    expect(moved[0].words?.[0].start).toBe(1.35)
    expect(moved[0].words?.[1].end).toBe(2.35)
  })

  it('clamps strict edits and keeps word spans inside bounds', () => {
    const segs = makeSampleSegments()
    expect(() =>
      updateSegmentTiming(segs, 0, 1.0, 2.5, { strict: true, preventOverlap: true }),
    ).toThrow()

    const updated = updateSegmentTiming(segs, 0, 1.2, 1.8, { strict: true })
    expect(updated[0].words?.[0].start).toBe(1.2)
    expect(updated[0].words?.[1].end).toBe(1.8)
  })

  it('fills selected adjacent gaps without touching unselected interlude', () => {
    const segs = makeSampleSegments()
    const preview = previewFillTextGaps(segs, { maxGap: null, indices: [0, 1] })
    expect(preview.filledCount).toBe(1)
    expect(preview.totalFilledSeconds).toBeCloseTo(0.35, 3)

    const { segments: filled } = fillTextGaps(segs, { maxGap: null, indices: [0, 1] })
    expect(filled[0].end).toBe(2.35)
    expect(filled[1].end).toBe(3.5)
  })

  it('skips long gaps when maxGap threshold is active', () => {
    const segs = makeSampleSegments()
    const { segments: filled, report } = fillTextGaps(segs, { maxGap: 0.5, keepGap: 0.02 })
    expect(report.filledCount).toBe(1)
    expect(report.skippedLongCount).toBe(1)
    expect(filled[0].end).toBe(2.33)
    expect(filled[1].end).toBe(3.5)
  })

  it('shifts segments and clamps starts at 0', () => {
    const segs = makeSampleSegments()
    const shifted = shiftSegments(segs, -1.5)
    expect(shifted[0].start).toBe(0)
    expect(shifted[0].end).toBe(1)
    expect(shifted[1].start).toBeCloseTo(segs[1].start - segs[0].start)
  })

  it('clamps a negative shift once for the whole selection', () => {
    const segs = makeSampleSegments()
    Object.assign(segs[0], { start: 0.3, end: 1 })
    Object.assign(segs[1], { start: 1, end: 2 })
    const shifted = shiftSegments(segs, -0.5, { indices: [1, 0] })
    expect(shifted[0].end).toBe(0.7)
    expect(shifted[1].start).toBe(0.7)
    expect(shifted[2]).toEqual(segs[2])
  })

  it('formats compact ranges and supports undo/redo history', () => {
    expect(formatIndexRange([0, 1, 2, 4])).toBe('第 1–3、5 行')
    const segs = makeSampleSegments()
    const history = new TimingHistory(10)
    history.push('微调第 1 行', segs)
    const next = nudgeSegment(segs, 0, { startDelta: -0.2, endDelta: -0.2 })
    expect(history.canUndo).toBe(true)
    const undone = history.undo(next)
    expect(undone?.segments[0].start).toBe(1.0)
    expect(history.canRedo).toBe(true)
    const redone = history.redo(undone!.segments)
    expect(redone?.segments[0].start).toBe(0.8)
  })
})

it('translates four-decimal lines without collapsing child spans', () => {
  const spans = [{ start: 1.1001, end: 1.2001 }]
  const rows = [{ text: '詞', start: 1.0001, end: 2.0004, words: spans,
    pron_segments: spans, pron_segs: { romaji: spans } }]
  for (const [row] of [
    shiftSegments(rows, 1),
    nudgeSegment(rows, 0, { startDelta: 1, endDelta: 1 }),
    updateSegmentTiming(rows, 0, 2, 3),
  ]) {
    for (const list of [row.words, row.pron_segments, row.pron_segs?.romaji]) {
      expect(list).toEqual([{ start: 2.1, end: 2.2 }])
    }
  }
})

it('limits fromActive and disjoint selections by the nearest unselected neighbor', () => {
  const rows = makeSampleSegments()
  rows[0].end = 2.0004
  const fromActive = shiftSegments(rows, -4, { startIndex: 1 })
  expect(fromActive[1].start).toBe(rows[0].end)
  expect(fromActive[2].start).toBe(5.65)
  const selected = shiftSegments(rows, 5, { indices: [0, 2] })
  expect(selected[0].end).toBe(rows[1].start)
  expect(selected[1]).toEqual(rows[1])
  expect(selected[2].start).toBe(6.35)
  expect(shiftSegments(rows, -4, { indices: [1] })[1].start).toBe(rows[0].end)
})

it('preserves preexisting overlapping rows without inverting start/end', () => {
  const rows = [
    { text: 'A', start: 0, end: 5 },
    { text: 'B', start: 1, end: 2 },
  ]
  const shifted = shiftSegments(rows, -0.5, { indices: [1] })
  expect(shifted[1].start).toBe(1)
  expect(shifted[1].end).toBe(2)
})

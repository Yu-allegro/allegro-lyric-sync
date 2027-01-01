import { expect, it } from 'vitest'
import { analyzeTimingStructure } from './diagnostics'

it('matches the Rust structural fixture without changing timestamps', () => {
  const lines = [
    { start: 1, end: 0 },
    { start: 0, end: 4, confidence: 0.24, words: [
      { start: 0.2, end: 0.1 }, { start: 0.3, end: 0.3 },
      { start: 0.4, end: 0.44 }, { start: 0.43, end: 4.1 },
    ] },
    { start: 3.9, end: 3.901 },
  ]
  const before = structuredClone(lines)
  const { findings, summary } = analyzeTimingStructure(lines)
  expect(lines).toEqual(before)
  expect(findings.map(f => f.kind)).toEqual([
    'reversedBounds', 'lowConfidence', 'reversedBounds', 'collapsedDuration',
    'collapsedDuration', 'unusuallyLongWord', 'overlap', 'outsideLine', 'collapsedDuration', 'overlap',
  ])
  expect(findings[3]).toMatchObject({ severity: 'error', measuredMs: 0 })
  expect(findings[4]).toMatchObject({ severity: 'warning', wordIndex: 2, measuredMs: 40,
    detail: '时长为 40 毫秒，短于 45 毫秒。' })
  expect(summary).toEqual({ errorCount: 4, warningCount: 6, totalFindings: 10,
    affectedLineCount: 3, flaggedLineIndices: [0, 1, 2] })
})

it('allows inclusive tolerances and exact word length limits', () => {
  expect(analyzeTimingStructure([
    { start: 1, end: 4, confidence: 0.25, words: [
      { start: 0.998, end: 1.043 }, { start: 1.042, end: 3.642 },
      { start: 3.8, end: 4.002 },
    ] },
    { start: 3.999, end: 5 },
  ]).findings).toEqual([])
})

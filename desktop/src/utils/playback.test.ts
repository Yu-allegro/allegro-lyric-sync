import { expect, it } from 'vitest'
import { changeRate } from './playback'

it.each([
  [0.5, -1, 0.5],
  [1.25, 1, 1.25],
  [0.75, 1, 1],
  [1, -1, 0.75],
  [0.98, 1, 1.25],
  [1.02, -1, 0.75],
])('steps from %s by %s to %s', (current, step, expected) => {
  expect(changeRate(current, step)).toBe(expected)
})

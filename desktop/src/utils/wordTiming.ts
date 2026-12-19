import type { Segment, WordSpan } from '../types/project'

export type Edge = 'start' | 'end'

export function editableWords(line: Segment): number[] {
  const result: number[] = []
  let last = line.start
  if (!Array.isArray(line.words) || !(line.end > last)) return result
  for (const [i, word] of line.words.entries()) {
    if (!word || !Number.isFinite(word.start) || !Number.isFinite(word.end) ||
        word.start < last - 1e-6 || word.end < word.start || word.end > line.end + 1e-6) return []
    if (word.end - word.start > 1e-6) result.push(i)
    last = word.end
  }
  return result
}

// Stretch only the intervals touching the moved edge. Reading tracks can have
// different token counts, so map time rather than matching array indices.
export function moveWordEdge(line: Segment, index: number, edge: Edge, requested: number): Segment {
  const ids = editableWords(line)
  const slot = ids.indexOf(index)
  if (slot < 0 || !Number.isFinite(requested) || !line.words) return line
  const word = line.words[index]
  const old = word[edge]
  const left = line.words[ids[slot - 1]]
  const right = line.words[ids[slot + 1]]
  const touchesLeft = edge === 'start' && left && Math.abs(left.end - old) < 1e-6
  const touchesRight = edge === 'end' && right && Math.abs(right.start - old) < 1e-6
  const lo = edge === 'end' ? word.start : touchesLeft ? left.start : left?.end ?? line.start
  const hi = edge === 'start' ? word.end : touchesRight ? right.end : right?.start ?? line.end
  const min = lo + (edge === 'end' || touchesLeft ? Math.min(0.01, old - lo) : 0)
  const max = hi - (edge === 'start' || touchesRight ? Math.min(0.01, hi - old) : 0)
  const next = Math.min(max, Math.max(min, Math.round(requested * 1000) / 1000))
  if (Math.abs(next - old) < 1e-6) return line

  function mapTime(t: number) {
    if (Math.abs(t - old) < 1e-6) return next
    if (t <= lo || t >= hi) return t
    return t < old ? lo + (t - lo) * (next - lo) / (old - lo)
      : next + (t - old) * (hi - next) / (hi - old)
  }
  function remap(span: WordSpan) {
    if (!span || !Number.isFinite(span.start) || !Number.isFinite(span.end)) return span
    return { ...span, start: mapTime(span.start), end: mapTime(span.end) }
  }
  const edited: Segment = { ...line, words: line.words.map(remap) }
  if (Array.isArray(line.pron_segments)) edited.pron_segments = line.pron_segments.map(remap)
  if (line.pron_segs) {
    edited.pron_segs = { ...line.pron_segs }
    for (const [key, track] of Object.entries(line.pron_segs)) {
      if (Array.isArray(track)) edited.pron_segs[key] = track.map(remap)
    }
  }
  return edited
}
